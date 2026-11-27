import argparse
import asyncio
import json
import logging
import os
from pathlib import Path
from time import monotonic

from display import Display
from keyboard import keyboard_loop
from view import Renderer, View
from wifi import Wifi, WifiError


SLEEP_SECONDS = 15
DEFAULT_FONT = "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"


class Panel:
    def __init__(self):
        self.deadline = monotonic() + SLEEP_SECONDS
        self.page = "home"
        self.focus = 0
        self.wifi = None
        self.networks = []
        self.selected = None
        self.scan = asyncio.Event()
        self.battery_present = False
        self.percent = None
        self.pending = None
        self.failed = None
        self.password_network = None
        self.password = ""
        self.join_task = None

    @property
    def current(self):
        return next((item for item in self.networks if item.key == self.selected), None)

    def update_networks(self, networks):
        if self.pending and all(item.key != self.pending.key for item in networks):
            networks = [*networks, self.pending]
        self.networks = networks
        if self.current is None:
            self.selected = networks[0].key if networks else None

    def key(self, key, text, repeat):
        now = monotonic()
        if self.deadline <= now:
            if not repeat:
                self.deadline = now + SLEEP_SECONDS
            return
        self.deadline = now + SLEEP_SECONDS
        if repeat and key in {"enter", "escape"}:
            return

        if self.page == "home":
            if key == "left":
                self.focus = 0
            elif key == "right":
                self.focus = 1
            elif key == "enter":
                self.page = "battery" if self.focus else "networks"
                if self.page == "networks":
                    self.scan.set()
        elif self.page == "password":
            self.password_key(key, text)
        elif key == "escape":
            self.page = "home"
        elif self.page == "networks" and self.current is not None:
            self.network_key(key, self.current)

    def network_key(self, key, network):
        if key in {"up", "down"}:
            direction = -1 if key == "up" else 1
            index = min(len(self.networks) - 1, max(0, self.networks.index(network) + direction))
            self.selected = self.networks[index].key
        elif key == "enter" and not network.connected and not self.pending and self.wifi:
            if network.security == "unsupported":
                self.failed = network.key
            elif network.security == "open":
                self.start_join(network, None)
            else:
                self.password_network = network
                self.password = ""
                self.page = "password"

    def password_key(self, key, text):
        if key == "escape":
            self.password = ""
            self.password_network = None
            self.page = "networks"
        elif key == "backspace":
            self.password = self.password[:-1]
        elif key == "enter" and self.password and self.wifi:
            target = self.password_network
            latest = next((item for item in self.networks if item.key == target.key), target)
            self.start_join(latest, self.password)
        elif text and len(self.password) < 64:
            self.password += text

    def start_join(self, network, password):
        self.page = "networks"
        self.selected = network.key
        self.password = ""
        self.password_network = None
        self.pending = network
        self.failed = None
        self.join_task = asyncio.create_task(self.join(self.wifi, network, password))

    async def join(self, wifi, network, password):
        try:
            await wifi.connect(network, password)
        except WifiError as error:
            logging.info("Wi-Fi activation: %s", error)
            self.failed = network.key
        finally:
            self.pending = None

    def view(self):
        now = monotonic()
        current = self.current
        active = next((item for item in self.networks if item.connected), None)
        status = ""
        if current is not None:
            if self.pending and current.key == self.pending.key:
                status = "connecting"
            elif current.connected:
                status = "connected"
            elif current.key == self.failed:
                status = "failed"

        ssid = self.password_network.ssid if self.page == "password" else current.ssid if current else None
        return View(
            awake=self.deadline > now, page=self.page, focus=self.focus,
            signal=active.strength if active else None, battery_present=self.battery_present,
            percent=self.percent, ssid=ssid, strength=current.strength if current else 0,
            secured=bool(current and current.security != "open"), status=status,
            position=self.networks.index(current) + 1 if current else 0, total=len(self.networks),
            password_length=len(self.password), phase=int(now * 5) % 8,
        )


async def wifi_loop(panel, interface):
    last_error = None
    while True:
        try:
            panel.wifi = await asyncio.wait_for(Wifi.open(interface), 4)
            while True:
                if panel.scan.is_set():
                    panel.scan.clear()
                    try:
                        await asyncio.wait_for(panel.wifi.scan(), 3)
                    except (WifiError, asyncio.TimeoutError) as error:
                        logging.debug("Wi-Fi scan: %s", error)
                panel.update_networks(await asyncio.wait_for(panel.wifi.networks(), 3))
                last_error = None
                try:
                    await asyncio.wait_for(panel.scan.wait(), 1)
                except asyncio.TimeoutError:
                    pass
        except (OSError, WifiError, asyncio.TimeoutError) as error:
            message = str(error) or "NetworkManager did not respond"
            if message != last_error:
                logging.warning("Wi-Fi: %s", message)
                last_error = message
            panel.update_networks([])
        finally:
            if panel.join_task and not panel.join_task.done():
                panel.join_task.cancel()
                await asyncio.gather(panel.join_task, return_exceptions=True)
            if panel.wifi:
                panel.wifi.close()
                panel.wifi = None
        await asyncio.sleep(3)


async def battery_loop(panel, path):
    while True:
        try:
            value = json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            value = {"present": False}
        except (ValueError, OSError):
            await asyncio.sleep(1)
            continue
        if isinstance(value, dict) and type(value.get("present")) is bool:
            panel.battery_present = value["present"]
            percent = value.get("percent")
            panel.percent = percent if type(percent) is int and 0 <= percent <= 100 else None
        await asyncio.sleep(1)


async def display_loop(panel, renderer, port):
    last_error = None
    while True:
        display = None
        try:
            display = await asyncio.to_thread(Display, port)
            while True:
                frame = renderer.render(panel.view())
                await asyncio.to_thread(display.show, frame)
                last_error = None
                await asyncio.sleep(0.1)
        except OSError as error:
            if str(error) != last_error:
                logging.warning("Display: %s", error)
                last_error = str(error)
        finally:
            if display:
                display.close()
        await asyncio.sleep(2)


async def run(args):
    panel = Panel()
    await asyncio.gather(
        keyboard_loop(args.keyboard, panel.key), wifi_loop(panel, args.wifi_interface),
        battery_loop(panel, args.battery_file), display_loop(panel, Renderer(args.font), args.port),
    )


def main():
    parser = argparse.ArgumentParser(description="MSU2 MINI status panel for headless Ubuntu")
    parser.add_argument("--keyboard", default=os.getenv("PANEL_KEYBOARD"), help="dedicated evdev keyboard path")
    parser.add_argument("--port", default=os.getenv("PANEL_PORT"), help="serial port (auto-detected by default)")
    parser.add_argument("--wifi-interface", default=os.getenv("PANEL_WIFI_INTERFACE"))
    parser.add_argument("--battery-file", type=Path,
                        default=os.getenv("PANEL_BATTERY_FILE", "/run/headless-panel/battery.json"))
    parser.add_argument("--font", default=os.getenv("PANEL_FONT", DEFAULT_FONT))
    args = parser.parse_args()
    if not args.keyboard:
        parser.error("--keyboard or PANEL_KEYBOARD must identify the dedicated keyboard")
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    asyncio.run(run(args))


if __name__ == "__main__":
    main()

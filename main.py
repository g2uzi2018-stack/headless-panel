import argparse
import asyncio
import json
import logging
import os
from pathlib import Path

from display import Display
from panel import SLEEP_SECONDS, Panel, WifiError
from view import Renderer
from wifi import Wifi


DEFAULT_FONT = "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"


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
    panel = Panel(battery_enabled=args.battery_enabled, idle_timeout=args.idle_timeout)
    renderer = Renderer(args.font)
    loops = []
    if args.keyboard:
        from keyboard import keyboard_loop

        loops.append(keyboard_loop(args.keyboard, panel.key))
    if args.battery_enabled:
        loops.append(battery_loop(panel, args.battery_file))
    await asyncio.gather(wifi_loop(panel, args.wifi_interface), display_loop(panel, renderer, args.port), *loops)


def main():
    parser = argparse.ArgumentParser(description="MSU2 MINI status panel for headless Ubuntu")
    parser.add_argument("--keyboard", default=os.getenv("PANEL_KEYBOARD"), help="optional dedicated evdev keyboard path")
    parser.add_argument("--port", default=os.getenv("PANEL_PORT"), help="serial port (auto-detected by default)")
    parser.add_argument("--wifi-interface", default=os.getenv("PANEL_WIFI_INTERFACE"))
    parser.add_argument("--battery-file", type=Path,
                        default=os.getenv("PANEL_BATTERY_FILE", "/run/headless-panel/battery.json"))
    parser.add_argument("--battery-enabled", choices=("0", "1"), default=os.getenv("PANEL_BATTERY_ENABLED", "1"),
                        help="1 enables the battery page and polling, 0 enables Wi-Fi-only mode")
    parser.add_argument("--idle-timeout", type=int, default=os.getenv("PANEL_IDLE_TIMEOUT", str(SLEEP_SECONDS)),
                        help="seconds before blanking the display (0 keeps it on)")
    parser.add_argument("--font", default=os.getenv("PANEL_FONT", DEFAULT_FONT))
    args = parser.parse_args()
    if args.idle_timeout < 0:
        parser.error("--idle-timeout must be non-negative")
    if args.battery_enabled not in ("0", "1"):
        parser.error("PANEL_BATTERY_ENABLED must be 0 or 1")
    args.battery_enabled = args.battery_enabled == "1"
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    asyncio.run(run(args))


if __name__ == "__main__":
    main()

import argparse
import asyncio
import msvcrt
import os
from dataclasses import replace
from pathlib import Path
from time import monotonic

from display import Display
from panel import Network, Panel, WifiError
from view import Renderer


ARROWS = {"K": "left", "M": "right", "H": "up", "P": "down"}
KEYS = {"\r": "enter", "\x1b": "escape", "\x08": "backspace"}


class DemoWifi:
    def __init__(self, panel):
        self.panel = panel
        panel.update_networks([
            Network("studio", "Studio", b"Studio", 91, "wpa-psk", True),
            Network("workshop", "Workshop-5G", b"Workshop-5G", 64, "wpa-psk", False),
            Network("guest", "Guest", b"Guest", 31, "open", False),
        ])

    async def connect_saved(self, network):
        if network.path == "studio":
            await self.connect(network, "12345678")
            return True
        return False

    async def connect(self, network, password):
        await asyncio.sleep(1.8)
        if network.security != "open" and password != "12345678":
            raise WifiError("示例密码不匹配")
        self.panel.update_networks([
            replace(item, connected=item.key == network.key) for item in self.panel.networks
        ])


def read_keys(panel):
    while msvcrt.kbhit():
        char = msvcrt.getwch()
        if char in ("\x00", "\xe0"):
            panel.key(ARROWS.get(msvcrt.getwch(), "text"), "", False)
        elif char in KEYS:
            panel.key(KEYS[char], "", False)
        else:
            panel.key("text", char if char.isprintable() else "", False)


async def run(args):
    renderer = Renderer(str(args.font))
    screen = Display(args.port)
    try:
        panel = Panel()
        panel.battery_present, panel.percent = True, 72
        panel.wifi = DemoWifi(panel)
        screen.show(renderer.render(panel.view()))
        end = monotonic() + args.seconds
        print(f"实体小屏演示已开始，持续 {args.seconds} 秒。", flush=True)
        print("请保持本窗口焦点。方向键切换，Enter 确认，Esc 返回。", flush=True)
        print("Workshop-5G 的示例密码为 12345678。黑屏后按任意键唤醒。", flush=True)
        while monotonic() < end:
            read_keys(panel)
            screen.show(renderer.render(panel.view()))
            await asyncio.sleep(0.08)
        print("演示结束。", flush=True)
    finally:
        screen.close()


def main():
    parser = argparse.ArgumentParser(description="Interactive Windows preview on the MSU2 MINI")
    parser.add_argument("--port", help="serial port (auto-detected by default)")
    parser.add_argument("--seconds", type=int, default=120)
    parser.add_argument("--font", type=Path, default=Path(os.environ["WINDIR"]) / "Fonts" / "msyh.ttc")
    args = parser.parse_args()
    if args.seconds <= 0:
        parser.error("--seconds must be positive")
    asyncio.run(run(args))


if __name__ == "__main__":
    main()

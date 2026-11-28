from dataclasses import dataclass
from math import cos, pi, sin

from PIL import Image, ImageDraw, ImageFont


SIZE = (160, 80)
BACKGROUND = "#f4f6fa"
PAPER = "#ffffff"
INK = "#20232b"
MUTED = "#526071"
TRACK = "#adb8c6"
BLUE = "#1466cd"
OUTLINE = "#649ce5"
GREEN = "#18734f"
RED = "#ad2c31"


@dataclass(frozen=True)
class View:
    awake: bool = True
    page: str = "home"
    focus: int = 0
    signal: int | None = None
    battery_present: bool = False
    percent: int | None = None
    ssid: str | None = None
    strength: int = 0
    secured: bool = False
    status: str = ""
    position: int = 0
    total: int = 0
    password_length: int = 0
    phase: int = 0
    battery_enabled: bool = True
    active_ssid: str | None = None


class Renderer:
    def __init__(self, font_path):
        self.small = ImageFont.truetype(font_path, 10)
        self.medium = ImageFont.truetype(font_path, 14)
        self.large = ImageFont.truetype(font_path, 22)

    def render(self, view):
        image = Image.new("RGB", SIZE, BACKGROUND if view.awake else "black")
        if not view.awake:
            return image
        draw = ImageDraw.Draw(image)

        if view.page == "home" and not view.battery_enabled:
            self.text(draw, (10, 8), "Wi-Fi", self.medium)
            draw.rounded_rectangle((8, 31, 151, 62), 8, PAPER, OUTLINE, 2)
            wifi(draw, 27, 47, view.signal, small=True)
            self.ellipsize(draw, (43, 46), view.active_ssid or "未连接", 100, self.medium)
        elif view.page == "home":
            x = 7 + 76 * view.focus
            draw.rounded_rectangle((x, 7, x + 69, 72), 10, PAPER, OUTLINE, 2)
            wifi(draw, 42, 32, view.signal)
            battery(draw, 117, 32, view.battery_present, view.percent)
            self.text(draw, (42, 57), "Wi-Fi", self.medium, anchor="mm")
            self.text(draw, (117, 57), battery_text(view), self.medium, anchor="mm")
        elif view.page == "battery":
            self.text(draw, (10, 8), "电池", self.medium)
            battery(draw, 45, 49, view.battery_present, view.percent)
            self.text(draw, (99, 50), battery_text(view), self.large, anchor="mm")
        elif view.page == "networks":
            self.text(draw, (10, 8), "Wi-Fi", self.medium)
            if view.ssid is None:
                wifi(draw, 80, 49, None)
            else:
                self.text(draw, (150, 12), f"{view.position}/{view.total}", self.small, MUTED, "ra")
                draw.rounded_rectangle((8, 31, 151, 62), 8, PAPER, OUTLINE, 2)
                wifi(draw, 26, 47, view.strength, small=True)
                self.ellipsize(draw, (42, 46), view.ssid, 75, self.medium)
                if view.secured:
                    lock(draw, 124, 47)
                if view.status == "connected":
                    draw.line((136, 47, 139, 50, 144, 44), fill=GREEN, width=2)
                elif view.status == "connecting":
                    spinner(draw, 140, 47, view.phase)
                elif view.status == "failed":
                    self.text(draw, (140, 47), "!", self.medium, RED, "mm")
        elif view.page == "password":
            self.ellipsize(draw, (10, 16), view.ssid or "", 106, self.medium)
            self.text(draw, (150, 12), "密码", self.small, MUTED, "ra")
            draw.rounded_rectangle((8, 31, 151, 62), 8, PAPER, OUTLINE, 2)
            # Keep the trailing dots and caret visible for long passphrases.
            dots = "●" * min(view.password_length, 12)
            self.text(draw, (16, 47), dots, self.small, INK, "lm")
            caret = min(143, round(17 + draw.textlength(dots, font=self.small)))
            draw.line((caret, 42, caret, 52), fill=BLUE)
        return image

    @staticmethod
    def text(draw, xy, value, font, color=INK, anchor="la"):
        draw.text(xy, value, font=font, fill=color, anchor=anchor)

    def ellipsize(self, draw, xy, value, width, font):
        if draw.textlength(value, font=font) > width:
            while draw.textlength(value + "…", font=font) > width:
                value = value[:-1]
            value += "…"
        self.text(draw, xy, value, font, anchor="lm")


def battery_text(view):
    if not view.battery_present:
        return "无电池"
    return "—" if view.percent is None else f"{view.percent}%"


def wifi(draw, x, y, strength, small=False):
    bars = 0 if strength is None else min(3, 1 + strength // 34)
    width = 1 if small else 2
    radii = (9, 6, 3) if small else (14, 10, 6)
    baseline = y + (5 if small else 7)
    for level, radius in enumerate(radii, start=1):
        draw.arc((x - radius, baseline - radius, x + radius, baseline + radius),
                 225, 315, fill=BLUE if bars >= 4 - level else TRACK, width=width)
    dot = 1 if small else 2
    draw.ellipse((x - dot, baseline - dot, x + dot, baseline + dot), fill=BLUE if bars else TRACK)
    if strength is None:
        draw.line((x - 10, y + 7, x + 10, y - 8), fill=MUTED, width=2)


def battery(draw, x, y, present, percent):
    draw.rounded_rectangle((x - 15, y - 8, x + 14, y + 8), 4, outline=MUTED, width=2)
    draw.rounded_rectangle((x + 16, y - 3, x + 18, y + 3), 1, fill=MUTED)
    if not present:
        draw.line((x - 12, y + 9, x + 12, y - 9), fill=MUTED, width=2)
    elif percent:
        fill_width = max(1, round(22 * percent / 100))
        draw.rounded_rectangle((x - 11, y - 4, x - 12 + fill_width, y + 4), 2, fill=GREEN)


def lock(draw, x, y):
    draw.arc((x - 3, y - 7, x + 3, y + 1), 180, 360, fill=MUTED)
    draw.line((x - 3, y - 3, x - 3, y - 1), fill=MUTED)
    draw.line((x + 3, y - 3, x + 3, y - 1), fill=MUTED)
    draw.rounded_rectangle((x - 4, y - 1, x + 4, y + 5), 1, outline=MUTED)


def spinner(draw, x, y, phase):
    for step in range(8):
        angle = (step + phase) * pi / 4
        shade = (BLUE, "#5e98dc", "#8db5e8", "#c7d9ef")[min(step, 3)]
        draw.line((x + 3 * cos(angle), y + 3 * sin(angle),
                   x + 5 * cos(angle), y + 5 * sin(angle)), fill=shade)

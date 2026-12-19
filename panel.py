import asyncio
import logging
from dataclasses import dataclass
from time import monotonic

from view import View


SLEEP_SECONDS = 15


class WifiError(RuntimeError):
    """Raised when a Wi-Fi operation fails."""


@dataclass(frozen=True)
class Network:
    """Represents a visible Wi-Fi network deduplicated by SSID and security."""

    path: str
    ssid: str
    raw_ssid: bytes
    strength: int
    security: str
    connected: bool
    sae_supported: bool = False

    @property
    def key(self) -> tuple[bytes, str]:
        return (self.raw_ssid, self.security)


class Panel:
    def __init__(self, *, idle_timeout=SLEEP_SECONDS):
        self.idle_timeout = idle_timeout
        self.deadline = monotonic() + idle_timeout if idle_timeout else None
        self.wake_press = False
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
        if self.failed and any(item.connected and item.key == self.failed for item in networks):
            self.failed = None
        if self.pending and all(item.key != self.pending.key for item in networks):
            networks = [*networks, self.pending]
        self.networks = networks
        if self.current is None:
            self.selected = networks[0].key if networks else None

    def key(self, key, text, repeat):
        if self.deadline is not None:
            now = monotonic()
            # 唤醒键的自动连发仍属同一次按下，下一次按键才执行操作。
            if not repeat:
                self.wake_press = self.deadline <= now
            elif self.deadline <= now:
                return
            self.deadline = now + self.idle_timeout
            if self.wake_press:
                return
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
            elif network.key == self.failed and network.security != "open":
                self.open_password(network)
            else:
                self.start_join(network, None)

    def open_password(self, network):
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
            if password is not None:
                await wifi.connect(network, password)
            elif not await wifi.connect_saved(network):
                if network.security == "open":
                    await wifi.connect(network, None)
                elif self.page == "networks" and self.selected == network.key:
                    self.open_password(network)
        except (WifiError, OSError, EOFError, asyncio.TimeoutError) as error:
            logging.info("Wi-Fi activation: %s", str(error) or type(error).__name__)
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
            awake=self.deadline is None or self.deadline > now, page=self.page, focus=self.focus,
            signal=active.strength if active else None, battery_present=self.battery_present,
            percent=self.percent, ssid=ssid, strength=current.strength if current else 0,
            secured=bool(current and current.security != "open"), status=status,
            position=self.networks.index(current) + 1 if current else 0, total=len(self.networks),
            password_length=len(self.password), phase=int(now * 5) % 8,
        )

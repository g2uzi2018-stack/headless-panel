from __future__ import annotations

import asyncio
import uuid

from dbus_next import BusType, DBusError, Variant
from dbus_next.aio import MessageBus, ProxyInterface
from dbus_next.errors import InterfaceNotFoundError

from panel import Network, WifiError

NM_BUS = "org.freedesktop.NetworkManager"
NM_PATH = "/org/freedesktop/NetworkManager"
NM_IFACE = "org.freedesktop.NetworkManager"
NM_DEVICE_IFACE = "org.freedesktop.NetworkManager.Device"
NM_WIRELESS_IFACE = "org.freedesktop.NetworkManager.Device.Wireless"
NM_AP_IFACE = "org.freedesktop.NetworkManager.AccessPoint"
NM_ACTIVE_CONN_IFACE = "org.freedesktop.NetworkManager.Connection.Active"
NM_SETTINGS_CONN_IFACE = "org.freedesktop.NetworkManager.Settings.Connection"
DBUS_PROPS_IFACE = "org.freedesktop.DBus.Properties"

NM_DEVICE_TYPE_WIFI = 2
NM_DEVICE_STATE_UNAVAILABLE = 20
NM_DEVICE_STATE_ACTIVATED = 100

NM_802_11_AP_FLAGS_PRIVACY = 0x1
NM_802_11_AP_SEC_KEY_MGMT_PSK = 0x100
NM_802_11_AP_SEC_KEY_MGMT_802_1X = 0x200
NM_802_11_AP_SEC_KEY_MGMT_SAE = 0x400
NM_802_11_AP_SEC_KEY_MGMT_EAP_SUITE_B_192 = 0x2000

NM_ACTIVE_STATE_ACTIVATED = 2
NM_ACTIVE_STATE_DEACTIVATING = 3
NM_ACTIVE_STATE_DEACTIVATED = 4

REQUEST_TIMEOUT_SECONDS = 8.0
ACTIVATION_TIMEOUT_SECONDS = 30.0

_REASON_MESSAGES = {
    2: "user disconnected",
    3: "device disconnected",
    4: "service stopped",
    5: "IP configuration failed",
    6: "connection timed out",
    7: "service start timed out",
    8: "service start failed",
    9: "authentication failed or missing secrets",
    10: "login failed",
    11: "connection removed",
    12: "dependency failed",
    13: "device realize failed",
    14: "device removed",
}

_VANISHED_DBUS_ERRORS = {
    "org.freedesktop.DBus.Error.UnknownObject",
    "org.freedesktop.DBus.Error.UnknownInterface",
    "org.freedesktop.DBus.Error.UnknownMethod",
}


def _classify_security(flags: int, wpa_flags: int, rsn_flags: int) -> str:
    all_sec = wpa_flags | rsn_flags
    if not (flags & NM_802_11_AP_FLAGS_PRIVACY) and all_sec == 0:
        return "open"
    if all_sec & (NM_802_11_AP_SEC_KEY_MGMT_802_1X | NM_802_11_AP_SEC_KEY_MGMT_EAP_SUITE_B_192):
        return "unsupported"
    if all_sec & NM_802_11_AP_SEC_KEY_MGMT_PSK:
        return "wpa-psk"
    if rsn_flags & NM_802_11_AP_SEC_KEY_MGMT_SAE:
        return "sae"
    return "unsupported"


def _build_connection_settings(
    network: Network,
    interface: str,
    password: str | None,
) -> dict[str, dict[str, Variant]]:
    settings: dict[str, dict[str, Variant]] = {
        "connection": {
            "id": Variant("s", network.ssid or "wifi"),
            "uuid": Variant("s", str(uuid.uuid4())),
            "type": Variant("s", "802-11-wireless"),
            "interface-name": Variant("s", interface),
            "autoconnect": Variant("b", True),
        },
        "802-11-wireless": {
            "ssid": Variant("ay", network.raw_ssid),
            "mode": Variant("s", "infrastructure"),
        },
        "ipv4": {
            "method": Variant("s", "auto"),
        },
        "ipv6": {
            "method": Variant("s", "auto"),
        },
    }
    if network.security in ("wpa-psk", "sae"):
        settings["802-11-wireless-security"] = {
            "key-mgmt": Variant("s", network.security),
            "psk": Variant("s", password),
        }
    return settings


class Wifi:
    """Async NetworkManager D-Bus client scoped to one managed Wi-Fi device."""

    def __init__(self, bus: MessageBus, device_path: str, interface: str) -> None:
        self._bus = bus
        self._device_path = device_path
        self._interface = interface
        self._closed = False

    @classmethod
    async def open(cls, interface: str | None = None) -> Wifi:
        if interface is not None and not interface:
            raise WifiError("Wi-Fi interface name must not be empty")

        bus = None
        try:
            bus = MessageBus(bus_type=BusType.SYSTEM)
            await bus.connect()
            device_path, interface = await cls._select_device(bus, interface)
        except (Exception, asyncio.CancelledError) as exc:
            if bus is not None:
                bus.disconnect()
            if isinstance(exc, (DBusError, OSError, EOFError)):
                raise WifiError(f"Failed to open Wi-Fi over system D-Bus: {exc}") from exc
            raise

        return cls(bus, device_path, interface)

    @staticmethod
    async def _get_interface_for_bus(
        bus: MessageBus,
        path: str,
        iface_name: str,
    ) -> ProxyInterface:
        introspection = await bus.introspect(NM_BUS, path)
        proxy = bus.get_proxy_object(NM_BUS, path, introspection)
        try:
            return proxy.get_interface(iface_name)
        except InterfaceNotFoundError as exc:
            # 枚举后对象消失也可能返回空的接口列表，按已有的 UnknownInterface 处理。
            raise DBusError("org.freedesktop.DBus.Error.UnknownInterface", str(exc)) from exc

    @classmethod
    async def _select_device(cls, bus: MessageBus, interface: str | None) -> tuple[str, str]:
        try:
            nm = await cls._get_interface_for_bus(bus, NM_PATH, NM_IFACE)
            device_paths = await nm.call_get_devices()
        except DBusError as exc:
            raise WifiError(f"Failed to query NetworkManager devices: {exc}") from exc

        preferred: tuple[str, str] | None = None
        fallback: tuple[str, str] | None = None

        for dev_path in device_paths:
            try:
                props_iface = await cls._get_interface_for_bus(bus, dev_path, DBUS_PROPS_IFACE)
                props = await props_iface.call_get_all(NM_DEVICE_IFACE)
            except DBusError as exc:
                if exc.type in _VANISHED_DBUS_ERRORS:
                    continue
                raise WifiError(f"Failed to inspect NetworkManager device: {exc}") from exc

            dev_type = int(props["DeviceType"].value)
            managed = bool(props["Managed"].value)
            dev_iface = str(props["Interface"].value)
            dev_state = int(props["State"].value)

            if interface is not None:
                if dev_iface == interface:
                    if dev_type != NM_DEVICE_TYPE_WIFI:
                        raise WifiError(f"Interface {interface!r} is not a Wi-Fi device")
                    if not managed:
                        raise WifiError(f"Wi-Fi interface {interface!r} is unmanaged")
                    return dev_path, dev_iface
                continue

            if dev_type == NM_DEVICE_TYPE_WIFI and managed:
                if dev_state > NM_DEVICE_STATE_UNAVAILABLE and preferred is None:
                    preferred = dev_path, dev_iface
                elif fallback is None:
                    fallback = dev_path, dev_iface

        if interface is not None:
            raise WifiError(f"Wi-Fi interface {interface!r} not found")
        if preferred or fallback:
            return preferred or fallback
        raise WifiError("No managed Wi-Fi device found")

    def _ensure_open(self) -> None:
        if self._closed:
            raise WifiError("Wifi client is closed")

    async def _get_interface(self, path: str, iface_name: str) -> ProxyInterface:
        return await self._get_interface_for_bus(self._bus, path, iface_name)

    async def scan(self) -> None:
        self._ensure_open()
        try:
            wireless = await self._get_interface(self._device_path, NM_WIRELESS_IFACE)
            await wireless.call_request_scan({})
        except DBusError as exc:
            raise WifiError(f"Wi-Fi scan failed: {exc}") from exc

    async def networks(self) -> list[Network]:
        self._ensure_open()
        try:
            device = await self._get_interface(self._device_path, NM_DEVICE_IFACE)
            wireless = await self._get_interface(self._device_path, NM_WIRELESS_IFACE)
            active_ap = "/"
            if await device.get_state() == NM_DEVICE_STATE_ACTIVATED:
                active_ap = await wireless.get_active_access_point()
            ap_paths = await wireless.call_get_all_access_points()
            if active_ap != "/" and active_ap not in ap_paths:
                ap_paths.append(active_ap)
        except DBusError as exc:
            raise WifiError(f"Failed to list Wi-Fi networks: {exc}") from exc

        deduped: dict[tuple[bytes, str], Network] = {}
        for ap_path in ap_paths:
            try:
                props_iface = await self._get_interface(ap_path, DBUS_PROPS_IFACE)
                props = await props_iface.call_get_all(NM_AP_IFACE)
            except DBusError as exc:
                if exc.type in _VANISHED_DBUS_ERRORS:
                    continue
                raise WifiError(f"Failed to read access point details: {exc}") from exc

            raw_ssid = bytes(props["Ssid"].value)
            if not raw_ssid:
                continue

            ssid = "".join(char if char.isprintable() else "�" for char in raw_ssid.decode("utf-8", "replace"))
            strength = int(props["Strength"].value)
            flags = int(props["Flags"].value)
            wpa_flags = int(props["WpaFlags"].value)
            rsn_flags = int(props["RsnFlags"].value)
            security = _classify_security(flags, wpa_flags, rsn_flags)
            connected = bool(active_ap and active_ap != "/" and ap_path == active_ap)

            candidate = Network(
                path=ap_path,
                ssid=ssid,
                raw_ssid=raw_ssid,
                strength=strength,
                security=security,
                connected=connected,
                sae_supported=bool(rsn_flags & NM_802_11_AP_SEC_KEY_MGMT_SAE),
            )

            existing = deduped.get(candidate.key)
            if existing is None:
                deduped[candidate.key] = candidate
            elif candidate.connected and not existing.connected:
                deduped[candidate.key] = candidate
            elif existing.connected and not candidate.connected:
                continue
            elif candidate.strength > existing.strength:
                deduped[candidate.key] = candidate

        return sorted(
            deduped.values(),
            key=lambda net: (not net.connected, -net.strength, net.ssid.casefold(), net.path),
        )

    async def _find_saved_profile(self, network: Network) -> str | None:
        device = await self._get_interface(self._device_path, NM_DEVICE_IFACE)
        allowed = {network.security}
        if network.sae_supported:
            # 混合模式已识别为 wpa-psk，纯 SAE 接入点不能复用 PSK 配置。
            allowed.add("sae")
        candidates = []
        for path in await device.get_available_connections():
            try:
                profile = await self._get_interface(path, NM_SETTINGS_CONN_IFACE)
                settings = await profile.call_get_settings()
            except DBusError as exc:
                if exc.type in _VANISHED_DBUS_ERRORS:
                    continue
                raise

            wireless = settings.get("802-11-wireless", {})
            ssid = wireless.get("ssid")
            if ssid is None or bytes(ssid.value) != network.raw_ssid:
                continue
            # 同名的本机热点等配置不用于加入接入点。未设置模式时默认为基础设施模式。
            mode = wireless.get("mode")
            if mode and mode.value != "infrastructure":
                continue
            key_mgmt = settings.get("802-11-wireless-security", {}).get("key-mgmt")
            security = key_mgmt.value if key_mgmt else "open"
            if security not in allowed:
                continue
            timestamp = settings.get("connection", {}).get("timestamp")
            candidates.append((timestamp.value if timestamp else 0, path))
        return max(candidates)[1] if candidates else None

    async def connect_saved(self, network: Network) -> bool:
        self._ensure_open()
        nm = None
        active_path = None
        try:
            profile = await asyncio.wait_for(self._find_saved_profile(network), REQUEST_TIMEOUT_SECONDS)
            if profile is None:
                return False
            nm = await asyncio.wait_for(self._get_interface(NM_PATH, NM_IFACE), REQUEST_TIMEOUT_SECONDS)
            # Let NetworkManager select a compatible AP, including profiles pinned to a BSSID.
            active_path = await asyncio.wait_for(
                nm.call_activate_connection(profile, self._device_path, "/"),
                REQUEST_TIMEOUT_SECONDS,
            )
            await self._require_activation(active_path)
        except (WifiError, DBusError, asyncio.TimeoutError, asyncio.CancelledError) as exc:
            if active_path:
                await self._cleanup_activation(nm, active_path)
            if isinstance(exc, DBusError):
                raise WifiError(f"Saved Wi-Fi connection failed: {exc.type}") from exc
            if isinstance(exc, asyncio.TimeoutError):
                raise WifiError("Saved Wi-Fi connection timed out") from exc
            raise
        return True

    async def _cleanup_activation(
        self,
        nm: ProxyInterface,
        active_conn_path: str | None,
        new_conn_path: str | None = None,
    ) -> None:
        if active_conn_path and active_conn_path != "/":
            try:
                await nm.call_deactivate_connection(active_conn_path)
            except DBusError:
                pass
        if new_conn_path and new_conn_path != "/":
            try:
                conn_iface = await self._get_interface(new_conn_path, NM_SETTINGS_CONN_IFACE)
                await conn_iface.call_delete()
            except DBusError:
                pass

    async def _wait_for_activation(self, active_conn_path: str) -> tuple[int, int]:
        active_iface = await self._get_interface(active_conn_path, NM_ACTIVE_CONN_IFACE)
        loop = asyncio.get_running_loop()
        done: asyncio.Future[tuple[int, int]] = loop.create_future()

        def on_state_changed(state: int, reason: int) -> None:
            if not done.done() and state in (
                NM_ACTIVE_STATE_ACTIVATED,
                NM_ACTIVE_STATE_DEACTIVATING,
                NM_ACTIVE_STATE_DEACTIVATED,
            ):
                done.set_result((int(state), int(reason)))

        active_iface.on_state_changed(on_state_changed)
        try:
            current_state = int(await active_iface.get_state())
            if current_state == NM_ACTIVE_STATE_ACTIVATED:
                return (current_state, 0)
            if current_state in (NM_ACTIVE_STATE_DEACTIVATING, NM_ACTIVE_STATE_DEACTIVATED):
                # 以查询到的终态为准，保留查询期间已收到的断开原因。
                if done.done() and done.result()[0] != NM_ACTIVE_STATE_ACTIVATED:
                    return (current_state, done.result()[1])
                return (current_state, 0)
            return await done
        finally:
            active_iface.off_state_changed(on_state_changed)

    async def _require_activation(self, active_path: str) -> None:
        state, reason = await asyncio.wait_for(
            self._wait_for_activation(active_path), timeout=ACTIVATION_TIMEOUT_SECONDS,
        )
        if state != NM_ACTIVE_STATE_ACTIVATED:
            detail = _REASON_MESSAGES.get(reason, f"reason code {reason}")
            raise WifiError(f"Wi-Fi connection failed ({detail})")

    async def connect(self, network: Network, password: str | None = None) -> None:
        self._ensure_open()

        if network.security == "unsupported":
            raise WifiError("Enterprise and unsupported Wi-Fi networks cannot be joined")
        if network.security not in ("open", "wpa-psk", "sae"):
            raise WifiError(f"Unsupported Wi-Fi security type: {network.security}")
        if network.security in ("wpa-psk", "sae") and not password:
            raise WifiError("Password is required for secured Wi-Fi networks")

        settings = _build_connection_settings(network, self._interface, password)
        options = {"persist": Variant("s", "volatile")}

        try:
            nm = await self._get_interface(NM_PATH, NM_IFACE)
        except DBusError as exc:
            raise WifiError(f"Failed to access NetworkManager: {exc.type}") from exc

        conn_path: str | None = None
        active_conn_path: str | None = None

        try:
            conn_path, active_conn_path, _ = await asyncio.wait_for(
                nm.call_add_and_activate_connection2(settings, self._device_path, network.path, options),
                timeout=REQUEST_TIMEOUT_SECONDS,
            )
            await self._require_activation(active_conn_path)
        except asyncio.TimeoutError as exc:
            await self._cleanup_activation(nm, active_conn_path, conn_path)
            raise WifiError("Wi-Fi connection timed out") from exc
        except DBusError as exc:
            await self._cleanup_activation(nm, active_conn_path, conn_path)
            raise WifiError(f"Wi-Fi connection failed: {exc.type}") from exc
        except (WifiError, asyncio.CancelledError):
            await self._cleanup_activation(nm, active_conn_path, conn_path)
            raise

        try:
            conn_iface = await self._get_interface(conn_path, NM_SETTINGS_CONN_IFACE)
            await conn_iface.call_update2({}, 0x1, {})  # Persist the activated profile to disk.
        except DBusError as exc:
            raise WifiError(f"Connected, but failed to persist Wi-Fi profile: {exc.type}") from exc

    def close(self) -> None:
        if not self._closed:
            self._closed = True
            self._bus.disconnect()

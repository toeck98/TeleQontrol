"""Simulated TCL TVs behind a fake ADB transport (for Home Assistant level tests).

A :class:`FakeTv` answers the shell commands the real :class:`TclTvClient` issues, so
the integration is tested end to end with the real parsing code. Several TVs can be
registered in one :class:`Fleet` (multi-TV tests); each owns its own transport.
"""

from __future__ import annotations

import re
import struct
from collections.abc import Awaitable, Callable
from typing import Any
from urllib.parse import unquote

from custom_components.teleqontrol.api import TvAuthError
from tests.api.fakes import FakeTransport

PASSTHROUGH = "com.tcl.tvinput/.TvPassThroughService"
TUNER = "com.tcl.tvinput/.TunerInputService"
_BACKLIGHT_SET = re.compile(r"service call tcl_tv_display 100 i32 0 i32 (\d+) i32 2")
_PQ_SET = re.compile(r"service call tcl_tv_display (29|31|35|53|76) i32 0 i32 0 i32 (\d+) i32 2")
_PICTURE_MODE_SET = re.compile(r"service call tcl_tv_display 26 i32 0 i32 (\d+) i32 2 i32 2")
_BOOL_SET = re.compile(r"service call tcl_tv_display (124|126) i32 0 i32 ([01]) i32 2")
_BOOL_SETTER_KEYS = {124: "vrr_mode", 126: "allm_mode"}
_PQ_SETTER_KEYS = {
    29: "brightness",
    31: "contrast",
    35: "sharpness",
    53: "color_temperature",
    76: "motion_clarity",
}
# Getter-backed C7K settings (read-only ones included) with their power-on defaults.
_DEFAULT_SETTINGS: dict[str, int] = {
    "brightness": 50,
    "contrast": 100,
    "sharpness": 10,
    "color_temperature": 1,
    "motion_clarity": 0,
    "hdr_mode": 1,
    "picture_mode": 21,
    "vrr_mode": 1,
    "allm_mode": 1,
    "earc_status": 0,
}
_VOLUME_SET = re.compile(r"cmd media_session volume --stream 3 --set (\d+)")
_KEYEVENT = re.compile(r"input keyevent (\d+)")
_VIEW_URI = re.compile(r"-d content://android\.media\.tv/(passthrough|channel)(?:/(\S+))?")


def make_mac(index: int) -> str:
    """Locally administered placeholder MAC address (never a real device)."""
    return f"02:00:00:00:00:{index:02x}"


def parcel(value: int) -> str:
    return f"Result: Parcel(00000000 {value & 0xFFFFFFFF:08x}   '........')"


def float_parcel(value: float) -> str:
    """Parcel carrying an IEEE-754 float32 (like ``getVrrRefreshRate``)."""
    return parcel(struct.unpack("<I", struct.pack("<f", value))[0])


INPUTS_DUMP = "\n".join(
    [
        f"    TvInputInfo{{id={PASSTHROUGH}/HW15, type=1007}}",
        f"    TvInputInfo{{id={PASSTHROUGH}/HW16, type=1007}}",
        f"    TvInputInfo{{id={PASSTHROUGH}/HW17, type=1007}}",
        f"    TvInputInfo{{id={PASSTHROUGH}/HW18, type=1007}}",
        f"    TvInputInfo{{id={TUNER}/HW2, type=0}}",
    ]
)


class TvTransport(FakeTransport):
    """Fake transport that can additionally refuse the ADB key."""

    def __init__(self, handler: Callable[[str], str | Awaitable[str]]) -> None:
        super().__init__(handler)
        self.auth_required = False

    async def async_connect(self) -> None:
        if self.auth_required:
            self.connect_calls += 1
            raise TvAuthError("TV rejected the ADB key")
        await super().async_connect()


class FakeTv:
    """State machine of one TV."""

    def __init__(
        self,
        host: str,
        *,
        serial: str | None = "SN-TEST-0001",
        mac: str | None = None,
        awake: bool = True,
        reachable: bool = True,
        product_name: str = "C7K",
        backlight: int = 50,
        volume: int = 20,
        muted: bool = False,
        active_hw: str = "HW16",
        input_signal: bool = True,
    ) -> None:
        self.host = host
        self.serial = serial
        self.mac = mac if mac is not None else make_mac(1)
        self.awake = awake
        self.product_name = product_name
        self.backlight = backlight
        self.volume = volume
        self.muted = muted
        self.active_hw = active_hw
        self.input_signal = input_signal
        self.picture: dict[str, int] = dict(_DEFAULT_SETTINGS)
        self.vrr_refresh_rate = 120.0
        self.sleep_delay = False
        self.pending_sleep = False
        self.transport = TvTransport(self.handle)
        self.transport.reachable = reachable

    # ------------------------------------------------------------ state changes

    def set_deep_standby(self) -> None:
        """Network standby is off: ADB port closed."""
        self.awake = False
        self.transport.reachable = False
        self.transport.connected = False

    def wake(self) -> None:
        """Panel on and ADB reachable (what a Wake-on-LAN packet does)."""
        self.awake = True
        self.transport.reachable = True

    # --------------------------------------------------------------- shell side

    def _identify(self) -> str:
        eth0 = ""
        if self.mac:
            eth0 = (
                "2: eth0: <BROADCAST,MULTICAST,UP,LOWER_UP> mtu 1500 qdisc mq state UP\n"
                f"    link/ether {self.mac.lower()} brd ff:ff:ff:ff:ff:ff\n"
            )
        return (
            f"@@TQ:serial@@\n{self.serial or ''}\n"
            "@@TQ:model@@\nSmart TV Pro\n"
            f"@@TQ:product_name@@\n{self.product_name}\n"
            "@@TQ:release@@\n14\n"
            "@@TQ:hardware@@\nmt5896\n"
            "@@TQ:client_type_product@@\nTCL-EU-MT9653-S1\n"
            "@@TQ:client_type_boot@@\n\n"
            "@@TQ:client_type@@\n\n"
            "@@TQ:client_type_ro@@\n\n"
            f"@@TQ:eth0@@\n{eth0}\n"
            "@@TQ:wlan0@@\n\n"
            f"@@TQ:inputs@@\n{INPUTS_DUMP}\n"
        )

    def _poll(self) -> str:
        if not self.awake:
            return "@@TQ:wake@@\nmWakefulness=Asleep\n"
        binder_ref = "android.os.Binder@a1b2c3"
        service = TUNER if self.active_hw == "HW2" else PASSTHROUGH
        picture = "".join(
            f"@@TQ:set_{key}@@\n{parcel(value)}\n" for key, value in self.picture.items()
        )
        return (
            "@@TQ:wake@@\nmWakefulness=Awake\n"
            f"@@TQ:set_backlight@@\n{parcel(self.backlight)}\n"
            f"{picture}"
            f"@@TQ:vrr@@\n{float_parcel(self.vrr_refresh_rate)}\n"
            "@@TQ:input@@\n"
            "  inputMap: inputId -> TvInputState\n"
            f"    {service}/{self.active_hw}: info: TvInputInfo{{id={service}/{self.active_hw}}};"
            f" state: {0 if self.input_signal else 1}\n"
            f"  mainSessionToken: {binder_ref}\n"
            "  sessionStateMap:\n"
            f"    inputId: {service}/{self.active_hw}\n"
            f"    sessionToken: {binder_ref}\n"
            "@@TQ:audio@@\n"
            "- STREAM_MUSIC:\n"
            f"   Muted: {'true' if self.muted else 'false'}\n"
            "   Min: 0\n"
            "   Max: 100\n"
            f"   streamVolume:{self.volume}\n"
        )

    def handle(self, command: str) -> str:
        """Answer one shell command like the TV would."""
        if "@@TQ:serial@@" in command:
            return self._identify()
        if "@@TQ:wake@@" in command:
            return self._poll()
        if command.startswith("dumpsys power"):
            return f"mWakefulness={'Awake' if self.awake else 'Asleep'}\n"
        if command.startswith("dumpsys audio"):
            return (
                "- STREAM_MUSIC:\n"
                f"   Muted: {'true' if self.muted else 'false'}\n"
                "   Min: 0\n"
                "   Max: 100\n"
                f"   streamVolume:{self.volume}\n"
            )
        if command.startswith("input keyevent "):
            for token in command.removeprefix("input keyevent ").split():
                self._keyevent(int(token))
            return ""
        if (match := _BACKLIGHT_SET.fullmatch(command)) is not None:
            self.backlight = int(match.group(1))
            return parcel(1)
        if (match := _PQ_SET.fullmatch(command)) is not None:
            self.picture[_PQ_SETTER_KEYS[int(match.group(1))]] = int(match.group(2))
            return parcel(1)
        if (match := _PICTURE_MODE_SET.fullmatch(command)) is not None:
            self.picture["picture_mode"] = int(match.group(1))
            return parcel(1)
        if (match := _BOOL_SET.fullmatch(command)) is not None:
            self.picture[_BOOL_SETTER_KEYS[int(match.group(1))]] = int(match.group(2))
            return parcel(1)
        if (match := _VOLUME_SET.fullmatch(command)) is not None:
            self.volume = int(match.group(1))
            return ""
        if command.endswith("--adj mute") or command.endswith("--adj unmute"):
            self.muted = command.endswith("--adj mute")
            return ""
        if (match := _VIEW_URI.search(command)) is not None:
            kind, target = match.groups()
            self.active_hw = "HW2" if kind == "channel" else unquote(target).rsplit("/", 1)[-1]
            return ""
        raise AssertionError(f"unexpected command: {command!r}")

    def settle(self) -> None:
        """Finish a delayed power-off (the panel needs a moment to go to sleep)."""
        if self.pending_sleep:
            self.pending_sleep = False
            self.awake = False

    def _keyevent(self, keycode: int) -> None:
        if keycode == 223:
            if self.sleep_delay:
                self.pending_sleep = True
            else:
                self.awake = False
        elif keycode == 224:
            self.awake = True
        elif keycode == 24:
            self.volume = min(100, self.volume + 1)
        elif keycode == 25:
            self.volume = max(0, self.volume - 1)
        elif keycode == 164:
            self.muted = not self.muted


class Fleet:
    """All simulated TVs of a test, addressed by host; also records WoL packets."""

    def __init__(self) -> None:
        self.tvs: dict[str, FakeTv] = {}
        self.wol: list[tuple[str, str]] = []
        self.wol_hook: Callable[[], Awaitable[None]] | None = None

    def add(self, host: str, **kwargs: Any) -> FakeTv:
        tv = FakeTv(host, **kwargs)
        self.tvs[host] = tv
        return tv

    def transport_factory(self, host: str, port: int = 5555, **_kwargs: Any) -> TvTransport:
        """Replacement for ``AdbTransport(host, port, adb_key_path=...)``."""
        if host not in self.tvs:
            self.add(host, reachable=False)
        return self.tvs[host].transport

    async def send_wol(self, mac: str, broadcast_ip: str = "255.255.255.255", *_a: Any) -> None:
        """Replacement for ``async_send_wol``: record the packet and wake the matching TV."""
        self.wol.append((mac, broadcast_ip))
        for tv in self.tvs.values():
            if tv.mac and tv.mac.lower() == mac.lower():
                tv.wake()
        if self.wol_hook is not None:
            await self.wol_hook()

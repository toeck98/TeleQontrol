"""Home Assistant independent protocol core of TeleQontrol.

Nothing below this package may import ``homeassistant``; the core is used by the
integration and by ``scripts/c7k_probe.py`` alike.
"""

from __future__ import annotations

from .client import TclTvClient
from .exceptions import (
    BinderTransactionError,
    TeleQontrolError,
    TvAuthError,
    TvUnreachableError,
    UnsupportedFeatureError,
)
from .models import DeviceIdentity, InputSource, PowerState, TclTvState
from .parcel import (
    build_service_call,
    parse_parcel_bool,
    parse_parcel_float32,
    parse_parcel_int32,
    parse_parcel_words,
)
from .profiles import (
    GENERIC_ANDROID_TV_PROFILE,
    KNOWN_PROFILES,
    TCL_MT9653_A14_PROFILE,
    DeviceProfile,
    SettingKind,
    SettingSpec,
    get_profile,
    resolve_profile,
)
from .transport import AdbTransport, ShellTransport
from .wol import async_send_wol, build_magic_packet, normalize_mac

__all__ = [
    "GENERIC_ANDROID_TV_PROFILE",
    "KNOWN_PROFILES",
    "TCL_MT9653_A14_PROFILE",
    "AdbTransport",
    "BinderTransactionError",
    "DeviceIdentity",
    "DeviceProfile",
    "InputSource",
    "PowerState",
    "SettingKind",
    "SettingSpec",
    "ShellTransport",
    "TclTvClient",
    "TclTvState",
    "TeleQontrolError",
    "TvAuthError",
    "TvUnreachableError",
    "UnsupportedFeatureError",
    "async_send_wol",
    "build_magic_packet",
    "build_service_call",
    "get_profile",
    "normalize_mac",
    "parse_parcel_bool",
    "parse_parcel_float32",
    "parse_parcel_int32",
    "parse_parcel_words",
    "resolve_profile",
]

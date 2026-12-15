"""Device profiles for the TeleQontrol protocol core."""

from __future__ import annotations

from .base import DeviceProfile, SettingKind, SettingSpec
from .generic import GENERIC_ANDROID_TV_PROFILE
from .mt9653_a14 import TCL_MT9653_A14_PROFILE
from .registry import KNOWN_PROFILES, get_profile, resolve_profile

__all__ = [
    "GENERIC_ANDROID_TV_PROFILE",
    "KNOWN_PROFILES",
    "TCL_MT9653_A14_PROFILE",
    "DeviceProfile",
    "SettingKind",
    "SettingSpec",
    "get_profile",
    "resolve_profile",
]

"""Profile lookup."""

from __future__ import annotations

from .base import DeviceProfile
from .generic import GENERIC_ANDROID_TV_PROFILE
from .mt9653_a14 import TCL_MT9653_A14_PROFILE

KNOWN_PROFILES: tuple[DeviceProfile, ...] = (TCL_MT9653_A14_PROFILE,)
"""Immutable list of model-specific profiles, checked in order."""


def resolve_profile(
    client_type: str | None,
    hardware: str | None,
    android_version: str | None,
) -> DeviceProfile:
    """Return the best matching profile, or the generic fallback for unknown models."""
    for profile in KNOWN_PROFILES:
        if profile.matches(client_type, hardware, android_version):
            return profile
    return GENERIC_ANDROID_TV_PROFILE


def get_profile(profile_id: str) -> DeviceProfile | None:
    """Return the profile with ``profile_id`` (including the generic one), if any."""
    for profile in (*KNOWN_PROFILES, GENERIC_ANDROID_TV_PROFILE):
        if profile.profile_id == profile_id:
            return profile
    return None

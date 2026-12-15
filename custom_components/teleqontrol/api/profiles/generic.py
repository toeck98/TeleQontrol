"""Safe fallback profile for unknown Android TV models."""

from __future__ import annotations

from .base import DeviceProfile

GENERIC_ANDROID_TV_PROFILE = DeviceProfile(
    profile_id="generic_android_tv",
    name="Generic Android TV",
    match_client_types=(),
    match_hardware=(),
    settings={},
    default_inputs=(),
)
"""Power and input handling only; no vendor-specific Binder transactions."""

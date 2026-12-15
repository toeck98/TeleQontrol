"""Device profile data structures (no Home Assistant imports)."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum

from ..models import InputSource


class SettingKind(StrEnum):
    """How the integer value of a Binder setting is interpreted."""

    NUMBER = "number"
    ENUM = "enum"
    BOOL = "bool"


@dataclass(frozen=True)
class SettingSpec:
    """Description of one Binder-backed setting.

    The setter call is ``service call <service> <setter_tx> i32 <prefix...> i32 <value>
    i32 <suffix...>``; the getter call is ``service call <service> <getter_tx> i32
    <getter_args...>``. Only settings with ``verified=True`` have been confirmed live on
    a real device; everything else is read-only until verified.
    """

    key: str
    service: str
    getter_tx: int
    setter_tx: int | None
    kind: SettingKind
    min_value: int | None = None
    max_value: int | None = None
    getter_args: tuple[int, ...] = ()
    setter_prefix_args: tuple[int, ...] = ()
    setter_suffix_args: tuple[int, ...] = ()
    enum_map: dict[int, str] = field(default_factory=dict, hash=False)
    verified: bool = False


@dataclass(frozen=True)
class DeviceProfile:
    """Model-specific knowledge: matching rules, settings and defaults.

    Profiles are immutable value objects. Every client holds its own reference, so a
    profile chosen for one TV never influences another TV.

    Matching: if the TV reports a client type, it must equal one of
    ``match_client_types`` (case-insensitive). Only when no client type is known the
    hardware name is used. If ``match_android_versions`` is non-empty and the Android
    release is known, its major version must be listed.
    """

    profile_id: str
    name: str
    match_client_types: tuple[str, ...]
    match_hardware: tuple[str, ...]
    settings: dict[str, SettingSpec] = field(default_factory=dict, hash=False)
    default_inputs: tuple[InputSource, ...] = ()
    sleep_keyevent: int = 223
    wakeup_keyevent: int = 224
    match_android_versions: tuple[str, ...] = ()
    poll_active_input: bool = False
    poll_audio: bool = False
    vrr_refresh_rate_tx: int | None = None

    def matches(
        self,
        client_type: str | None,
        hardware: str | None,
        android_version: str | None = None,
    ) -> bool:
        """Return True if this profile is applicable to the described device."""
        if client_type:
            wanted = {c.lower() for c in self.match_client_types}
            if client_type.strip().lower() not in wanted:
                return False
        elif hardware:
            wanted = {h.lower() for h in self.match_hardware}
            if hardware.strip().lower() not in wanted:
                return False
        else:
            return False
        if self.match_android_versions and android_version:
            major = android_version.strip().split(".", 1)[0]
            if major not in self.match_android_versions:
                return False
        return True

    def verified_settings(self) -> list[SettingSpec]:
        """Return all settings that have been verified on a real device."""
        return [spec for spec in self.settings.values() if spec.verified]

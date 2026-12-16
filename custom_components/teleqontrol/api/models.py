"""Plain data models shared by the protocol core (no Home Assistant imports)."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum


class PowerState(StrEnum):
    """Power state of a TV as seen by the integration."""

    ON = "on"
    STANDBY = "standby"
    WAKING = "waking"
    OFF = "off"


@dataclass(frozen=True)
class InputSource:
    """A selectable TV input (HDMI passthrough or tuner)."""

    input_id: str
    label: str
    is_tuner: bool = False


@dataclass(frozen=True)
class DeviceIdentity:
    """Static identification data read from a TV."""

    serial: str | None
    model: str | None
    client_type: str | None
    hardware: str | None
    android_version: str | None
    mac: str | None
    inputs: tuple[InputSource, ...] = ()


@dataclass(frozen=True)
class TclTvState:
    """Snapshot of the dynamic TV state returned by a single poll."""

    power: PowerState
    is_reachable: bool
    wakefulness: str | None = None
    backlight: int | None = None
    active_input: str | None = None
    input_signal: bool | None = None
    volume: int | None = None
    is_muted: bool | None = None
    vrr_refresh_rate: float | None = None
    settings: dict[str, int | bool] = field(default_factory=dict)

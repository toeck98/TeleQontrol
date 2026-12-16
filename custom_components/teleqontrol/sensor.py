"""Sensor platform: read-only diagnostics (HDR mode, VRR refresh rate, picture mode)."""

from __future__ import annotations

from typing import TYPE_CHECKING

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.helpers.entity import EntityCategory

from .api import SettingSpec
from .entity import TeleQontrolEntity

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant
    from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

    from . import TeleQontrolConfigEntry
    from .coordinator import TeleQontrolCoordinator


async def async_setup_entry(
    hass: HomeAssistant,
    entry: TeleQontrolConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the diagnostic sensors the TV's profile supports."""
    runtime = entry.runtime_data
    profile = runtime.client.profile
    coordinator, unique_id = runtime.coordinator, runtime.entry_unique_id
    verified = {spec.key: spec for spec in profile.verified_settings()}
    entities: list[SensorEntity] = []
    hdr_mode = verified.get("hdr_mode")
    if hdr_mode is not None:
        entities.append(TeleQontrolHdrModeSensor(coordinator, unique_id, hdr_mode))
    if profile.vrr_refresh_rate_tx is not None:
        entities.append(TeleQontrolVrrRefreshRateSensor(coordinator, unique_id))
    picture_mode = verified.get("picture_mode")
    if picture_mode is not None and picture_mode.setter_tx is None:
        entities.append(TeleQontrolPictureModeSensor(coordinator, unique_id, picture_mode))
    async_add_entities(entities)


class _DiagnosticSensor(TeleQontrolEntity, SensorEntity):
    """Common base: diagnostic category, no value unless the TV is on."""

    _attr_entity_category = EntityCategory.DIAGNOSTIC


class TeleQontrolHdrModeSensor(_DiagnosticSensor):
    """Active HDR format of the panel."""

    _attr_translation_key = "hdr_mode"
    _attr_device_class = SensorDeviceClass.ENUM

    def __init__(
        self, coordinator: TeleQontrolCoordinator, unique_id: str, spec: SettingSpec
    ) -> None:
        """Create the HDR mode sensor (names come from the profile's ``HDR_MODES`` map)."""
        super().__init__(coordinator, unique_id, "hdr_mode")
        self._enum_map = dict(spec.enum_map)
        self._attr_options = list(self._enum_map.values())

    @property
    def native_value(self) -> str | None:
        """Name of the HDR format, ``None`` in standby or for unknown IDs."""
        if not self.is_awake:
            return None
        raw = self.coordinator.data.settings.get("hdr_mode")
        return None if raw is None else self._enum_map.get(int(raw))


class TeleQontrolVrrRefreshRateSensor(_DiagnosticSensor):
    """Refresh rate negotiated for variable refresh rate."""

    _attr_translation_key = "vrr_refresh_rate"
    _attr_device_class = SensorDeviceClass.FREQUENCY
    _attr_native_unit_of_measurement = "Hz"
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_suggested_display_precision = 0

    def __init__(self, coordinator: TeleQontrolCoordinator, unique_id: str) -> None:
        """Create the VRR refresh rate sensor."""
        super().__init__(coordinator, unique_id, "vrr_refresh_rate")

    @property
    def native_value(self) -> float | None:
        """Refresh rate in Hz, ``None`` in standby."""
        if not self.is_awake:
            return None
        rate: float | None = self.coordinator.data.vrr_refresh_rate
        return rate


class TeleQontrolPictureModeSensor(_DiagnosticSensor):
    """Current picture mode (read-only until the setter is write-verified).

    Deliberately not an ``ENUM`` sensor: SDR picture-mode IDs are not mapped yet and
    surface as ``mode_<id>``, which Home Assistant would reject for an enum sensor.
    """

    _attr_translation_key = "picture_mode"

    def __init__(
        self, coordinator: TeleQontrolCoordinator, unique_id: str, spec: SettingSpec
    ) -> None:
        """Create the picture mode sensor."""
        super().__init__(coordinator, unique_id, "picture_mode")
        self._enum_map = dict(spec.enum_map)

    @property
    def native_value(self) -> str | None:
        """Mapped mode name, ``mode_<id>`` for unmapped IDs, ``None`` in standby."""
        if not self.is_awake:
            return None
        raw = self.coordinator.data.settings.get("picture_mode")
        if raw is None:
            return None
        return self._enum_map.get(int(raw), f"mode_{int(raw)}")

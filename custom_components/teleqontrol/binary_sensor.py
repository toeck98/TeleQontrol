"""Binary sensor platform: read-only diagnostics (eARC, HDMI signal). VRR/ALLM are switches."""

from __future__ import annotations

from typing import TYPE_CHECKING

from homeassistant.components.binary_sensor import BinarySensorDeviceClass, BinarySensorEntity
from homeassistant.helpers.entity import EntityCategory

from .api import SettingSpec
from .const import BINARY_SENSOR_TRANSLATION_KEYS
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
    """Add diagnostic binary sensors for verified read-only settings and HDMI signal."""
    runtime = entry.runtime_data
    entities: list[BinarySensorEntity] = [
        TeleQontrolSettingBinarySensor(
            runtime.coordinator,
            runtime.entry_unique_id,
            spec,
            BINARY_SENSOR_TRANSLATION_KEYS[spec.key],
        )
        for spec in runtime.client.profile.verified_settings()
        if spec.key in BINARY_SENSOR_TRANSLATION_KEYS and spec.setter_tx is None
    ]
    if runtime.client.profile.poll_active_input:
        entities.append(
            TeleQontrolHdmiSignalBinarySensor(runtime.coordinator, runtime.entry_unique_id)
        )
    async_add_entities(entities)


class TeleQontrolSettingBinarySensor(TeleQontrolEntity, BinarySensorEntity):
    """Diagnostic on/off state of a read-only setting."""

    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(
        self,
        coordinator: TeleQontrolCoordinator,
        unique_id: str,
        spec: SettingSpec,
        translation_key: str,
    ) -> None:
        """Create the binary sensor of ``spec``."""
        super().__init__(coordinator, unique_id, spec.key)
        self._key = spec.key
        self._attr_translation_key = translation_key

    @property
    def is_on(self) -> bool | None:
        """State of the setting; ``None`` while the TV is in standby or unknown."""
        if not self.is_awake:
            return None
        value = self.coordinator.data.settings.get(self._key)
        return None if value is None else bool(value)


class TeleQontrolHdmiSignalBinarySensor(TeleQontrolEntity, BinarySensorEntity):
    """Whether the active TV/HDMI input currently carries an active signal."""

    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY
    _attr_translation_key = "hdmi_signal"

    def __init__(self, coordinator: TeleQontrolCoordinator, unique_id: str) -> None:
        """Create the active-input HDMI signal sensor."""
        super().__init__(coordinator, unique_id, "hdmi_signal")

    @property
    def is_on(self) -> bool | None:
        """True when the active input reports ``INPUT_STATE_CONNECTED`` (0)."""
        if not self.is_awake:
            return None
        signal: bool | None = self.coordinator.data.input_signal
        return signal

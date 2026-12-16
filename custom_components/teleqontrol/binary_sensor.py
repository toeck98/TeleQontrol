"""Binary sensor platform: read-only diagnostics (eARC). VRR/ALLM are switches."""

from __future__ import annotations

from typing import TYPE_CHECKING

from homeassistant.components.binary_sensor import BinarySensorEntity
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
    """Add a diagnostic binary sensor per verified, read-only boolean setting."""
    runtime = entry.runtime_data
    async_add_entities(
        TeleQontrolSettingBinarySensor(
            runtime.coordinator,
            runtime.entry_unique_id,
            spec,
            BINARY_SENSOR_TRANSLATION_KEYS[spec.key],
        )
        for spec in runtime.client.profile.verified_settings()
        if spec.key in BINARY_SENSOR_TRANSLATION_KEYS and spec.setter_tx is None
    )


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

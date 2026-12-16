"""Number platform: verified, writable picture settings of the TV's profile."""

from __future__ import annotations

from typing import TYPE_CHECKING

from homeassistant.components.number import NumberEntity, NumberMode
from homeassistant.const import PERCENTAGE

from .api import SettingKind, SettingSpec
from .entity import TeleQontrolEntity

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant
    from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

    from . import TeleQontrolConfigEntry
    from .coordinator import TeleQontrolCoordinator

_UNITS: dict[str, str] = {"backlight": PERCENTAGE}


async def async_setup_entry(
    hass: HomeAssistant,
    entry: TeleQontrolConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add one slider per verified, writable number setting of the profile."""
    runtime = entry.runtime_data
    async_add_entities(
        TeleQontrolSettingNumber(runtime.coordinator, runtime.entry_unique_id, spec)
        for spec in runtime.client.profile.verified_settings()
        if spec.kind is SettingKind.NUMBER and spec.setter_tx is not None
    )


class TeleQontrolSettingNumber(TeleQontrolEntity, NumberEntity):
    """A verified 0..100 style setting (backlight, brightness, contrast, sharpness)."""

    _attr_native_step = 1
    _attr_mode = NumberMode.SLIDER

    def __init__(
        self, coordinator: TeleQontrolCoordinator, unique_id: str, spec: SettingSpec
    ) -> None:
        """Create the number entity of ``spec``."""
        super().__init__(coordinator, unique_id, spec.key)
        self._key = spec.key
        self._attr_translation_key = spec.key
        self._attr_native_min_value = spec.min_value if spec.min_value is not None else 0
        self._attr_native_max_value = spec.max_value if spec.max_value is not None else 100
        self._attr_native_unit_of_measurement = _UNITS.get(spec.key)

    @property
    def available(self) -> bool:
        """Only readable and writable while the TV is on."""
        return bool(super().available) and self.is_awake

    @property
    def native_value(self) -> float | None:
        """Current value, ``None`` while unknown (standby, failed read)."""
        if not self.is_awake:
            return None
        value = self.coordinator.data.settings.get(self._key)
        return None if value is None else int(value)

    async def async_set_native_value(self, value: float) -> None:
        """Write the value."""
        await self.coordinator.async_set_setting(self._key, round(value))

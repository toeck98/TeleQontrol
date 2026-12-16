"""Number platform: panel backlight."""

from __future__ import annotations

from typing import TYPE_CHECKING

from homeassistant.components.number import NumberEntity, NumberMode
from homeassistant.const import PERCENTAGE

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
    """Add the backlight slider if the TV's profile supports writing it."""
    runtime = entry.runtime_data
    spec = runtime.client.profile.settings.get("backlight")
    if spec is None or spec.setter_tx is None or not spec.verified:
        return
    async_add_entities([TeleQontrolBacklightNumber(runtime.coordinator, runtime.entry_unique_id)])


class TeleQontrolBacklightNumber(TeleQontrolEntity, NumberEntity):
    """Backlight level of the panel in percent."""

    _attr_translation_key = "backlight"
    _attr_native_min_value = 0
    _attr_native_max_value = 100
    _attr_native_step = 1
    _attr_native_unit_of_measurement = PERCENTAGE
    _attr_mode = NumberMode.SLIDER

    def __init__(self, coordinator: TeleQontrolCoordinator, unique_id: str) -> None:
        """Create the backlight number."""
        super().__init__(coordinator, unique_id, "backlight")

    @property
    def available(self) -> bool:
        """Only readable and writable while the TV is on."""
        return bool(super().available) and self.is_awake

    @property
    def native_value(self) -> float | None:
        """Current backlight level."""
        backlight: int | None = self.coordinator.data.backlight
        return backlight

    async def async_set_native_value(self, value: float) -> None:
        """Set the backlight level."""
        await self.coordinator.async_set_backlight(round(value))

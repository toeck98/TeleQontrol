"""Select platform: input source."""

from __future__ import annotations

from typing import TYPE_CHECKING

from homeassistant.components.select import SelectEntity
from homeassistant.exceptions import ServiceValidationError

from .const import DOMAIN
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
    """Add the input select."""
    runtime = entry.runtime_data
    async_add_entities([TeleQontrolInputSelect(runtime.coordinator, runtime.entry_unique_id)])


class TeleQontrolInputSelect(TeleQontrolEntity, SelectEntity):
    """Input source selector (HDMI inputs and tuner, with user aliases)."""

    _attr_translation_key = "input_source"

    def __init__(self, coordinator: TeleQontrolCoordinator, unique_id: str) -> None:
        """Create the input select."""
        super().__init__(coordinator, unique_id, "input_source")

    @property
    def available(self) -> bool:
        """Inputs can only be switched while the TV is on."""
        return bool(super().available) and self.is_awake

    @property
    def options(self) -> list[str]:
        """Names of all inputs."""
        return list(self.coordinator.input_label_map().values())

    @property
    def current_option(self) -> str | None:
        """Name of the active input, if known."""
        active: str | None = self.coordinator.data.active_input
        if active is None:
            return None
        label: str | None = self.coordinator.input_label_map().get(active)
        return label

    async def async_select_option(self, option: str) -> None:
        """Switch to the input with the given name."""
        for input_id, label in self.coordinator.input_label_map().items():
            if label == option:
                await self.coordinator.async_select_input(input_id)
                return
        raise ServiceValidationError(
            translation_domain=DOMAIN,
            translation_key="unknown_source",
            translation_placeholders={"source": option},
        )

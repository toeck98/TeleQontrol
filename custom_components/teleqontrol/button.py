"""Button platform: Wake-on-LAN and manual refresh."""

from __future__ import annotations

from typing import TYPE_CHECKING

from homeassistant.components.button import ButtonEntity
from homeassistant.helpers.entity import EntityCategory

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
    """Add the Wake-on-LAN and refresh buttons."""
    runtime = entry.runtime_data
    async_add_entities(
        [
            TeleQontrolWolButton(runtime.coordinator, runtime.entry_unique_id),
            TeleQontrolRefreshButton(runtime.coordinator, runtime.entry_unique_id),
        ]
    )


class TeleQontrolWolButton(TeleQontrolEntity, ButtonEntity):
    """Send a Wake-on-LAN magic packet (raises a clear error if the MAC is unknown)."""

    _attr_translation_key = "wake_on_lan"

    def __init__(self, coordinator: TeleQontrolCoordinator, unique_id: str) -> None:
        """Create the Wake-on-LAN button."""
        super().__init__(coordinator, unique_id, "wake_on_lan")

    async def async_press(self) -> None:
        """Send the magic packet."""
        await self.coordinator.async_send_wol()


class TeleQontrolRefreshButton(TeleQontrolEntity, ButtonEntity):
    """Poll the TV immediately."""

    _attr_translation_key = "refresh"
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator: TeleQontrolCoordinator, unique_id: str) -> None:
        """Create the refresh button."""
        super().__init__(coordinator, unique_id, "refresh")

    async def async_press(self) -> None:
        """Refresh the TV state."""
        await self.coordinator.async_refresh()

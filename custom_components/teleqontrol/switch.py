"""Switch platform: verified, writable boolean settings (VRR, ALLM)."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from homeassistant.components.switch import SwitchEntity

from .api import SettingKind, SettingSpec
from .const import SWITCH_TRANSLATION_KEYS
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
    """Add one switch per verified, writable boolean setting of the profile."""
    runtime = entry.runtime_data
    async_add_entities(
        TeleQontrolSettingSwitch(runtime.coordinator, runtime.entry_unique_id, spec)
        for spec in runtime.client.profile.verified_settings()
        if spec.kind is SettingKind.BOOL
        and spec.setter_tx is not None
        and spec.key in SWITCH_TRANSLATION_KEYS
    )


class TeleQontrolSettingSwitch(TeleQontrolEntity, SwitchEntity):
    """A verified, writable on/off setting (VRR, ALLM)."""

    def __init__(
        self, coordinator: TeleQontrolCoordinator, unique_id: str, spec: SettingSpec
    ) -> None:
        """Create the switch of ``spec``."""
        super().__init__(coordinator, unique_id, spec.key)
        self._key = spec.key
        self._attr_translation_key = SWITCH_TRANSLATION_KEYS[spec.key]

    @property
    def is_on(self) -> bool | None:
        """State of the setting; ``None`` while the TV is in standby or unknown."""
        if not self.is_awake:
            return None
        value = self.coordinator.data.settings.get(self._key)
        return None if value is None else bool(value)

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Enable the setting."""
        await self.coordinator.async_set_setting(self._key, True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Disable the setting."""
        await self.coordinator.async_set_setting(self._key, False)

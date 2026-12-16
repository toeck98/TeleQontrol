"""Select platform: input source."""

from __future__ import annotations

from typing import TYPE_CHECKING

from homeassistant.components.select import SelectEntity
from homeassistant.exceptions import ServiceValidationError

from .api import SettingKind, SettingSpec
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
    """Add the input select plus one select per verified, writable enum setting."""
    runtime = entry.runtime_data
    entities: list[SelectEntity] = [
        TeleQontrolInputSelect(runtime.coordinator, runtime.entry_unique_id)
    ]
    entities.extend(
        TeleQontrolSettingSelect(runtime.coordinator, runtime.entry_unique_id, spec)
        for spec in runtime.client.profile.verified_settings()
        if spec.kind is SettingKind.ENUM and spec.setter_tx is not None and spec.enum_map
    )
    async_add_entities(entities)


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


class TeleQontrolSettingSelect(TeleQontrolEntity, SelectEntity):
    """A verified enum picture setting (picture mode, colour temperature, motion clarity)."""

    def __init__(
        self, coordinator: TeleQontrolCoordinator, unique_id: str, spec: SettingSpec
    ) -> None:
        """Create the select of ``spec``."""
        super().__init__(coordinator, unique_id, spec.key)
        self._key = spec.key
        self._enum_map = dict(spec.enum_map)
        self._attr_translation_key = spec.key
        self._attr_options = list(self._enum_map.values())

    @property
    def available(self) -> bool:
        """Only readable and writable while the TV is on."""
        return bool(super().available) and self.is_awake

    @property
    def current_option(self) -> str | None:
        """Mapped name of the current value; ``None`` in standby or for unmapped IDs."""
        if not self.is_awake:
            return None
        raw = self.coordinator.data.settings.get(self._key)
        if raw is None:
            return None
        return self._enum_map.get(int(raw))

    async def async_select_option(self, option: str) -> None:
        """Write the raw value that belongs to ``option``."""
        for raw, name in self._enum_map.items():
            if name == option:
                await self.coordinator.async_set_setting(self._key, raw)
                return
        raise ServiceValidationError(
            translation_domain=DOMAIN,
            translation_key="unknown_option",
            translation_placeholders={"option": option},
        )

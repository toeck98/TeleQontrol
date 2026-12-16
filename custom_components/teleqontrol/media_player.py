"""Media player platform: power, source and volume of one TV."""

from __future__ import annotations

from typing import TYPE_CHECKING

from homeassistant.components.media_player import (
    MediaPlayerDeviceClass,
    MediaPlayerEntity,
    MediaPlayerEntityFeature,
    MediaPlayerState,
)
from homeassistant.exceptions import ServiceValidationError

from .api import PowerState
from .const import DOMAIN
from .entity import TeleQontrolEntity

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant
    from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

    from . import TeleQontrolConfigEntry
    from .coordinator import TeleQontrolCoordinator

_MAX_VOLUME = 100


async def async_setup_entry(
    hass: HomeAssistant,
    entry: TeleQontrolConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the media player of this TV."""
    runtime = entry.runtime_data
    async_add_entities([TeleQontrolMediaPlayer(runtime.coordinator, runtime.entry_unique_id)])


class TeleQontrolMediaPlayer(TeleQontrolEntity, MediaPlayerEntity):
    """The TV as a Home Assistant media player."""

    _attr_name = None
    _attr_device_class = MediaPlayerDeviceClass.TV
    _attr_supported_features = (
        MediaPlayerEntityFeature.TURN_ON
        | MediaPlayerEntityFeature.TURN_OFF
        | MediaPlayerEntityFeature.SELECT_SOURCE
        | MediaPlayerEntityFeature.VOLUME_SET
        | MediaPlayerEntityFeature.VOLUME_MUTE
        | MediaPlayerEntityFeature.VOLUME_STEP
    )

    def __init__(self, coordinator: TeleQontrolCoordinator, unique_id: str) -> None:
        """Create the media player."""
        super().__init__(coordinator, unique_id, "media_player")

    @property
    def state(self) -> MediaPlayerState:
        """ON while on or waking (optimistic), OFF in standby or when unreachable."""
        if self.power_state in (PowerState.ON, PowerState.WAKING):
            return MediaPlayerState.ON
        return MediaPlayerState.OFF

    @property
    def source_list(self) -> list[str]:
        """Names of all inputs (user aliases take precedence)."""
        return list(self.coordinator.input_label_map().values())

    @property
    def source(self) -> str | None:
        """Name of the active input, if known."""
        active: str | None = self.coordinator.data.active_input
        if active is None:
            return None
        label: str | None = self.coordinator.input_label_map().get(active)
        return label

    @property
    def volume_level(self) -> float | None:
        """Volume as a fraction between 0.0 and 1.0."""
        volume: int | None = self.coordinator.data.volume
        if volume is None:
            return None
        level: float = min(max(volume / _MAX_VOLUME, 0.0), 1.0)
        return level

    @property
    def is_volume_muted(self) -> bool | None:
        """Whether the TV is muted."""
        muted: bool | None = self.coordinator.data.is_muted
        return muted

    async def async_turn_on(self) -> None:
        """Turn the TV on (Wake-on-LAN + ADB wake)."""
        await self.coordinator.async_turn_on()

    async def async_turn_off(self) -> None:
        """Turn the TV off (network standby)."""
        await self.coordinator.async_turn_off()

    async def async_select_source(self, source: str) -> None:
        """Switch to the input with the given name."""
        for input_id, label in self.coordinator.input_label_map().items():
            if label == source:
                await self.coordinator.async_select_input(input_id)
                return
        raise ServiceValidationError(
            translation_domain=DOMAIN,
            translation_key="unknown_source",
            translation_placeholders={"source": source},
        )

    async def async_set_volume_level(self, volume: float) -> None:
        """Set the volume (0.0..1.0)."""
        await self.coordinator.async_set_volume(round(volume * _MAX_VOLUME))

    async def async_mute_volume(self, mute: bool) -> None:
        """Mute or unmute the TV."""
        await self.coordinator.async_set_mute(mute)

    async def async_volume_up(self) -> None:
        """Press volume up."""
        await self.coordinator.async_volume_step(up=True)

    async def async_volume_down(self) -> None:
        """Press volume down."""
        await self.coordinator.async_volume_step(up=False)

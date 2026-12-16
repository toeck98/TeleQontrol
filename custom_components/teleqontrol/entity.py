"""Base entity shared by all TeleQontrol platforms."""

from __future__ import annotations

from homeassistant.helpers.device_registry import CONNECTION_NETWORK_MAC, DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .api import PowerState
from .const import DOMAIN
from .coordinator import TeleQontrolCoordinator


class TeleQontrolEntity(CoordinatorEntity[TeleQontrolCoordinator]):
    """Entity of one TV; all entities of an entry share a single device."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: TeleQontrolCoordinator, unique_id: str, key: str) -> None:
        """Create an entity ``key`` of the TV identified by ``unique_id``."""
        super().__init__(coordinator)
        identity = coordinator.identity
        self._attr_unique_id = f"{unique_id}_{key}"
        info = DeviceInfo(
            identifiers={(DOMAIN, unique_id)},
            name=coordinator.config_entry.title,
            manufacturer="TCL",
            model=identity.model,
            sw_version=identity.android_version,
            hw_version=identity.hardware,
        )
        if coordinator.client.mac:
            info["connections"] = {(CONNECTION_NETWORK_MAC, coordinator.client.mac.lower())}
        self._attr_device_info = info

    @property
    def power_state(self) -> PowerState:
        """Current power state of the TV."""
        power: PowerState = self.coordinator.data.power
        return power

    @property
    def is_awake(self) -> bool:
        """Whether the TV is on (settings and inputs can be read and written)."""
        return self.power_state is PowerState.ON

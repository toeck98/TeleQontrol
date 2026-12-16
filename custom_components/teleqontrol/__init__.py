"""TeleQontrol - software-only control of TCL Google TV via ADB and Wake-on-LAN.

One config entry is one TV. Every entry owns its own :class:`TclTvClient` and
:class:`TeleQontrolCoordinator` on ``entry.runtime_data``; nothing is shared through
``hass.data`` (except the ADB key *file*, which all entries read).

Home Assistant is only imported for typing at module level, so that importing the
protocol core (``custom_components.teleqontrol.api``) - e.g. from ``scripts/c7k_probe.py``
- works without Home Assistant installed. The runtime imports happen in the setup
functions below.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any

from .const import (
    CONF_BROADCAST_IP,
    CONF_MAC,
    DEFAULT_BROADCAST_IP,
    DEFAULT_PORT,
    DOMAIN,
    PLATFORMS,
)

if TYPE_CHECKING:
    from homeassistant.config_entries import ConfigEntry
    from homeassistant.core import HomeAssistant

    from .coordinator import TeleQontrolRuntimeData

type TeleQontrolConfigEntry = ConfigEntry[TeleQontrolRuntimeData]

_LOGGER = logging.getLogger(__name__)

__all__ = [
    "DOMAIN",
    "TeleQontrolConfigEntry",
    "async_setup_entry",
    "async_unload_entry",
]


async def async_setup_entry(hass: HomeAssistant, entry: TeleQontrolConfigEntry) -> bool:
    """Set up one TV from a config entry."""
    from homeassistant.const import CONF_HOST, CONF_PORT
    from homeassistant.exceptions import ConfigEntryNotReady

    from .adb_keys import async_ensure_adb_key
    from .api import TclTvClient, TeleQontrolError, TvAuthError, TvUnreachableError
    from .coordinator import TeleQontrolCoordinator, TeleQontrolRuntimeData, get_option
    from .identity import identity_from_data, identity_to_data, profile_from_data
    from .services import async_register_services

    key_path = await async_ensure_adb_key(hass, entry.data)
    client = TclTvClient(
        entry.data[CONF_HOST],
        entry.data.get(CONF_PORT, DEFAULT_PORT),
        mac=entry.data.get(CONF_MAC),
        broadcast_ip=get_option(entry, CONF_BROADCAST_IP, None) or DEFAULT_BROADCAST_IP,
        profile=profile_from_data(entry.data),
        adb_key_path=key_path,
    )
    try:
        try:
            identity = await client.async_identify()
        except TvUnreachableError:
            # Deep standby while Home Assistant starts: use the identity stored by the
            # config flow instead of failing the setup (the TV simply shows as off).
            _LOGGER.debug("TV %s unreachable during setup, using stored identity", entry.title)
            identity = identity_from_data(entry.data)
        except TvAuthError as err:
            raise ConfigEntryNotReady("The TV has not authorized the ADB key yet") from err
        except TeleQontrolError as err:
            raise ConfigEntryNotReady(f"Could not identify the TV: {err}") from err
        else:
            _persist_identity(hass, entry, identity_to_data(identity), identity.mac)

        unique_id = entry.unique_id or entry.entry_id
        coordinator = TeleQontrolCoordinator(hass, entry, client, identity)
        await coordinator.async_config_entry_first_refresh()
    except Exception:
        await client.async_close()
        raise

    entry.runtime_data = TeleQontrolRuntimeData(
        client=client,
        coordinator=coordinator,
        identity=identity,
        entry_unique_id=unique_id,
    )
    entry.async_on_unload(entry.add_update_listener(_async_update_listener))
    await hass.config_entries.async_forward_entry_setups(entry, list(PLATFORMS))
    async_register_services(hass)
    return True


def _persist_identity(
    hass: HomeAssistant,
    entry: TeleQontrolConfigEntry,
    identity_data: dict[str, Any],
    detected_mac: str | None,
) -> None:
    """Store a freshly identified TV in the entry (before the update listener exists).

    Empty readings never overwrite what is already stored.
    """
    new_data = {**entry.data, **{key: value for key, value in identity_data.items() if value}}
    if not new_data.get(CONF_MAC) and detected_mac:
        new_data[CONF_MAC] = detected_mac
    if new_data != dict(entry.data):
        hass.config_entries.async_update_entry(entry, data=new_data)


async def _async_update_listener(hass: HomeAssistant, entry: TeleQontrolConfigEntry) -> None:
    """Reload the entry when its options changed."""
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: TeleQontrolConfigEntry) -> bool:
    """Unload one TV: platforms first, then its coordinator and ADB connection."""
    from homeassistant.config_entries import ConfigEntryState

    from .services import async_unregister_services

    unload_ok: bool = await hass.config_entries.async_unload_platforms(entry, list(PLATFORMS))
    if unload_ok:
        runtime = entry.runtime_data
        await runtime.coordinator.async_shutdown()
        await runtime.client.async_close()
        # The domain actions are shared by all TVs: keep them while another TV is loaded.
        if not any(
            other.entry_id != entry.entry_id and other.state is ConfigEntryState.LOADED
            for other in hass.config_entries.async_entries(DOMAIN)
        ):
            async_unregister_services(hass)
    return unload_ok

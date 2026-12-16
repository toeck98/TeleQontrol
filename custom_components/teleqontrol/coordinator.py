"""Per-TV data update coordinator and runtime data."""

from __future__ import annotations

import dataclasses
import logging
import time
from collections.abc import Awaitable, Mapping
from dataclasses import dataclass
from datetime import timedelta
from typing import TYPE_CHECKING, Any, TypeVar

from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import (
    DeviceIdentity,
    PowerState,
    TclTvClient,
    TclTvState,
    TeleQontrolError,
    TvAuthError,
    TvUnreachableError,
    async_send_wol,
)
from .const import (
    CONF_BROADCAST_IP,
    CONF_INPUT_ALIASES,
    CONF_SCAN_INTERVAL,
    CONF_STANDBY_SCAN_INTERVAL,
    DEFAULT_BROADCAST_IP,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
    MAX_SCAN_INTERVAL,
    MIN_SCAN_INTERVAL,
    STANDBY_SCAN_INTERVAL,
)

if TYPE_CHECKING:
    from homeassistant.config_entries import ConfigEntry

_LOGGER = logging.getLogger(__name__)

_T = TypeVar("_T")

POWER_OFF_GRACE = 8.0
"""Seconds after a power-off command during which a stale ``Awake`` poll is ignored."""

_KEYCODE_VOLUME_UP = 24
_KEYCODE_VOLUME_DOWN = 25


def _monotonic() -> float:
    """Indirection for ``time.monotonic`` (patched in tests)."""
    return time.monotonic()


def get_option(entry: ConfigEntry[Any], key: str, default: Any) -> Any:
    """Return ``entry.options[key]``, else ``entry.data[key]``, else ``default``."""
    if key in entry.options:
        return entry.options[key]
    return entry.data.get(key, default)


def _clamp_interval(value: Any, default: int) -> int:
    try:
        seconds = int(value)
    except (TypeError, ValueError):
        seconds = default
    return max(MIN_SCAN_INTERVAL, min(MAX_SCAN_INTERVAL, seconds))


@dataclass
class TeleQontrolRuntimeData:
    """Everything one TV config entry owns; stored on ``entry.runtime_data``."""

    client: TclTvClient
    coordinator: TeleQontrolCoordinator
    identity: DeviceIdentity
    entry_unique_id: str


class TeleQontrolCoordinator(DataUpdateCoordinator[TclTvState]):
    """Polls one TV and exposes its control methods to the entities.

    The polling interval adapts to the power state: ``scan_interval`` while the TV is
    on (or waking), ``standby_scan_interval`` while it is in standby or off.
    """

    def __init__(
        self,
        hass: Any,
        entry: ConfigEntry[Any],
        client: TclTvClient,
        identity: DeviceIdentity,
    ) -> None:
        """Create the coordinator of one TV; it shares nothing with other TVs."""
        self.client = client
        self.identity = identity
        self.scan_interval = _clamp_interval(
            get_option(entry, CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL), DEFAULT_SCAN_INTERVAL
        )
        self.standby_scan_interval = _clamp_interval(
            get_option(entry, CONF_STANDBY_SCAN_INTERVAL, STANDBY_SCAN_INTERVAL),
            STANDBY_SCAN_INTERVAL,
        )
        self._waking = False
        self._standby_hold_until = 0.0
        self._unreachable_logged = False
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=f"{DOMAIN} {entry.title}",
            update_interval=timedelta(seconds=self.scan_interval),
        )

    # ------------------------------------------------------------------- polling

    async def _async_update_data(self) -> TclTvState:
        if self._waking:
            return TclTvState(power=PowerState.WAKING, is_reachable=False)
        try:
            state = await self.client.async_poll_state()
        except TvUnreachableError:
            state = TclTvState(power=PowerState.OFF, is_reachable=False)
        except TvAuthError as err:
            raise UpdateFailed("The TV rejected the ADB key; authorize it on the TV") from err
        except TeleQontrolError as err:
            raise UpdateFailed(f"Error communicating with the TV: {err}") from err
        state = self._apply_power_off_hold(state)
        self._log_reachability(state)
        self._apply_interval(state)
        return state

    def _apply_power_off_hold(self, state: TclTvState) -> TclTvState:
        """Mask a stale ``Awake`` reading right after a power-off command."""
        if state.power is not PowerState.ON:
            self._standby_hold_until = 0.0
        elif _monotonic() < self._standby_hold_until:
            return TclTvState(power=PowerState.STANDBY, is_reachable=True)
        return state

    def _log_reachability(self, state: TclTvState) -> None:
        """Log an unreachable TV exactly once (deep standby would flood the log)."""
        if state.power is PowerState.WAKING:
            return
        if not state.is_reachable:
            if not self._unreachable_logged:
                self._unreachable_logged = True
                _LOGGER.info("%s is not reachable (standby or off)", self.config_entry.title)
        elif self._unreachable_logged:
            self._unreachable_logged = False
            _LOGGER.info("%s is reachable again", self.config_entry.title)

    def _apply_interval(self, state: TclTvState) -> None:
        awake = state.power in (PowerState.ON, PowerState.WAKING)
        seconds = self.scan_interval if awake else self.standby_scan_interval
        self.update_interval = timedelta(seconds=seconds)

    def _publish(self, state: TclTvState) -> None:
        """Push an optimistic state to the entities."""
        self._apply_interval(state)
        self.async_set_updated_data(state)

    def _optimistic(self, **changes: Any) -> None:
        if self.data is not None:
            self._publish(dataclasses.replace(self.data, **changes))

    # ------------------------------------------------------------------ commands

    async def _run(self, awaitable: Awaitable[_T]) -> _T:
        """Await a client call and map protocol errors to Home Assistant errors."""
        try:
            return await awaitable
        except TvUnreachableError as err:
            raise HomeAssistantError(
                translation_domain=DOMAIN, translation_key="tv_unreachable"
            ) from err
        except (TeleQontrolError, ValueError) as err:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="command_failed",
                translation_placeholders={"error": str(err)},
            ) from err

    async def async_turn_on(self) -> None:
        """Wake the TV (Wake-on-LAN + ADB) while reporting an optimistic waking state."""
        self._waking = True
        self._publish(TclTvState(power=PowerState.WAKING, is_reachable=False))
        try:
            woke = await self._run(self.client.async_power_on())
        finally:
            self._waking = False
        if not woke:
            _LOGGER.warning("%s did not report an awake state in time", self.config_entry.title)
        await self.async_refresh()

    async def async_turn_off(self) -> None:
        """Put the TV into standby."""
        await self._run(self.client.async_power_off())
        self._standby_hold_until = _monotonic() + POWER_OFF_GRACE
        self._publish(TclTvState(power=PowerState.STANDBY, is_reachable=True))
        await self.async_request_refresh()

    async def async_set_setting(self, key: str, value: int | bool) -> None:
        """Write a verified profile setting and update the state optimistically."""
        await self._run(self.client.async_set_setting(key, value))
        self._optimistic_settings({key: value})
        await self.async_request_refresh()

    async def async_apply_settings(self, values: Mapping[str, int | bool]) -> None:
        """Write several verified settings in order, then refresh exactly once.

        Settings written before a failure stay applied (and are published); the error is
        re-raised after the single refresh.
        """
        applied: dict[str, int | bool] = {}
        try:
            for key, value in values.items():
                await self._run(self.client.async_set_setting(key, value))
                applied[key] = value
        finally:
            if applied:
                self._optimistic_settings(applied)
                await self.async_request_refresh()

    async def async_send_keyevent(self, keycode: int) -> None:
        """Send an arbitrary Android keycode, then refresh once."""
        await self._run(self.client.async_send_keyevent(keycode))
        await self.async_request_refresh()

    def _optimistic_settings(self, values: Mapping[str, int | bool]) -> None:
        if self.data is None:
            return
        changes: dict[str, Any] = {"settings": {**self.data.settings, **values}}
        if "backlight" in values:
            changes["backlight"] = int(values["backlight"])
        self._optimistic(**changes)

    async def async_set_backlight(self, level: int) -> None:
        """Set the backlight (0..100)."""
        await self.async_set_setting("backlight", level)

    async def async_select_input(self, input_id: str) -> None:
        """Switch to the given input ID."""
        await self._run(self.client.async_select_input(input_id))
        self._optimistic(active_input=input_id)
        await self.async_request_refresh()

    async def async_set_volume(self, level: int) -> None:
        """Set the volume (0..100)."""
        await self._run(self.client.async_set_volume(level))
        self._optimistic(volume=level)
        await self.async_request_refresh()

    async def async_set_mute(self, muted: bool) -> None:
        """Mute or unmute."""
        await self._run(self.client.async_set_mute(muted))
        self._optimistic(is_muted=muted)
        await self.async_request_refresh()

    async def async_volume_step(self, *, up: bool) -> None:
        """Press volume up/down like the remote control."""
        keycode = _KEYCODE_VOLUME_UP if up else _KEYCODE_VOLUME_DOWN
        await self._run(self.client.async_send_keyevent(keycode))
        await self.async_request_refresh()

    async def async_send_wol(self) -> None:
        """Send a Wake-on-LAN magic packet to the TV."""
        mac = self.client.mac
        if mac is None:
            raise HomeAssistantError(translation_domain=DOMAIN, translation_key="no_mac")
        broadcast = get_option(self.config_entry, CONF_BROADCAST_IP, None) or DEFAULT_BROADCAST_IP
        try:
            await async_send_wol(mac, broadcast)
        except (OSError, ValueError) as err:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="wol_failed",
                translation_placeholders={"error": str(err)},
            ) from err
        await self.async_request_refresh()

    # -------------------------------------------------------------------- inputs

    def input_label_map(self) -> dict[str, str]:
        """Return ``{input_id: label}`` using user aliases over the discovered names."""
        aliases = self.config_entry.options.get(CONF_INPUT_ALIASES) or {}
        sources = self.identity.inputs or self.client.profile.default_inputs
        labels: dict[str, str] = {}
        for source in sources:
            alias = str(aliases.get(source.input_id) or "").strip()
            labels[source.input_id] = alias or source.label
        return labels

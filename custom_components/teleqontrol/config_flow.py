"""Config flow, reconfigure flow and options flow for TeleQontrol."""

from __future__ import annotations

import ipaddress
import logging
from collections.abc import Mapping
from typing import Any

import voluptuous as vol
from homeassistant.config_entries import ConfigEntry, ConfigFlow, ConfigFlowResult, OptionsFlow
from homeassistant.const import CONF_HOST, CONF_NAME, CONF_PORT
from homeassistant.core import callback

from .adb_keys import async_ensure_adb_key
from .api import (
    DeviceIdentity,
    InputSource,
    TclTvClient,
    TeleQontrolError,
    TvAuthError,
    TvUnreachableError,
    normalize_mac,
)
from .const import (
    CONF_BROADCAST_IP,
    CONF_INPUT_ALIASES,
    CONF_MAC,
    CONF_SCAN_INTERVAL,
    CONF_SERIAL,
    CONF_STANDBY_SCAN_INTERVAL,
    DEFAULT_BROADCAST_IP,
    DEFAULT_PORT,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
    MAX_SCAN_INTERVAL,
    MIN_SCAN_INTERVAL,
    STANDBY_SCAN_INTERVAL,
)
from .coordinator import get_option
from .identity import derive_unique_id, identity_from_data, identity_to_data, profile_from_data

_LOGGER = logging.getLogger(__name__)

_PORT = vol.All(vol.Coerce(int), vol.Range(min=1, max=65535))
_INTERVAL_VALIDATOR = vol.All(
    vol.Coerce(int), vol.Range(min=MIN_SCAN_INTERVAL, max=MAX_SCAN_INTERVAL)
)


def _suggested(value: Any) -> dict[str, Any]:
    return {"suggested_value": value}


def _retry_error(error: str | None) -> str:
    """Error key for a failed retry (the TV still has to confirm the ADB key)."""
    if error == "auth_required":
        return "auth_failed"
    return error or "unknown"


def _current(entry: ConfigEntry[Any], form: Mapping[str, Any], key: str, fallback: Any) -> Any:
    """Form value, else the stored option/data value, else ``fallback``."""
    return form.get(key) or get_option(entry, key, None) or fallback


def _user_schema(defaults: Mapping[str, Any]) -> vol.Schema:
    return vol.Schema(
        {
            vol.Required(CONF_HOST, default=defaults.get(CONF_HOST, vol.UNDEFINED)): str,
            vol.Required(CONF_PORT, default=defaults.get(CONF_PORT, DEFAULT_PORT)): _PORT,
            vol.Optional(CONF_NAME, description=_suggested(defaults.get(CONF_NAME))): str,
            vol.Optional(CONF_MAC, description=_suggested(defaults.get(CONF_MAC))): str,
            vol.Optional(
                CONF_BROADCAST_IP,
                default=defaults.get(CONF_BROADCAST_IP) or DEFAULT_BROADCAST_IP,
            ): str,
        }
    )


def _reconfigure_schema(defaults: Mapping[str, Any]) -> vol.Schema:
    return vol.Schema(
        {
            vol.Required(CONF_HOST, default=defaults.get(CONF_HOST, vol.UNDEFINED)): str,
            vol.Required(CONF_PORT, default=defaults.get(CONF_PORT, DEFAULT_PORT)): _PORT,
            vol.Optional(CONF_MAC, description=_suggested(defaults.get(CONF_MAC))): str,
            vol.Required(
                CONF_BROADCAST_IP,
                default=defaults.get(CONF_BROADCAST_IP) or DEFAULT_BROADCAST_IP,
            ): str,
        }
    )


def _clean_input(user_input: Mapping[str, Any]) -> tuple[dict[str, Any], dict[str, str]]:
    """Validate and normalize the connection form; returns ``(data, errors)``."""
    errors: dict[str, str] = {}
    host = str(user_input.get(CONF_HOST) or "").strip()
    if not host:
        errors[CONF_HOST] = "invalid_host"
    mac: str | None = None
    mac_raw = str(user_input.get(CONF_MAC) or "").strip()
    if mac_raw:
        try:
            mac = normalize_mac(mac_raw)
        except ValueError:
            errors[CONF_MAC] = "invalid_mac"
    broadcast = _valid_broadcast(user_input.get(CONF_BROADCAST_IP))
    if broadcast is None:
        errors[CONF_BROADCAST_IP] = "invalid_broadcast_ip"
    data: dict[str, Any] = {
        CONF_HOST: host,
        CONF_PORT: int(user_input.get(CONF_PORT, DEFAULT_PORT)),
        CONF_MAC: mac,
        CONF_BROADCAST_IP: broadcast or DEFAULT_BROADCAST_IP,
    }
    name = str(user_input.get(CONF_NAME) or "").strip()
    if name:
        data[CONF_NAME] = name
    return data, errors


def _valid_broadcast(value: Any) -> str | None:
    """Return the stripped IPv4 broadcast address, the default if empty, None if invalid."""
    candidate = str(value or "").strip() or DEFAULT_BROADCAST_IP
    try:
        ipaddress.IPv4Address(candidate)
    except ValueError:
        return None
    return candidate


def _is_same_device(stored: Mapping[str, Any], identity: DeviceIdentity) -> bool:
    """False only if serial or MAC are known on both sides and differ."""
    old_serial, new_serial = stored.get(CONF_SERIAL), identity.serial
    if old_serial and new_serial and old_serial != new_serial:
        return False
    old_mac, new_mac = stored.get(CONF_MAC), identity.mac
    return not (old_mac and new_mac and normalize_mac(old_mac) != normalize_mac(new_mac))


def _inputs_for(entry: ConfigEntry[Any]) -> tuple[InputSource, ...]:
    """Inputs of a TV: live identity if loaded, else the data stored in the entry."""
    runtime = getattr(entry, "runtime_data", None)
    if runtime is not None:
        return tuple(runtime.identity.inputs or runtime.client.profile.default_inputs)
    stored = identity_from_data(entry.data).inputs
    if stored:
        return stored
    profile = profile_from_data(entry.data)
    return profile.default_inputs if profile is not None else ()


class TeleQontrolConfigFlow(ConfigFlow, domain=DOMAIN):  # type: ignore[call-arg]
    """Add a TV (one config entry per TV) and reconfigure it later."""

    VERSION = 1

    def __init__(self) -> None:
        """Initialize the flow."""
        self._pending: dict[str, Any] = {}

    @staticmethod
    @callback  # type: ignore[untyped-decorator]
    def async_get_options_flow(config_entry: ConfigEntry[Any]) -> TeleQontrolOptionsFlow:
        """Return the options flow handler."""
        return TeleQontrolOptionsFlow()

    async def _async_identify(self, data: Mapping[str, Any]) -> DeviceIdentity:
        key_path = await async_ensure_adb_key(self.hass)
        client = TclTvClient(
            data[CONF_HOST],
            data[CONF_PORT],
            mac=data.get(CONF_MAC),
            broadcast_ip=data[CONF_BROADCAST_IP],
            adb_key_path=key_path,
        )
        try:
            return await client.async_identify()
        finally:
            await client.async_close()

    async def _async_try_identify(
        self, data: Mapping[str, Any]
    ) -> tuple[DeviceIdentity | None, str | None]:
        """Connect to the TV; returns ``(identity, None)`` or ``(None, error key)``."""
        try:
            return await self._async_identify(data), None
        except TvAuthError:
            return None, "auth_required"
        except TvUnreachableError:
            return None, "cannot_connect"
        except TeleQontrolError:
            _LOGGER.exception("Unexpected error while connecting to the TV")
            return None, "unknown"

    # ----------------------------------------------------------------- user step

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Ask for the connection data and identify the TV."""
        errors: dict[str, str] = {}
        if user_input is not None:
            data, errors = _clean_input(user_input)
            if not errors:
                self._pending = data
                identity, error = await self._async_try_identify(data)
                if error == "auth_required":
                    return await self.async_step_authorize()
                if error is not None or identity is None:
                    errors["base"] = error or "unknown"
                else:
                    return await self._async_create_entry(data, identity)
        return self.async_show_form(
            step_id="user", data_schema=_user_schema(user_input or {}), errors=errors
        )

    async def async_step_authorize(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Wait until the USB-debugging dialog on the TV was confirmed, then retry."""
        errors: dict[str, str] = {}
        if user_input is not None:
            identity, error = await self._async_try_identify(self._pending)
            if error is None and identity is not None:
                return await self._async_create_entry(self._pending, identity)
            errors["base"] = _retry_error(error)
        return self.async_show_form(
            step_id="authorize",
            data_schema=vol.Schema({}),
            errors=errors,
            description_placeholders={"host": self._pending[CONF_HOST]},
        )

    async def _async_create_entry(
        self, data: Mapping[str, Any], identity: DeviceIdentity
    ) -> ConfigFlowResult:
        unique_id = derive_unique_id(identity, data.get(CONF_MAC), data[CONF_HOST], data[CONF_PORT])
        await self.async_set_unique_id(unique_id)
        # A known TV that got a new IP address keeps its entry; only host/port are updated.
        self._abort_if_unique_id_configured(
            updates={CONF_HOST: data[CONF_HOST], CONF_PORT: data[CONF_PORT]}
        )
        entry_data: dict[str, Any] = {
            CONF_HOST: data[CONF_HOST],
            CONF_PORT: data[CONF_PORT],
            CONF_MAC: data.get(CONF_MAC) or identity.mac,
            CONF_BROADCAST_IP: data[CONF_BROADCAST_IP],
            **identity_to_data(identity),
        }
        name = data.get(CONF_NAME)
        if name:
            entry_data[CONF_NAME] = name
        title = name or identity.model or data[CONF_HOST]
        return self.async_create_entry(title=title, data=entry_data)

    # ----------------------------------------------------------- reconfigure step

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Change host, port, MAC or broadcast address without losing the entities."""
        entry = self._get_reconfigure_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            data, errors = _clean_input(user_input)
            identity: DeviceIdentity | None = None
            old_connection = (entry.data.get(CONF_HOST), entry.data.get(CONF_PORT))
            connection_changed = (data[CONF_HOST], data[CONF_PORT]) != old_connection
            if not errors and connection_changed:
                identity, error = await self._async_try_identify(data)
                if error is not None:
                    errors["base"] = _retry_error(error)
                elif identity is not None and not _is_same_device(entry.data, identity):
                    return self.async_abort(reason="wrong_device")
            if not errors:
                mac = data.get(CONF_MAC) or (identity.mac if identity else None)
                updates = {
                    CONF_HOST: data[CONF_HOST],
                    CONF_PORT: data[CONF_PORT],
                    CONF_MAC: mac or entry.data.get(CONF_MAC),
                    CONF_BROADCAST_IP: data[CONF_BROADCAST_IP],
                }
                if CONF_BROADCAST_IP in entry.options:
                    # An options override would shadow the new value, so keep it in sync.
                    options = {**entry.options, CONF_BROADCAST_IP: data[CONF_BROADCAST_IP]}
                    return self.async_update_reload_and_abort(
                        entry, data_updates=updates, options=options
                    )
                return self.async_update_reload_and_abort(entry, data_updates=updates)
        defaults = user_input if user_input is not None else entry.data
        return self.async_show_form(
            step_id="reconfigure", data_schema=_reconfigure_schema(defaults), errors=errors
        )


class TeleQontrolOptionsFlow(OptionsFlow):
    """Polling intervals, broadcast address and custom input names."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Show and store the options."""
        entry = self.config_entry
        sources = _inputs_for(entry)
        errors: dict[str, str] = {}
        if user_input is not None:
            broadcast = _valid_broadcast(user_input.get(CONF_BROADCAST_IP))
            if broadcast is None:
                errors[CONF_BROADCAST_IP] = "invalid_broadcast_ip"
            else:
                aliases = {
                    source.input_id: alias
                    for source in sources
                    if (alias := str(user_input.get(source.label) or "").strip())
                }
                return self.async_create_entry(
                    data={
                        **entry.options,
                        CONF_SCAN_INTERVAL: user_input[CONF_SCAN_INTERVAL],
                        CONF_STANDBY_SCAN_INTERVAL: user_input[CONF_STANDBY_SCAN_INTERVAL],
                        CONF_BROADCAST_IP: broadcast,
                        CONF_INPUT_ALIASES: aliases,
                    }
                )
        current = user_input if user_input is not None else {}
        aliases_now: Mapping[str, str] = entry.options.get(CONF_INPUT_ALIASES) or {}
        fields: dict[Any, Any] = {
            vol.Required(
                CONF_SCAN_INTERVAL,
                default=_current(entry, current, CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL),
            ): _INTERVAL_VALIDATOR,
            vol.Required(
                CONF_STANDBY_SCAN_INTERVAL,
                default=_current(entry, current, CONF_STANDBY_SCAN_INTERVAL, STANDBY_SCAN_INTERVAL),
            ): _INTERVAL_VALIDATOR,
            vol.Required(
                CONF_BROADCAST_IP,
                default=_current(entry, current, CONF_BROADCAST_IP, DEFAULT_BROADCAST_IP),
            ): str,
        }
        for source in sources:
            suggested = current.get(source.label, aliases_now.get(source.input_id))
            fields[vol.Optional(source.label, description=_suggested(suggested))] = str
        return self.async_show_form(step_id="init", data_schema=vol.Schema(fields), errors=errors)

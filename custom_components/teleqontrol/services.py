"""Domain actions (services) that address one or several TeleQontrol TVs.

The actions belong to the integration, not to a single config entry, so they are
registered once when the first TV is set up and removed when the last loaded TV is
unloaded (see :func:`async_register_services` / :func:`async_unregister_services`).

Targets: ``device_id`` (Home Assistant target selector, 1..N TVs) and/or ``entry_id``.
Without any target, every loaded TeleQontrol TV is addressed.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import voluptuous as vol
from homeassistant.config_entries import ConfigEntryState
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import device_registry as dr

from .api import SettingKind, SettingSpec
from .api.profiles.mt9653_a14 import (
    COLOR_TEMPERATURES,
    MOTION_CLARITY_MODES,
    PICTURE_MODES,
)
from .const import DOMAIN

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant, ServiceCall

    from . import TeleQontrolConfigEntry

SERVICE_SEND_KEYEVENT = "send_keyevent"
SERVICE_APPLY_PICTURE_PRESET = "apply_picture_preset"
SERVICES = (SERVICE_SEND_KEYEVENT, SERVICE_APPLY_PICTURE_PRESET)

ATTR_DEVICE_ID = "device_id"
ATTR_ENTRY_ID = "entry_id"
ATTR_KEYCODE = "keycode"

MIN_KEYCODE = 1
"""Keycode 0 is ``KEYCODE_UNKNOWN``; the client rejects it as well."""
MAX_KEYCODE = 0xFFFF

NUMBER_PRESET_FIELDS = ("backlight", "brightness", "contrast", "sharpness")
ENUM_PRESET_FIELDS: dict[str, dict[int, str]] = {
    "picture_mode": PICTURE_MODES,
    "color_temperature": COLOR_TEMPERATURES,
    "motion_clarity": MOTION_CLARITY_MODES,
}
# The picture mode goes first: switching it loads that mode's stored picture values, which
# would overwrite any number written before it.
PRESET_FIELDS = (
    "picture_mode",
    *NUMBER_PRESET_FIELDS,
    *(field for field in ENUM_PRESET_FIELDS if field != "picture_mode"),
)


def _ids(value: Any) -> list[str]:
    """Accept a single string or a list of strings."""
    if isinstance(value, str):
        return [value]
    if isinstance(value, list) and all(isinstance(item, str) for item in value):
        return list(value)
    raise vol.Invalid("expected a string or a list of strings")


_TARGET_SCHEMA: dict[Any, Any] = {
    vol.Optional(ATTR_DEVICE_ID): _ids,
    vol.Optional(ATTR_ENTRY_ID): _ids,
}

SEND_KEYEVENT_SCHEMA = vol.Schema({**_TARGET_SCHEMA, vol.Required(ATTR_KEYCODE): vol.Coerce(int)})

APPLY_PICTURE_PRESET_SCHEMA = vol.Schema(
    {
        **_TARGET_SCHEMA,
        **{
            vol.Optional(field): vol.All(vol.Coerce(int), vol.Range(min=0, max=100))
            for field in NUMBER_PRESET_FIELDS
        },
        **{
            vol.Optional(field): vol.In(list(modes.values()))
            for field, modes in ENUM_PRESET_FIELDS.items()
        },
    }
)


# ---------------------------------------------------------------- registration


def async_register_services(hass: HomeAssistant) -> None:
    """Register the domain actions; already registered actions are left alone."""
    if not hass.services.has_service(DOMAIN, SERVICE_SEND_KEYEVENT):
        hass.services.async_register(
            DOMAIN, SERVICE_SEND_KEYEVENT, _async_send_keyevent, schema=SEND_KEYEVENT_SCHEMA
        )
    if not hass.services.has_service(DOMAIN, SERVICE_APPLY_PICTURE_PRESET):
        hass.services.async_register(
            DOMAIN,
            SERVICE_APPLY_PICTURE_PRESET,
            _async_apply_picture_preset,
            schema=APPLY_PICTURE_PRESET_SCHEMA,
        )


def async_unregister_services(hass: HomeAssistant) -> None:
    """Remove the domain actions."""
    for service in SERVICES:
        if hass.services.has_service(DOMAIN, service):
            hass.services.async_remove(DOMAIN, service)


# --------------------------------------------------------------------- targets


def _resolve_targets(hass: HomeAssistant, call: ServiceCall) -> list[TeleQontrolConfigEntry]:
    """Return the loaded config entries addressed by ``call`` (without duplicates)."""
    loaded: dict[str, TeleQontrolConfigEntry] = {
        entry.entry_id: entry
        for entry in hass.config_entries.async_entries(DOMAIN)
        if entry.state is ConfigEntryState.LOADED
    }
    entry_ids: list[str] = call.data.get(ATTR_ENTRY_ID, [])
    device_ids: list[str] = call.data.get(ATTR_DEVICE_ID, [])

    if not entry_ids and not device_ids:
        if not loaded:
            raise ServiceValidationError(translation_domain=DOMAIN, translation_key="no_loaded_tv")
        return list(loaded.values())

    targets: dict[str, TeleQontrolConfigEntry] = {}
    for entry_id in entry_ids:
        entry = loaded.get(entry_id)
        if entry is None:
            raise _unknown_target(entry_id)
        targets[entry.entry_id] = entry

    registry = dr.async_get(hass)
    for device_id in device_ids:
        device = registry.async_get(device_id)
        config_entry_ids = () if device is None else device.config_entries
        matches = [loaded[i] for i in config_entry_ids if i in loaded]
        if not matches:
            raise _unknown_target(device_id)
        for entry in matches:
            targets[entry.entry_id] = entry
    return list(targets.values())


def _unknown_target(target: str) -> ServiceValidationError:
    return ServiceValidationError(
        translation_domain=DOMAIN,
        translation_key="unknown_target",
        translation_placeholders={"target": target},
    )


# --------------------------------------------------------------------- actions


async def _async_send_keyevent(call: ServiceCall) -> None:
    """Send one Android keycode to every addressed TV."""
    keycode: int = call.data[ATTR_KEYCODE]
    if not MIN_KEYCODE <= keycode <= MAX_KEYCODE:
        raise ServiceValidationError(
            translation_domain=DOMAIN,
            translation_key="invalid_keycode",
            translation_placeholders={"keycode": str(keycode)},
        )
    for entry in _resolve_targets(call.hass, call):
        await entry.runtime_data.coordinator.async_send_keyevent(keycode)


def _plan_preset(entry: TeleQontrolConfigEntry, requested: dict[str, Any]) -> dict[str, int]:
    """Translate ``requested`` into raw writes, validated against the TV's profile."""
    profile = entry.runtime_data.client.profile
    plan: dict[str, int] = {}
    for key, value in requested.items():
        spec: SettingSpec | None = profile.settings.get(key)
        if spec is None or not spec.verified or spec.setter_tx is None:
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="unsupported_setting",
                translation_placeholders={
                    "setting": key,
                    "tv": entry.title,
                    "profile": profile.name,
                },
            )
        plan[key] = _raw_value(entry, spec, value)
    return plan


def _raw_value(entry: TeleQontrolConfigEntry, spec: SettingSpec, value: Any) -> int:
    if spec.kind is SettingKind.ENUM:
        for raw, name in spec.enum_map.items():
            if name == value:
                return raw
    elif (
        spec.kind is SettingKind.NUMBER
        and (spec.min_value is None or value >= spec.min_value)
        and (spec.max_value is None or value <= spec.max_value)
    ):
        return int(value)
    raise ServiceValidationError(
        translation_domain=DOMAIN,
        translation_key="invalid_setting_value",
        translation_placeholders={"setting": spec.key, "value": str(value), "tv": entry.title},
    )


async def _async_apply_picture_preset(call: ServiceCall) -> None:
    """Apply the given picture values to every addressed TV (one refresh per TV)."""
    requested = {field: call.data[field] for field in PRESET_FIELDS if field in call.data}
    if not requested:
        raise ServiceValidationError(translation_domain=DOMAIN, translation_key="empty_preset")
    targets = _resolve_targets(call.hass, call)
    # Validate every TV before writing anything, so a bad TV cannot leave a half-applied group.
    plans = [(entry, _plan_preset(entry, requested)) for entry in targets]
    for entry, plan in plans:
        await entry.runtime_data.coordinator.async_apply_settings(plan)

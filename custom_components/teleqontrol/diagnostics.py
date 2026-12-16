"""Diagnostics for TeleQontrol config entries (PII is redacted)."""

from __future__ import annotations

import dataclasses
from typing import TYPE_CHECKING, Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.const import CONF_HOST

from .const import CONF_ADB_KEY_PATH, CONF_MAC, CONF_SERIAL

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant

    from . import TeleQontrolConfigEntry

TO_REDACT: set[str] = {CONF_HOST, CONF_MAC, CONF_SERIAL, CONF_ADB_KEY_PATH, "unique_id"}
"""Keys whose values never leave the installation (matched at any nesting depth)."""


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: TeleQontrolConfigEntry
) -> dict[str, Any]:
    """Return the redacted diagnostics of one TV."""
    runtime = entry.runtime_data
    profile = runtime.client.profile
    coordinator = runtime.coordinator
    state = coordinator.data
    labels = coordinator.input_label_map()
    sources = runtime.identity.inputs or profile.default_inputs

    diagnostics: dict[str, Any] = {
        "entry": {
            "title": entry.title,
            "unique_id": entry.unique_id,
            "data": dict(entry.data),
            "options": dict(entry.options),
        },
        "profile": {
            "profile_id": profile.profile_id,
            "name": profile.name,
            "verified_settings": sorted(
                spec.key for spec in profile.settings.values() if spec.verified
            ),
            "unverified_settings": sorted(
                spec.key for spec in profile.settings.values() if not spec.verified
            ),
        },
        "state": None
        if state is None
        else {**dataclasses.asdict(state), "power": str(state.power.value)},
        "inputs": [
            {
                "input_id": source.input_id,
                "label": labels.get(source.input_id, source.label),
                "is_tuner": source.is_tuner,
            }
            for source in sources
        ],
    }
    redacted: dict[str, Any] = async_redact_data(diagnostics, TO_REDACT)
    return redacted

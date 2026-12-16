"""Helpers to persist and restore a TV's identity in config entry data.

Pure Python (no Home Assistant imports): the identity detected by the config flow is
stored in ``entry.data`` so the integration can set up and keep its device/entities
even when the TV is in deep standby while Home Assistant starts.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from .api import DeviceIdentity, DeviceProfile, InputSource, normalize_mac, resolve_profile
from .const import (
    CONF_ANDROID_VERSION,
    CONF_CLIENT_TYPE,
    CONF_HARDWARE,
    CONF_INPUTS,
    CONF_MAC,
    CONF_MODEL,
    CONF_SERIAL,
)

_BOGUS_SERIALS = frozenset({"unknown", "0", "none", "null"})


def identity_to_data(identity: DeviceIdentity) -> dict[str, Any]:
    """Serialize the identity (without MAC) into JSON-compatible config entry data."""
    return {
        CONF_SERIAL: identity.serial,
        CONF_MODEL: identity.model,
        CONF_CLIENT_TYPE: identity.client_type,
        CONF_HARDWARE: identity.hardware,
        CONF_ANDROID_VERSION: identity.android_version,
        CONF_INPUTS: [
            {"input_id": src.input_id, "label": src.label, "is_tuner": src.is_tuner}
            for src in identity.inputs
        ],
    }


def identity_from_data(data: Mapping[str, Any]) -> DeviceIdentity:
    """Rebuild a :class:`DeviceIdentity` from config entry data."""
    inputs = tuple(
        InputSource(
            input_id=str(item["input_id"]),
            label=str(item.get("label") or item["input_id"]),
            is_tuner=bool(item.get("is_tuner", False)),
        )
        for item in data.get(CONF_INPUTS) or ()
        if isinstance(item, Mapping) and item.get("input_id")
    )
    return DeviceIdentity(
        serial=data.get(CONF_SERIAL),
        model=data.get(CONF_MODEL),
        client_type=data.get(CONF_CLIENT_TYPE),
        hardware=data.get(CONF_HARDWARE),
        android_version=data.get(CONF_ANDROID_VERSION),
        mac=data.get(CONF_MAC),
        inputs=inputs,
    )


def profile_from_data(data: Mapping[str, Any]) -> DeviceProfile | None:
    """Return the profile matching the stored identity, or None if nothing is stored."""
    client_type = data.get(CONF_CLIENT_TYPE)
    hardware = data.get(CONF_HARDWARE)
    if not client_type and not hardware:
        return None
    return resolve_profile(client_type, hardware, data.get(CONF_ANDROID_VERSION))


def derive_unique_id(identity: DeviceIdentity, mac: str | None, host: str, port: int) -> str:
    """Return a stable unique ID: serial, else normalized MAC, else ``host:port``."""
    serial = (identity.serial or "").strip()
    if serial and serial.lower() not in _BOGUS_SERIALS:
        return serial
    candidate = mac or identity.mac
    if candidate:
        return normalize_mac(candidate).replace(":", "").lower()
    return f"{host}:{port}"

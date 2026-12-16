"""Shared helpers for the Home Assistant level tests."""

from __future__ import annotations

from typing import Any

from custom_components.teleqontrol.const import (
    CONF_ANDROID_VERSION,
    CONF_BROADCAST_IP,
    CONF_CLIENT_TYPE,
    CONF_HARDWARE,
    CONF_INPUTS,
    CONF_MAC,
    CONF_MODEL,
    CONF_SERIAL,
    DEFAULT_BROADCAST_IP,
    DOMAIN,
)
from tests.ha import ha_stub
from tests.ha.fake_tv import PASSTHROUGH, TUNER, make_mac

HOST_1 = "192.0.2.10"
HOST_2 = "192.0.2.11"
MAC_1 = make_mac(1)
MAC_2 = make_mac(2)
HDMI_2_ID = f"{PASSTHROUGH}/HW16"
HDMI_1_ID = f"{PASSTHROUGH}/HW15"

STORED_INPUTS = [
    {"input_id": f"{PASSTHROUGH}/HW15", "label": "HDMI 1", "is_tuner": False},
    {"input_id": f"{PASSTHROUGH}/HW16", "label": "HDMI 2", "is_tuner": False},
    {"input_id": f"{PASSTHROUGH}/HW17", "label": "HDMI 3", "is_tuner": False},
    {"input_id": f"{PASSTHROUGH}/HW18", "label": "HDMI 4", "is_tuner": False},
    {"input_id": f"{TUNER}/HW2", "label": "Live TV", "is_tuner": True},
]


def make_entry(
    host: str = HOST_1,
    *,
    unique_id: str | None = "SN-TEST-0001",
    mac: str | None = MAC_1,
    title: str = "Living Room",
    options: dict[str, Any] | None = None,
    stored_identity: bool = True,
    **extra: Any,
) -> Any:
    """Build a config entry like the config flow would store it (not yet added)."""
    data: dict[str, Any] = {
        "host": host,
        "port": 5555,
        CONF_MAC: mac,
        CONF_BROADCAST_IP: DEFAULT_BROADCAST_IP,
    }
    if stored_identity:
        data |= {
            CONF_SERIAL: unique_id,
            CONF_MODEL: "C7K",
            CONF_CLIENT_TYPE: "TCL-EU-MT9653-S1",
            CONF_HARDWARE: "mt5896",
            CONF_ANDROID_VERSION: "14",
            CONF_INPUTS: STORED_INPUTS,
        }
    data |= extra
    return ha_stub.ConfigEntry(
        domain=DOMAIN, title=title, data=data, options=options, unique_id=unique_id
    )


async def setup_entry(hass: Any, entry: Any) -> bool:
    """Add ``entry`` to ``hass`` and run the integration setup."""
    hass.config_entries.async_add(entry)
    ok = await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return ok

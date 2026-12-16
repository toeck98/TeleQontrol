"""Constants for the TeleQontrol integration."""

from __future__ import annotations

from typing import Final

DOMAIN: Final = "teleqontrol"

DEFAULT_PORT: Final = 5555
"""Static ADB-over-TCP port of the TCL TV."""

DEFAULT_SCAN_INTERVAL: Final = 30
"""Polling interval in seconds while the TV is awake."""

STANDBY_SCAN_INTERVAL: Final = 120
"""Polling interval in seconds while the TV is in standby."""

DEFAULT_BROADCAST_IP: Final = "255.255.255.255"
"""Default broadcast address for the Wake-on-LAN magic packet."""

MIN_SCAN_INTERVAL: Final = 5
"""Lowest configurable polling interval in seconds."""

MAX_SCAN_INTERVAL: Final = 300
"""Highest configurable polling interval in seconds."""

# Config entry data / options keys. ``host``, ``port`` and ``name`` use the standard
# Home Assistant keys (``CONF_HOST`` / ``CONF_PORT`` / ``CONF_NAME``).
CONF_MAC: Final = "mac"
CONF_BROADCAST_IP: Final = "broadcast_ip"
CONF_SCAN_INTERVAL: Final = "scan_interval"
CONF_STANDBY_SCAN_INTERVAL: Final = "standby_scan_interval"
CONF_INPUT_ALIASES: Final = "input_aliases"
CONF_ADB_KEY_PATH: Final = "adb_key_path"
CONF_SERIAL: Final = "serial"
CONF_MODEL: Final = "model"
CONF_CLIENT_TYPE: Final = "client_type"
CONF_HARDWARE: Final = "hardware"
CONF_ANDROID_VERSION: Final = "android_version"
CONF_INPUTS: Final = "inputs"

PLATFORMS: Final[tuple[str, ...]] = (
    "media_player",
    "number",
    "select",
    "sensor",
    "binary_sensor",
    "switch",
    "button",
)
"""Entity platforms set up for every config entry (one entry = one TV)."""

BINARY_SENSOR_TRANSLATION_KEYS: Final[dict[str, str]] = {
    "earc_status": "earc",
}
"""Read-only boolean profile settings exposed as diagnostic binary sensors, mapped to
the translation key of their entity."""

SWITCH_TRANSLATION_KEYS: Final[dict[str, str]] = {
    "vrr_mode": "vrr",
    "allm_mode": "allm",
}
"""Writable boolean profile settings exposed as switches, mapped to the translation key
of their entity."""

WOL_PORT: Final = 9
"""UDP port used for the Wake-on-LAN magic packet."""

WAKE_TIMEOUT_SECONDS: Final = 60
"""Maximum time to wait for the ADB port to answer after a Wake-on-LAN packet."""

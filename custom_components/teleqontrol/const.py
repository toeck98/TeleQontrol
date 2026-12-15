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

WOL_PORT: Final = 9
"""UDP port used for the Wake-on-LAN magic packet."""

WAKE_TIMEOUT_SECONDS: Final = 60
"""Maximum time to wait for the ADB port to answer after a Wake-on-LAN packet."""

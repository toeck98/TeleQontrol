"""Management of the shared ADB RSA key pair of the Home Assistant instance.

All TV config entries authenticate with the *same* key pair, so a TV only has to be
authorized once per Home Assistant installation (the USB-debugging dialog on the TV
remembers the key). The private key never leaves ``<ha_config>/.storage``.
"""

from __future__ import annotations

import os
import threading
from pathlib import Path
from typing import TYPE_CHECKING, Any

from .const import CONF_ADB_KEY_PATH

if TYPE_CHECKING:
    from collections.abc import Mapping

    from homeassistant.core import HomeAssistant

KEY_DIRECTORY = "teleqontrol"
KEY_FILENAME = "adbkey"
_PRIVATE_KEY_MODE = 0o600

# Serialises key generation when several entries start up at the same time. This is a
# plain mutual-exclusion primitive for the executor threads, not shared TV state.
_KEYGEN_LOCK = threading.Lock()


def default_key_path(hass: HomeAssistant) -> Path:
    """Return the default private key path ``<ha_config>/.storage/teleqontrol/adbkey``."""
    return Path(hass.config.path(".storage", KEY_DIRECTORY, KEY_FILENAME))


def resolve_key_path(hass: HomeAssistant, data: Mapping[str, Any] | None = None) -> Path:
    """Return the key path: ``data[CONF_ADB_KEY_PATH]`` if set, else the shared default."""
    custom = data.get(CONF_ADB_KEY_PATH) if data else None
    if custom:
        return Path(str(custom)).expanduser()
    return default_key_path(hass)


def _public_key_path(private_path: Path) -> Path:
    return Path(f"{private_path}.pub")


def ensure_key_pair(private_path: Path) -> None:
    """Create the key pair if it does not exist yet (blocking, run in an executor)."""
    public_path = _public_key_path(private_path)
    with _KEYGEN_LOCK:
        if private_path.is_file() and public_path.is_file():
            return
        from adb_shell.auth.keygen import keygen

        private_path.parent.mkdir(parents=True, exist_ok=True)
        keygen(str(private_path))
        os.chmod(private_path, _PRIVATE_KEY_MODE)


async def async_ensure_adb_key(hass: HomeAssistant, data: Mapping[str, Any] | None = None) -> str:
    """Make sure the ADB key pair exists and return the private key path.

    Generation runs via ``hass.async_add_executor_job`` because it is CPU and
    disk-bound. An existing key pair is reused untouched.
    """
    private_path = resolve_key_path(hass, data)
    await hass.async_add_executor_job(ensure_key_pair, private_path)
    return str(private_path)

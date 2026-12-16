"""Fixtures for the Home Assistant level tests.

``ha_stub.install()`` runs at import time so that test modules can import the
integration (which imports ``homeassistant``) during collection. This conftest only
applies to ``tests/ha``; ``tests/api`` never needs Home Assistant.
"""

from __future__ import annotations

import sys
import types
from pathlib import Path
from typing import Any

import pytest

from tests.ha import ha_stub
from tests.ha.fake_tv import Fleet

ha_stub.install()


class KeygenRecorder:
    """Records calls of the fake ``adb_shell.auth.keygen.keygen``."""

    def __init__(self) -> None:
        self.paths: list[str] = []

    def __call__(self, filepath: str) -> None:
        self.paths.append(filepath)
        Path(filepath).write_text("stub-private-key", encoding="utf-8")
        Path(f"{filepath}.pub").write_text("stub-public-key", encoding="utf-8")


@pytest.fixture(autouse=True)
def keygen(monkeypatch: pytest.MonkeyPatch) -> KeygenRecorder:
    """Provide a fake ``adb_shell`` so no RSA key is generated and nothing is installed."""
    recorder = KeygenRecorder()
    package = types.ModuleType("adb_shell")
    package.__path__ = []  # type: ignore[attr-defined]
    auth = types.ModuleType("adb_shell.auth")
    auth.__path__ = []  # type: ignore[attr-defined]
    keygen_module = types.ModuleType("adb_shell.auth.keygen")
    keygen_module.keygen = recorder  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "adb_shell", package)
    monkeypatch.setitem(sys.modules, "adb_shell.auth", auth)
    monkeypatch.setitem(sys.modules, "adb_shell.auth.keygen", keygen_module)
    return recorder


@pytest.fixture
def hass(tmp_path: Path) -> Any:
    """A stub Home Assistant whose config directory is a temporary directory."""
    return ha_stub.HomeAssistant(str(tmp_path / "config"))


@pytest.fixture
def fleet(monkeypatch: pytest.MonkeyPatch) -> Fleet:
    """Simulated TVs; ADB transports and Wake-on-LAN are redirected to them."""
    import custom_components.teleqontrol.api.client as client_module
    import custom_components.teleqontrol.coordinator as coordinator_module

    tvs = Fleet()
    monkeypatch.setattr(client_module, "AdbTransport", tvs.transport_factory)
    monkeypatch.setattr(client_module, "async_send_wol", tvs.send_wol)
    monkeypatch.setattr(coordinator_module, "async_send_wol", tvs.send_wol)
    return tvs

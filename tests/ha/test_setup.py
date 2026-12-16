"""Integration setup/unload (``__init__``) and identity persistence helpers."""

from __future__ import annotations

import dataclasses
import json
import logging
import stat
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock

import pytest

import custom_components.teleqontrol as integration
from custom_components.teleqontrol.api import (
    DeviceIdentity,
    InputSource,
    TclTvClient,
    TeleQontrolError,
    TvAuthError,
)
from custom_components.teleqontrol.const import (
    CONF_ADB_KEY_PATH,
    CONF_ANDROID_VERSION,
    CONF_CLIENT_TYPE,
    CONF_HARDWARE,
    CONF_INPUTS,
    CONF_MAC,
    CONF_MODEL,
    CONF_SCAN_INTERVAL,
    CONF_SERIAL,
    DOMAIN,
    PLATFORMS,
)
from custom_components.teleqontrol.coordinator import TeleQontrolRuntimeData
from custom_components.teleqontrol.identity import (
    derive_unique_id,
    identity_from_data,
    identity_to_data,
    profile_from_data,
)
from tests.ha import ha_stub
from tests.ha.conftest import KeygenRecorder
from tests.ha.fake_tv import Fleet, make_mac
from tests.ha.helpers import HOST_1, HOST_2, MAC_1, make_entry, setup_entry

LOADED = ha_stub.ConfigEntryState.LOADED
RETRY = ha_stub.ConfigEntryState.SETUP_RETRY
NOT_LOADED = ha_stub.ConfigEntryState.NOT_LOADED
PLATFORM_COUNTS = {
    "media_player": 1,
    "number": 4,
    "select": 4,
    "sensor": 2,
    "binary_sensor": 1,
    "switch": 2,
    "button": 2,
}


# ----------------------------------------------------------------------- identity


def test_identity_roundtrip_is_json_serializable() -> None:
    identity = DeviceIdentity(
        serial="SN-1",
        model="C7K",
        client_type="TCL-EU-MT9653-S1",
        hardware="mt5896",
        android_version="14",
        mac=None,
        inputs=(InputSource("svc/HW1", "HDMI 1"), InputSource("tuner/HW2", "Live TV", True)),
    )
    data = identity_to_data(identity)
    assert json.loads(json.dumps(data)) == data
    assert data[CONF_INPUTS] == [
        {"input_id": "svc/HW1", "label": "HDMI 1", "is_tuner": False},
        {"input_id": "tuner/HW2", "label": "Live TV", "is_tuner": True},
    ]
    assert identity_from_data({**data, CONF_MAC: MAC_1}) == dataclasses.replace(identity, mac=MAC_1)


def test_identity_from_data_ignores_garbage() -> None:
    identity = identity_from_data({CONF_INPUTS: [{"input_id": "svc/HW1"}, {"label": "x"}, "junk"]})
    assert identity.inputs == (InputSource("svc/HW1", "svc/HW1"),)
    assert identity.serial is None
    assert identity_from_data({}).inputs == ()
    assert identity_from_data({CONF_INPUTS: None}).inputs == ()


def test_profile_from_data() -> None:
    assert profile_from_data({}) is None
    by_client_type = profile_from_data({CONF_CLIENT_TYPE: "TCL-EU-MT9653-S1"})
    assert by_client_type is not None
    assert by_client_type.profile_id == "tcl_mt9653_a14"
    by_hardware = profile_from_data({CONF_HARDWARE: "mt5896"})
    assert by_hardware is not None
    assert by_hardware.profile_id == "tcl_mt9653_a14"
    unknown = profile_from_data({CONF_CLIENT_TYPE: "SOMETHING-ELSE"})
    assert unknown is not None
    assert unknown.profile_id == "generic_android_tv"


def test_derive_unique_id_prefers_serial_then_mac_then_host() -> None:
    def identity(serial: str | None, mac: str | None = None) -> DeviceIdentity:
        return DeviceIdentity(serial, None, None, None, None, mac)

    assert derive_unique_id(identity("SN-1", MAC_1), MAC_1, HOST_1, 5555) == "SN-1"
    assert derive_unique_id(identity("  SN-1 "), None, HOST_1, 5555) == "SN-1"
    mac_id = MAC_1.replace(":", "").lower()
    assert derive_unique_id(identity(None, MAC_1), None, HOST_1, 5555) == mac_id
    assert derive_unique_id(identity("Unknown", MAC_1), None, HOST_1, 5555) == mac_id
    assert derive_unique_id(identity("0"), MAC_1.upper(), HOST_1, 5555) == mac_id
    assert derive_unique_id(identity(None), None, HOST_1, 5555) == f"{HOST_1}:5555"
    assert derive_unique_id(identity(""), None, HOST_2, 5556) == f"{HOST_2}:5556"


# ------------------------------------------------------------------------- setup


def test_package_exports() -> None:
    assert integration.DOMAIN == DOMAIN == "teleqontrol"
    assert set(integration.__all__) >= {"async_setup_entry", "async_unload_entry"}
    assert PLATFORMS == (
        "media_player",
        "number",
        "select",
        "sensor",
        "binary_sensor",
        "switch",
        "button",
    )


async def test_setup_builds_isolated_runtime_data(
    hass: Any, fleet: Fleet, tmp_path: Path, keygen: KeygenRecorder
) -> None:
    tv = fleet.add(HOST_1)
    entry = make_entry(HOST_1)
    assert await setup_entry(hass, entry)

    assert entry.state is LOADED
    runtime = entry.runtime_data
    assert isinstance(runtime, TeleQontrolRuntimeData)
    assert runtime.entry_unique_id == "SN-TEST-0001"
    assert runtime.coordinator.config_entry is entry
    assert runtime.coordinator.client is runtime.client
    assert runtime.identity.serial == "SN-TEST-0001"
    assert (runtime.client.host, runtime.client.port, runtime.client.mac) == (HOST_1, 5555, MAC_1)
    assert runtime.client.profile.profile_id == "tcl_mt9653_a14"
    assert runtime.client._broadcast_ip == "255.255.255.255"
    assert not hass.data
    assert len(entry.update_listeners) == 1
    assert tv.transport.connect_calls == 1, "identify and the first poll share one connection"
    for platform, count in PLATFORM_COUNTS.items():
        assert len(hass.entities(entry, platform)) == count, platform

    private_key = tmp_path / "config" / ".storage" / "teleqontrol" / "adbkey"
    assert keygen.paths == [str(private_key)]
    assert stat.S_IMODE(private_key.stat().st_mode) == 0o600


async def test_all_tvs_share_one_adb_key(hass: Any, fleet: Fleet, keygen: KeygenRecorder) -> None:
    fleet.add(HOST_1, serial="SN-A", mac=make_mac(1))
    fleet.add(HOST_2, serial="SN-B", mac=make_mac(2))
    assert await setup_entry(hass, make_entry(HOST_1, unique_id="SN-A", mac=make_mac(1)))
    assert await setup_entry(hass, make_entry(HOST_2, unique_id="SN-B", mac=make_mac(2)))
    assert len(keygen.paths) == 1


async def test_adb_key_path_can_be_overridden(
    hass: Any, fleet: Fleet, tmp_path: Path, keygen: KeygenRecorder
) -> None:
    fleet.add(HOST_1)
    custom = tmp_path / "my-keys" / "adbkey"
    assert await setup_entry(hass, make_entry(HOST_1, **{CONF_ADB_KEY_PATH: str(custom)}))
    assert keygen.paths == [str(custom)]
    assert not (tmp_path / "config" / ".storage").exists()


async def test_setup_survives_a_tv_in_deep_standby(
    hass: Any, fleet: Fleet, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    fleet.add(HOST_1, awake=False, reachable=False)
    entry = make_entry(HOST_1)
    assert await setup_entry(hass, entry)

    assert entry.state is LOADED
    runtime = entry.runtime_data
    # Identity and profile come from the data stored by the config flow.
    assert runtime.identity.model == "C7K"
    assert runtime.identity.serial == "SN-TEST-0001"
    assert [src.label for src in runtime.identity.inputs][:2] == ["HDMI 1", "HDMI 2"]
    assert runtime.client.profile.profile_id == "tcl_mt9653_a14"
    assert runtime.coordinator.data.power.value == "off"
    assert runtime.coordinator.data.is_reachable is False
    for platform, count in PLATFORM_COUNTS.items():
        assert len(hass.entities(entry, platform)) == count, platform
    assert hass.entities(entry, "media_player")[0].state == "off"
    assert not [r for r in caplog.records if r.levelno >= logging.WARNING]


async def test_setup_learns_missing_identity_without_overriding_user_data(
    hass: Any, fleet: Fleet
) -> None:
    tv = fleet.add(HOST_1, serial="SN-X")
    entry = make_entry(HOST_1, unique_id="SN-X", mac=make_mac(5), stored_identity=False)
    assert await setup_entry(hass, entry)

    assert entry.data[CONF_SERIAL] == "SN-X"
    assert entry.data[CONF_MODEL] == "C7K"
    assert entry.data[CONF_CLIENT_TYPE] == "TCL-EU-MT9653-S1"
    assert entry.data[CONF_HARDWARE] == "mt5896"
    assert entry.data[CONF_ANDROID_VERSION] == "14"
    assert len(entry.data[CONF_INPUTS]) == 5
    assert entry.data[CONF_MAC] == make_mac(5), "a MAC entered by the user is never replaced"
    assert entry.runtime_data.client.profile.profile_id == "tcl_mt9653_a14"
    # Updating the data during setup must not trigger a reload through the listener.
    assert tv.transport.connect_calls == 1


async def test_setup_learns_the_mac_if_none_is_configured(hass: Any, fleet: Fleet) -> None:
    fleet.add(HOST_1)
    entry = make_entry(HOST_1, mac=None, stored_identity=False)
    assert await setup_entry(hass, entry)
    assert entry.data[CONF_MAC] == MAC_1
    assert entry.runtime_data.client.mac == MAC_1


async def test_setup_is_retried_while_the_adb_key_is_not_authorized(
    hass: Any, fleet: Fleet
) -> None:
    tv = fleet.add(HOST_1)
    tv.transport.auth_required = True
    entry = make_entry(HOST_1)
    assert await setup_entry(hass, entry) is False
    assert entry.state is RETRY
    assert tv.transport.close_calls >= 1
    assert hass.entities(entry, "media_player") == []


async def test_setup_is_retried_on_unexpected_identify_errors(
    hass: Any, fleet: Fleet, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        TclTvClient, "async_identify", AsyncMock(side_effect=TeleQontrolError("boom"))
    )
    fleet.add(HOST_1)
    entry = make_entry(HOST_1)
    assert await setup_entry(hass, entry) is False
    assert entry.state is RETRY


async def test_setup_is_retried_if_the_first_refresh_fails(
    hass: Any, fleet: Fleet, monkeypatch: pytest.MonkeyPatch
) -> None:
    tv = fleet.add(HOST_1)
    monkeypatch.setattr(
        TclTvClient, "async_poll_state", AsyncMock(side_effect=TvAuthError("revoked"))
    )
    entry = make_entry(HOST_1)
    assert await setup_entry(hass, entry) is False
    assert entry.state is RETRY
    assert tv.transport.close_calls >= 1, "the connection must be closed again"
    assert not hasattr(entry, "runtime_data")


# ------------------------------------------------------------------------ unload


async def test_unload_releases_everything(hass: Any, fleet: Fleet) -> None:
    tv = fleet.add(HOST_1)
    entry = make_entry(HOST_1)
    assert await setup_entry(hass, entry)
    runtime = entry.runtime_data

    assert await hass.config_entries.async_unload(entry.entry_id)

    assert entry.state is NOT_LOADED
    assert runtime.coordinator.shutdown_called is True
    assert tv.transport.close_calls >= 1
    assert tv.transport.connected is False
    assert entry.update_listeners == []
    for platform in PLATFORM_COUNTS:
        assert hass.entities(entry, platform) == []


async def test_unload_keeps_the_connection_if_platforms_stay_loaded(
    hass: Any, fleet: Fleet, monkeypatch: pytest.MonkeyPatch
) -> None:
    tv = fleet.add(HOST_1)
    entry = make_entry(HOST_1)
    assert await setup_entry(hass, entry)
    monkeypatch.setattr(
        hass.config_entries, "async_unload_platforms", AsyncMock(return_value=False)
    )

    assert await integration.async_unload_entry(hass, entry) is False
    assert entry.runtime_data.coordinator.shutdown_called is False
    assert tv.transport.close_calls == 0


async def test_options_change_reloads_the_entry_once(hass: Any, fleet: Fleet) -> None:
    fleet.add(HOST_1)
    entry = make_entry(HOST_1)
    assert await setup_entry(hass, entry)
    old = entry.runtime_data

    hass.config_entries.async_update_entry(entry, options={CONF_SCAN_INTERVAL: 12})
    await hass.async_block_till_done()

    assert entry.state is LOADED
    assert entry.runtime_data is not old
    assert old.coordinator.shutdown_called is True
    assert entry.runtime_data.coordinator.scan_interval == 12
    for platform, count in PLATFORM_COUNTS.items():
        assert len(hass.entities(entry, platform)) == count, platform
    assert len(entry.update_listeners) == 1

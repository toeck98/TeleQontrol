"""Diagnostics: structure, profile keys, TV state and PII redaction."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from custom_components.teleqontrol.const import (
    CONF_ADB_KEY_PATH,
    CONF_CLIENT_TYPE,
    CONF_HARDWARE,
    CONF_INPUT_ALIASES,
    CONF_MAC,
    CONF_SCAN_INTERVAL,
    CONF_SERIAL,
)
from custom_components.teleqontrol.diagnostics import TO_REDACT, async_get_config_entry_diagnostics
from tests.ha.fake_tv import Fleet, make_mac
from tests.ha.helpers import HDMI_1_ID, HOST_1, HOST_2, make_entry, setup_entry

REDACTED = "**REDACTED**"
KEY_PATH = "/config/.storage/teleqontrol/test-adbkey"


async def _diagnostics(hass: Any, entry: Any) -> dict[str, Any]:
    return await async_get_config_entry_diagnostics(hass, entry)


def test_redaction_keys() -> None:
    assert {"host", "mac", "serial", "adb_key_path", "unique_id"} == TO_REDACT


async def test_pii_is_redacted(hass: Any, fleet: Fleet, tmp_path: Path) -> None:
    key_path = str(tmp_path / "custom-adbkey")
    fleet.add(HOST_1, serial="SN-A", mac=make_mac(1))
    entry = make_entry(
        HOST_1,
        unique_id="SN-A",
        mac=make_mac(1),
        options={CONF_SCAN_INTERVAL: 15, CONF_MAC: make_mac(1)},
        **{CONF_ADB_KEY_PATH: key_path},
    )
    assert await setup_entry(hass, entry)

    result = await _diagnostics(hass, entry)

    data = result["entry"]["data"]
    for key in ("host", CONF_MAC, CONF_SERIAL, CONF_ADB_KEY_PATH):
        assert data[key] == REDACTED, key
    assert result["entry"]["unique_id"] == REDACTED
    assert result["entry"]["options"][CONF_MAC] == REDACTED
    # Everything else is kept.
    assert data["port"] == 5555
    assert data["model"] == "C7K"
    assert result["entry"]["options"][CONF_SCAN_INTERVAL] == 15
    assert result["entry"]["title"] == "Living Room"

    dump = json.dumps(result, default=str)
    for secret in (HOST_1, make_mac(1), "SN-A", key_path):
        assert secret not in dump, secret


async def test_structure_profile_and_state_of_a_c7k(hass: Any, fleet: Fleet) -> None:
    fleet.add(HOST_1, serial="SN-A", mac=make_mac(1))
    entry = make_entry(
        HOST_1,
        unique_id="SN-A",
        mac=make_mac(1),
        options={CONF_INPUT_ALIASES: {HDMI_1_ID: "Console"}},
    )
    assert await setup_entry(hass, entry)

    result = await _diagnostics(hass, entry)

    assert set(result) == {"entry", "profile", "state", "inputs"}
    assert set(result["entry"]) == {"title", "unique_id", "data", "options"}

    profile = result["profile"]
    assert profile["profile_id"] == "tcl_mt9653_a14"
    assert profile["name"]
    assert profile["verified_settings"] == sorted(profile["verified_settings"])
    assert profile["unverified_settings"] == sorted(profile["unverified_settings"])
    assert {"backlight", "brightness", "color_temperature"} <= set(profile["verified_settings"])
    assert profile["unverified_settings"]
    assert not set(profile["verified_settings"]) & set(profile["unverified_settings"])

    state = result["state"]
    assert set(state) == {
        "power",
        "is_reachable",
        "wakefulness",
        "backlight",
        "active_input",
        "input_signal",
        "volume",
        "is_muted",
        "vrr_refresh_rate",
        "settings",
    }
    assert state["power"] == "on"
    assert state["is_reachable"] is True
    assert state["backlight"] == 50
    assert state["settings"]["brightness"] == 50

    inputs = result["inputs"]
    assert [item["label"] for item in inputs] == [
        "Console",
        "HDMI 2",
        "HDMI 3",
        "HDMI 4",
        "Live TV",
    ]
    assert all(set(item) == {"input_id", "label", "is_tuner"} for item in inputs)
    assert [item["is_tuner"] for item in inputs] == [False, False, False, False, True]
    json.dumps(result)  # must be serialisable as is


async def test_generic_profile_and_missing_state(hass: Any, fleet: Fleet) -> None:
    fleet.add(HOST_2, serial="SN-B", mac=make_mac(2))
    entry = make_entry(
        HOST_2,
        unique_id="SN-B",
        mac=make_mac(2),
        **{CONF_CLIENT_TYPE: "SOME-OTHER-TV", CONF_HARDWARE: "other"},
    )
    assert await setup_entry(hass, entry)

    result = await _diagnostics(hass, entry)
    assert result["profile"]["profile_id"] == "generic_android_tv"
    assert result["profile"]["verified_settings"] == []

    # No state has been polled (yet): the section is empty instead of failing.
    entry.runtime_data.coordinator.data = None
    assert (await _diagnostics(hass, entry))["state"] is None

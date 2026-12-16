"""Config flow, authorize step, reconfigure flow and options flow."""

from __future__ import annotations

from typing import Any

import pytest

from custom_components.teleqontrol.api import TclTvClient, TeleQontrolError
from custom_components.teleqontrol.const import (
    CONF_ANDROID_VERSION,
    CONF_BROADCAST_IP,
    CONF_CLIENT_TYPE,
    CONF_HARDWARE,
    CONF_INPUT_ALIASES,
    CONF_INPUTS,
    CONF_MAC,
    CONF_MODEL,
    CONF_SCAN_INTERVAL,
    CONF_SERIAL,
    CONF_STANDBY_SCAN_INTERVAL,
    DOMAIN,
)
from tests.ha import ha_stub
from tests.ha.conftest import KeygenRecorder
from tests.ha.fake_tv import Fleet, make_mac
from tests.ha.helpers import (
    HDMI_1_ID,
    HOST_1,
    HOST_2,
    MAC_1,
    make_entry,
    setup_entry,
)

FORM = ha_stub.FlowResultType.FORM
CREATE = ha_stub.FlowResultType.CREATE_ENTRY
ABORT = ha_stub.FlowResultType.ABORT
BROADCAST = "192.0.2.255"


async def start_user_flow(hass: Any) -> dict[str, Any]:
    return await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})


async def submit(hass: Any, result: dict[str, Any], user_input: dict[str, Any]) -> dict[str, Any]:
    return await hass.config_entries.flow.async_configure(result["flow_id"], user_input)


# --------------------------------------------------------------------- user step


async def test_user_step_shows_form(hass: Any) -> None:
    result = await start_user_flow(hass)
    assert result["type"] is FORM
    assert result["step_id"] == "user"
    assert result["errors"] == {}
    keys = {str(key) for key in result["data_schema"].schema}
    assert keys == {"host", "port", "name", "mac", "broadcast_ip"}


async def test_user_flow_creates_entry_with_detected_identity(
    hass: Any, fleet: Fleet, keygen: KeygenRecorder
) -> None:
    tv = fleet.add(HOST_1)
    result = await submit(hass, await start_user_flow(hass), {"host": HOST_1})

    assert result["type"] is CREATE
    assert result["title"] == "C7K"
    data = result["data"]
    assert data["host"] == HOST_1
    assert data["port"] == 5555
    assert data[CONF_MAC] == MAC_1
    assert data[CONF_BROADCAST_IP] == "255.255.255.255"
    assert data[CONF_SERIAL] == "SN-TEST-0001"
    assert data[CONF_MODEL] == "C7K"
    assert data[CONF_CLIENT_TYPE] == "TCL-EU-MT9653-S1"
    assert data[CONF_HARDWARE] == "mt5896"
    assert data[CONF_ANDROID_VERSION] == "14"
    assert [item["label"] for item in data[CONF_INPUTS]] == [
        "HDMI 1",
        "HDMI 2",
        "HDMI 3",
        "HDMI 4",
        "Live TV",
    ]
    assert data[CONF_INPUTS][-1]["is_tuner"] is True
    assert result["result"].unique_id == "SN-TEST-0001"
    assert keygen.paths, "the shared ADB key must have been generated"
    assert tv.transport.close_calls >= 1, "the probe connection must be closed again"


async def test_user_flow_with_optional_fields(hass: Any, fleet: Fleet) -> None:
    fleet.add(HOST_1)
    dashed_mac = make_mac(9).replace(":", "-")
    result = await submit(
        hass,
        await start_user_flow(hass),
        {"host": f" {HOST_1} ", "name": " Bedroom ", "mac": dashed_mac, "broadcast_ip": BROADCAST},
    )
    assert result["type"] is CREATE
    assert result["title"] == "Bedroom"
    assert result["data"]["host"] == HOST_1
    assert result["data"]["name"] == "Bedroom"
    assert result["data"][CONF_MAC] == make_mac(9), "the entered MAC wins over the detected one"
    assert result["data"][CONF_BROADCAST_IP] == BROADCAST


async def test_unique_id_falls_back_to_normalized_mac(hass: Any, fleet: Fleet) -> None:
    fleet.add(HOST_1, serial=None)
    result = await submit(hass, await start_user_flow(hass), {"host": HOST_1})
    assert result["type"] is CREATE
    assert result["result"].unique_id == MAC_1.replace(":", "").lower()


async def test_unique_id_falls_back_to_host_and_port(hass: Any, fleet: Fleet) -> None:
    fleet.add(HOST_1, serial="unknown", mac="")
    result = await submit(hass, await start_user_flow(hass), {"host": HOST_1})
    assert result["type"] is CREATE
    assert result["result"].unique_id == f"{HOST_1}:5555"
    assert result["data"][CONF_MAC] is None
    assert result["title"] == "C7K"


async def test_title_falls_back_to_generic_model_name(hass: Any, fleet: Fleet) -> None:
    fleet.add(HOST_1, product_name="")
    result = await submit(hass, await start_user_flow(hass), {"host": HOST_1})
    assert result["type"] is CREATE
    # ``ro.product.model`` ("Smart TV Pro") is the next best model name.
    assert result["title"] == "Smart TV Pro"


async def test_cannot_connect(hass: Any, fleet: Fleet) -> None:
    fleet.add(HOST_1, reachable=False)
    result = await submit(hass, await start_user_flow(hass), {"host": HOST_1})
    assert result["type"] is FORM
    assert result["step_id"] == "user"
    assert result["errors"] == {"base": "cannot_connect"}
    assert not hass.config_entries.async_entries(DOMAIN)


async def test_unexpected_error_is_reported(
    hass: Any, fleet: Fleet, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def broken(self: TclTvClient) -> None:
        raise TeleQontrolError("boom")

    monkeypatch.setattr(TclTvClient, "async_identify", broken)
    fleet.add(HOST_1)
    result = await submit(hass, await start_user_flow(hass), {"host": HOST_1})
    assert result["errors"] == {"base": "unknown"}


async def test_invalid_input_is_reported_per_field(hass: Any, fleet: Fleet) -> None:
    result = await submit(
        hass,
        await start_user_flow(hass),
        {"host": "  ", "mac": "not-a-mac", "broadcast_ip": "300.1.1.1"},
    )
    assert result["type"] is FORM
    assert result["errors"] == {
        "host": "invalid_host",
        "mac": "invalid_mac",
        "broadcast_ip": "invalid_broadcast_ip",
    }
    assert not fleet.tvs, "no connection may be attempted with invalid input"


async def test_schema_rejects_invalid_port(hass: Any) -> None:
    result = await start_user_flow(hass)
    with pytest.raises(ha_stub.InvalidData):
        await submit(hass, result, {"host": HOST_1, "port": 70000})


# -------------------------------------------------------------- authorize step


async def test_auth_error_leads_to_authorize_step_and_succeeds(hass: Any, fleet: Fleet) -> None:
    tv = fleet.add(HOST_1)
    tv.transport.auth_required = True

    result = await submit(hass, await start_user_flow(hass), {"host": HOST_1})
    assert result["type"] is FORM
    assert result["step_id"] == "authorize"
    assert result["description_placeholders"] == {"host": HOST_1}
    assert result["errors"] is None or result["errors"] == {}

    # The user has not confirmed the dialog yet.
    result = await submit(hass, result, {})
    assert result["step_id"] == "authorize"
    assert result["errors"] == {"base": "auth_failed"}

    tv.transport.auth_required = False
    result = await submit(hass, result, {})
    assert result["type"] is CREATE
    assert result["data"][CONF_SERIAL] == "SN-TEST-0001"
    assert result["data"]["host"] == HOST_1


async def test_authorize_step_reports_connection_loss(hass: Any, fleet: Fleet) -> None:
    tv = fleet.add(HOST_1)
    tv.transport.auth_required = True
    result = await submit(hass, await start_user_flow(hass), {"host": HOST_1})

    tv.transport.auth_required = False
    tv.transport.reachable = False
    result = await submit(hass, result, {})
    assert result["step_id"] == "authorize"
    assert result["errors"] == {"base": "cannot_connect"}


# ------------------------------------------------------------------- duplicates


async def test_duplicate_unique_id_aborts_and_updates_host(hass: Any, fleet: Fleet) -> None:
    existing = make_entry(HOST_1)
    hass.config_entries.async_add(existing)
    fleet.add(HOST_2)  # the same TV (same serial) under a new address

    result = await submit(hass, await start_user_flow(hass), {"host": HOST_2})
    assert result["type"] is ABORT
    assert result["reason"] == "already_configured"
    assert existing.data["host"] == HOST_2
    assert len(hass.config_entries.async_entries(DOMAIN)) == 1


async def test_duplicate_with_same_address_aborts_without_changes(hass: Any, fleet: Fleet) -> None:
    existing = make_entry(HOST_1)
    hass.config_entries.async_add(existing)
    fleet.add(HOST_1)
    before = dict(existing.data)

    result = await submit(hass, await start_user_flow(hass), {"host": HOST_1})
    assert result["type"] is ABORT
    assert result["reason"] == "already_configured"
    assert dict(existing.data) == before


async def test_two_different_tvs_can_be_added(hass: Any, fleet: Fleet) -> None:
    fleet.add(HOST_1, serial="SN-A", mac=make_mac(1))
    fleet.add(HOST_2, serial="SN-B", mac=make_mac(2), product_name="C7K-2")
    first = await submit(hass, await start_user_flow(hass), {"host": HOST_1})
    second = await submit(hass, await start_user_flow(hass), {"host": HOST_2})
    assert first["type"] is second["type"] is CREATE
    assert {e.unique_id for e in hass.config_entries.async_entries(DOMAIN)} == {"SN-A", "SN-B"}


# ------------------------------------------------------------------ reconfigure


async def start_reconfigure(hass: Any, entry: Any) -> dict[str, Any]:
    return await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": "reconfigure", "entry_id": entry.entry_id}
    )


async def test_reconfigure_changes_host_and_keeps_entities(hass: Any, fleet: Fleet) -> None:
    fleet.add(HOST_1)
    fleet.add(HOST_2)  # same TV (same serial) after a DHCP change
    entry = make_entry(HOST_1)
    assert await setup_entry(hass, entry)
    player_before = hass.entities(entry, "media_player")[0]
    unique_id_before = player_before.unique_id

    result = await start_reconfigure(hass, entry)
    assert result["type"] is FORM
    assert result["step_id"] == "reconfigure"
    assert schema_key(result, "host").default() == HOST_1

    result = await submit(
        hass,
        result,
        {"host": HOST_2, "port": 5555, "mac": "", "broadcast_ip": BROADCAST},
    )
    assert result["type"] is ABORT
    assert result["reason"] == "reconfigure_successful"
    await hass.async_block_till_done()

    assert entry.data["host"] == HOST_2
    assert entry.data[CONF_BROADCAST_IP] == BROADCAST
    assert entry.data[CONF_MAC] == MAC_1, "an empty MAC field keeps the known address"
    assert entry.unique_id == "SN-TEST-0001"
    assert entry.runtime_data.client.host == HOST_2
    player_after = hass.entities(entry, "media_player")[0]
    assert player_after.unique_id == unique_id_before
    assert len(hass.entities(entry, "media_player")) == 1


async def test_reconfigure_mac_only_works_while_tv_is_off(hass: Any, fleet: Fleet) -> None:
    tv = fleet.add(HOST_1)
    entry = make_entry(HOST_1)
    assert await setup_entry(hass, entry)
    tv.set_deep_standby()
    connects_before = tv.transport.connect_calls

    result = await submit(
        hass,
        await start_reconfigure(hass, entry),
        {"host": HOST_1, "port": 5555, "mac": make_mac(7), "broadcast_ip": "255.255.255.255"},
    )
    assert result["type"] is ABORT
    assert result["reason"] == "reconfigure_successful"
    assert entry.data[CONF_MAC] == make_mac(7)
    # The flow itself did not need a connection (host/port unchanged).
    assert tv.transport.connect_calls == connects_before
    await hass.async_block_till_done()


async def test_reconfigure_updates_broadcast_override_in_options(hass: Any, fleet: Fleet) -> None:
    fleet.add(HOST_1)
    entry = make_entry(HOST_1, options={CONF_BROADCAST_IP: "192.0.2.254"})
    assert await setup_entry(hass, entry)

    result = await submit(
        hass,
        await start_reconfigure(hass, entry),
        {"host": HOST_1, "port": 5555, "mac": "", "broadcast_ip": BROADCAST},
    )
    assert result["type"] is ABORT
    assert entry.options[CONF_BROADCAST_IP] == BROADCAST
    await hass.async_block_till_done()
    assert entry.runtime_data.client._broadcast_ip == BROADCAST


async def test_reconfigure_rejects_a_different_tv(hass: Any, fleet: Fleet) -> None:
    fleet.add(HOST_1)
    fleet.add(HOST_2, serial="SN-OTHER", mac=make_mac(2))
    entry = make_entry(HOST_1)
    assert await setup_entry(hass, entry)

    result = await submit(
        hass,
        await start_reconfigure(hass, entry),
        {"host": HOST_2, "port": 5555, "mac": "", "broadcast_ip": "255.255.255.255"},
    )
    assert result["type"] is ABORT
    assert result["reason"] == "wrong_device"
    assert entry.data["host"] == HOST_1


async def test_reconfigure_rejects_a_tv_with_a_different_mac(hass: Any, fleet: Fleet) -> None:
    fleet.add(HOST_1)
    fleet.add(HOST_2, serial=None, mac=make_mac(2))
    entry = make_entry(HOST_1)
    assert await setup_entry(hass, entry)

    result = await submit(
        hass,
        await start_reconfigure(hass, entry),
        {"host": HOST_2, "port": 5555, "mac": "", "broadcast_ip": "255.255.255.255"},
    )
    assert result["reason"] == "wrong_device"


@pytest.mark.parametrize(
    ("auth_required", "reachable", "expected"),
    [(False, False, "cannot_connect"), (True, True, "auth_failed")],
)
async def test_reconfigure_connection_errors(
    hass: Any, fleet: Fleet, auth_required: bool, reachable: bool, expected: str
) -> None:
    fleet.add(HOST_1)
    new_tv = fleet.add(HOST_2, reachable=reachable)
    new_tv.transport.auth_required = auth_required
    entry = make_entry(HOST_1)
    assert await setup_entry(hass, entry)

    result = await submit(
        hass,
        await start_reconfigure(hass, entry),
        {"host": HOST_2, "port": 5555, "mac": "", "broadcast_ip": "255.255.255.255"},
    )
    assert result["type"] is FORM
    assert result["step_id"] == "reconfigure"
    assert result["errors"] == {"base": expected}
    assert entry.data["host"] == HOST_1


async def test_reconfigure_validates_fields(hass: Any, fleet: Fleet) -> None:
    fleet.add(HOST_1)
    entry = make_entry(HOST_1)
    assert await setup_entry(hass, entry)

    result = await submit(
        hass,
        await start_reconfigure(hass, entry),
        {"host": HOST_1, "port": 5555, "mac": "zz", "broadcast_ip": "255.255.255.255"},
    )
    assert result["errors"] == {"mac": "invalid_mac"}
    # The form is shown again with the values the user typed.
    assert result["step_id"] == "reconfigure"


# ---------------------------------------------------------------------- options


def schema_keys(result: dict[str, Any]) -> list[str]:
    return [str(key) for key in result["data_schema"].schema]


def schema_key(result: dict[str, Any], name: str) -> Any:
    return next(key for key in result["data_schema"].schema if key == name)


async def test_options_flow_stores_intervals_broadcast_and_aliases(hass: Any, fleet: Fleet) -> None:
    fleet.add(HOST_1)
    entry = make_entry(HOST_1)
    assert await setup_entry(hass, entry)

    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["type"] is FORM
    assert result["step_id"] == "init"
    assert schema_keys(result) == [
        "scan_interval",
        "standby_scan_interval",
        "broadcast_ip",
        "HDMI 1",
        "HDMI 2",
        "HDMI 3",
        "HDMI 4",
        "Live TV",
    ]
    assert schema_key(result, "scan_interval").default() == 30
    assert schema_key(result, "standby_scan_interval").default() == 120
    assert schema_key(result, "broadcast_ip").default() == "255.255.255.255"

    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {
            "scan_interval": 10,
            "standby_scan_interval": "60",
            "broadcast_ip": BROADCAST,
            "HDMI 1": " Apple TV ",
            "HDMI 2": "",
        },
    )
    assert result["type"] is CREATE
    assert dict(entry.options) == {
        CONF_SCAN_INTERVAL: 10,
        CONF_STANDBY_SCAN_INTERVAL: 60,
        CONF_BROADCAST_IP: BROADCAST,
        CONF_INPUT_ALIASES: {HDMI_1_ID: "Apple TV"},
    }

    # The update listener reloads the entry, so the new options are live.
    await hass.async_block_till_done()
    coordinator = entry.runtime_data.coordinator
    assert coordinator.scan_interval == 10
    assert coordinator.standby_scan_interval == 60
    assert coordinator.input_label_map()[HDMI_1_ID] == "Apple TV"


async def test_options_flow_preselects_current_values(hass: Any, fleet: Fleet) -> None:
    fleet.add(HOST_1)
    entry = make_entry(
        HOST_1,
        options={
            CONF_SCAN_INTERVAL: 10,
            CONF_STANDBY_SCAN_INTERVAL: 45,
            CONF_BROADCAST_IP: BROADCAST,
            CONF_INPUT_ALIASES: {HDMI_1_ID: "Apple TV"},
        },
    )
    assert await setup_entry(hass, entry)

    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert schema_key(result, "scan_interval").default() == 10
    assert schema_key(result, "standby_scan_interval").default() == 45
    assert schema_key(result, "broadcast_ip").default() == BROADCAST
    assert schema_key(result, "HDMI 1").description == {"suggested_value": "Apple TV"}
    assert schema_key(result, "HDMI 2").description == {"suggested_value": None}


async def test_options_flow_rejects_invalid_broadcast_and_keeps_input(
    hass: Any, fleet: Fleet
) -> None:
    fleet.add(HOST_1)
    entry = make_entry(HOST_1)
    assert await setup_entry(hass, entry)

    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {
            "scan_interval": 12,
            "standby_scan_interval": 90,
            "broadcast_ip": "nope",
            "HDMI 3": "Console",
        },
    )
    assert result["type"] is FORM
    assert result["errors"] == {"broadcast_ip": "invalid_broadcast_ip"}
    assert schema_key(result, "scan_interval").default() == 12
    assert schema_key(result, "HDMI 3").description == {"suggested_value": "Console"}
    assert not entry.options


async def test_options_flow_enforces_interval_range(hass: Any, fleet: Fleet) -> None:
    fleet.add(HOST_1)
    entry = make_entry(HOST_1)
    assert await setup_entry(hass, entry)
    result = await hass.config_entries.options.async_init(entry.entry_id)
    for bad in (1, 301):
        with pytest.raises(ha_stub.InvalidData):
            await hass.config_entries.options.async_configure(
                result["flow_id"],
                {"scan_interval": bad, "standby_scan_interval": 60, "broadcast_ip": BROADCAST},
            )


async def test_options_flow_for_entry_that_is_not_loaded_uses_stored_inputs(hass: Any) -> None:
    entry = make_entry(HOST_1)
    hass.config_entries.async_add(entry)
    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert schema_keys(result)[3:] == ["HDMI 1", "HDMI 2", "HDMI 3", "HDMI 4", "Live TV"]


async def test_options_flow_falls_back_to_profile_inputs(hass: Any) -> None:
    entry = make_entry(HOST_1, **{CONF_INPUTS: []})
    hass.config_entries.async_add(entry)
    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert schema_keys(result)[3:] == ["HDMI 1", "HDMI 2", "HDMI 3", "HDMI 4", "Live TV"]


async def test_options_flow_without_any_known_inputs(hass: Any) -> None:
    entry = make_entry(HOST_1, stored_identity=False)
    hass.config_entries.async_add(entry)
    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert schema_keys(result) == ["scan_interval", "standby_scan_interval", "broadcast_ip"]

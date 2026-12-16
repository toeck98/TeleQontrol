"""Two TVs configured at the same time must stay completely independent."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

import pytest

from custom_components.teleqontrol.api import PowerState, TeleQontrolError
from custom_components.teleqontrol.const import CONF_CLIENT_TYPE, CONF_HARDWARE, DOMAIN
from tests.ha import ha_stub
from tests.ha.fake_tv import FakeTv, Fleet, make_mac
from tests.ha.helpers import HOST_1, HOST_2, make_entry, setup_entry

PLATFORMS = ("media_player", "number", "select", "sensor", "binary_sensor", "switch", "button")
C7K_ENTITY_COUNT = 1 + 4 + 4 + 2 + 2 + 2 + 2
"""media_player + numbers + selects + sensors + binary sensors + switches + buttons of one C7K."""


class TwoTvs:
    """TV 1: C7K that is on. TV 2: C7K in deep standby (ADB port closed)."""

    def __init__(self, hass: Any, fleet: Fleet) -> None:
        self.hass = hass
        self.tv1: FakeTv = fleet.add(HOST_1, serial="SN-A", mac=make_mac(1))
        self.tv2: FakeTv = fleet.add(
            HOST_2, serial="SN-B", mac=make_mac(2), awake=False, reachable=False
        )
        self.entry1 = make_entry(HOST_1, unique_id="SN-A", mac=make_mac(1), title="Living Room")
        self.entry2 = make_entry(HOST_2, unique_id="SN-B", mac=make_mac(2), title="Bedroom")

    async def setup(self) -> None:
        assert await setup_entry(self.hass, self.entry1)
        assert await setup_entry(self.hass, self.entry2)

    def player(self, entry: Any) -> Any:
        return self.hass.entities(entry, "media_player")[0]


@pytest.fixture
async def two_tvs(hass: Any, fleet: Fleet) -> TwoTvs:
    tvs = TwoTvs(hass, fleet)
    await tvs.setup()
    return tvs


async def test_both_entries_load_with_their_own_state(two_tvs: TwoTvs) -> None:
    c1 = two_tvs.entry1.runtime_data.coordinator
    c2 = two_tvs.entry2.runtime_data.coordinator
    assert c1.data.power is PowerState.ON
    assert c1.data.is_reachable is True
    assert c1.data.backlight == 50
    assert c2.data.power is PowerState.OFF
    assert c2.data.is_reachable is False
    assert two_tvs.player(two_tvs.entry1).state == "on"
    assert two_tvs.player(two_tvs.entry2).state == "off"
    # Adaptive polling is decided per TV.
    assert c1.update_interval == timedelta(seconds=30)
    assert c2.update_interval == timedelta(seconds=120)


async def test_runtime_objects_are_not_shared(two_tvs: TwoTvs) -> None:
    r1 = two_tvs.entry1.runtime_data
    r2 = two_tvs.entry2.runtime_data
    assert r1 is not r2
    assert r1.client is not r2.client
    assert r1.coordinator is not r2.coordinator
    assert r1.coordinator.client is r1.client
    assert r2.coordinator.client is r2.client
    assert r1.client._op_lock is not r2.client._op_lock
    assert r1.client._transport is not r2.client._transport
    assert (r1.client.host, r2.client.host) == (HOST_1, HOST_2)
    assert (r1.client.mac, r2.client.mac) == (make_mac(1), make_mac(2))
    assert (r1.entry_unique_id, r2.entry_unique_id) == ("SN-A", "SN-B")
    assert r1.identity.serial == "SN-A"
    assert r2.identity.serial == "SN-B"
    assert not two_tvs.hass.data, "nothing may be stored in hass.data"


async def test_devices_and_unique_ids_are_separate(two_tvs: TwoTvs) -> None:
    hass = two_tvs.hass
    infos = {}
    for entry in (two_tvs.entry1, two_tvs.entry2):
        info = two_tvs.player(entry).device_info
        infos[entry.unique_id] = info
        assert info["manufacturer"] == "TCL"
        assert info["model"] == "C7K"
        assert info["sw_version"] == "14"
        assert info["hw_version"] == "mt5896"
    assert infos["SN-A"]["identifiers"] == {(DOMAIN, "SN-A")}
    assert infos["SN-B"]["identifiers"] == {(DOMAIN, "SN-B")}
    assert infos["SN-A"]["connections"] == {("mac", make_mac(1))}
    assert infos["SN-B"]["connections"] == {("mac", make_mac(2))}
    assert infos["SN-A"]["name"] == "Living Room"
    assert infos["SN-B"]["name"] == "Bedroom"

    ids: list[str] = []
    for entry in (two_tvs.entry1, two_tvs.entry2):
        for platform in PLATFORMS:
            ids.extend(e.unique_id for e in hass.entities(entry, platform))
    assert len(ids) == len(set(ids)) == 2 * C7K_ENTITY_COUNT
    assert all(i.startswith(("SN-A_", "SN-B_")) for i in ids)


async def test_commands_only_reach_their_own_tv(two_tvs: TwoTvs) -> None:
    c1 = two_tvs.entry1.runtime_data.coordinator
    await c1.async_set_backlight(80)
    await c1.async_set_volume(35)
    assert two_tvs.tv1.backlight == 80
    assert two_tvs.tv1.volume == 35
    assert two_tvs.tv2.transport.commands == []
    assert two_tvs.tv2.backlight == 50


async def test_picture_commands_only_reach_their_own_tv(two_tvs: TwoTvs) -> None:
    c1 = two_tvs.entry1.runtime_data.coordinator
    await c1.async_set_setting("brightness", 77)
    await c1.async_set_setting("color_temperature", 2)
    assert two_tvs.tv1.picture["brightness"] == 77
    assert two_tvs.tv1.picture["color_temperature"] == 2
    assert two_tvs.tv2.transport.commands == []
    assert two_tvs.tv2.picture["brightness"] == 50
    assert two_tvs.tv2.picture["color_temperature"] == 1


async def test_switch_and_picture_mode_writes_only_reach_their_own_tv(two_tvs: TwoTvs) -> None:
    c1 = two_tvs.entry1.runtime_data.coordinator
    await c1.async_set_setting("vrr_mode", False)
    await c1.async_set_setting("allm_mode", False)
    await c1.async_set_setting("picture_mode", 19)
    assert two_tvs.tv1.picture["vrr_mode"] == 0
    assert two_tvs.tv1.picture["allm_mode"] == 0
    assert two_tvs.tv1.picture["picture_mode"] == 19
    assert two_tvs.tv2.transport.commands == []
    assert two_tvs.tv2.picture["vrr_mode"] == 1
    assert two_tvs.tv2.picture["picture_mode"] == 21


async def test_generic_tv_only_gets_the_base_entities(hass: Any, fleet: Fleet) -> None:
    """TV 1 (C7K profile) gets every picture/diagnostic entity, TV 2 (generic) none."""
    fleet.add(HOST_1, serial="SN-A", mac=make_mac(1))
    fleet.add(HOST_2, serial="SN-B", mac=make_mac(2))
    c7k = make_entry(HOST_1, unique_id="SN-A", mac=make_mac(1), title="Living Room")
    generic = make_entry(
        HOST_2,
        unique_id="SN-B",
        mac=make_mac(2),
        title="Bedroom",
        **{CONF_CLIENT_TYPE: "SOME-OTHER-TV", CONF_HARDWARE: "other"},
    )
    assert await setup_entry(hass, c7k)
    assert await setup_entry(hass, generic)

    assert c7k.runtime_data.client.profile.profile_id == "tcl_mt9653_a14"
    assert generic.runtime_data.client.profile.profile_id == "generic_android_tv"

    counts = {
        platform: (len(hass.entities(c7k, platform)), len(hass.entities(generic, platform)))
        for platform in PLATFORMS
    }
    assert counts == {
        "media_player": (1, 1),
        "number": (4, 0),
        "select": (4, 1),
        "sensor": (2, 0),
        "binary_sensor": (2, 0),
        "switch": (2, 0),
        "button": (2, 2),
    }
    generic_ids = {e.unique_id for p in PLATFORMS for e in hass.entities(generic, p)}
    assert generic_ids == {
        "SN-B_media_player",
        "SN-B_input_source",
        "SN-B_wake_on_lan",
        "SN-B_refresh",
    }
    # The generic TV never reads (or writes) any Binder setting.
    assert not any("service call" in c for c in fleet.tvs[HOST_2].transport.commands)
    assert generic.runtime_data.coordinator.data.settings == {}


async def test_waking_one_tv_does_not_disturb_the_other(two_tvs: TwoTvs, fleet: Fleet) -> None:
    c1 = two_tvs.entry1.runtime_data.coordinator
    c2 = two_tvs.entry2.runtime_data.coordinator
    seen: dict[str, PowerState] = {}

    async def during_wol() -> None:
        # Both coordinators refresh while TV 2 is waking up.
        await c2.async_refresh()
        await c1.async_refresh()
        seen["tv2"] = c2.data.power
        seen["tv1"] = c1.data.power

    fleet.wol_hook = during_wol
    commands_before = list(two_tvs.tv1.transport.commands)
    await c2.async_turn_on()

    assert seen == {"tv2": PowerState.WAKING, "tv1": PowerState.ON}
    assert fleet.wol == [(make_mac(2), "255.255.255.255")]
    assert c2.data.power is PowerState.ON
    assert c2.update_interval == timedelta(seconds=30)
    assert two_tvs.player(two_tvs.entry2).state == "on"
    # TV 1 was only polled, never commanded.
    new_commands = two_tvs.tv1.transport.commands[len(commands_before) :]
    assert all("@@TQ:wake@@" in command for command in new_commands)


async def test_unloading_tv1_leaves_tv2_untouched(two_tvs: TwoTvs) -> None:
    hass = two_tvs.hass
    c2 = two_tvs.entry2.runtime_data.coordinator
    client2 = two_tvs.entry2.runtime_data.client
    player2 = two_tvs.player(two_tvs.entry2)
    runtime1 = two_tvs.entry1.runtime_data

    assert await hass.config_entries.async_unload(two_tvs.entry1.entry_id)

    # TV 1: everything torn down.
    assert runtime1.coordinator.shutdown_called is True
    assert two_tvs.tv1.transport.close_calls >= 1
    assert two_tvs.tv1.transport.connected is False
    assert two_tvs.entry1.state is ha_stub.ConfigEntryState.NOT_LOADED
    for platform in PLATFORMS:
        assert hass.entities(two_tvs.entry1, platform) == []

    # TV 2: still loaded, still wired up and fully functional.
    assert two_tvs.entry2.state is ha_stub.ConfigEntryState.LOADED
    assert c2.shutdown_called is False
    assert two_tvs.entry2.runtime_data.client is client2
    assert hass.entities(two_tvs.entry2, "media_player") == [player2]
    assert len(hass.entities(two_tvs.entry2, "button")) == 2

    writes = player2.state_writes
    await c2.async_refresh()
    assert player2.state_writes == writes + 1, "TV 2 entities still follow their coordinator"
    assert player2.state == "off"
    await c2.async_turn_on()
    assert c2.data.power is PowerState.ON
    assert two_tvs.tv1.transport.commands.count("input keyevent 223") == 0


async def test_a_failing_tv_does_not_affect_the_other(
    two_tvs: TwoTvs, monkeypatch: pytest.MonkeyPatch
) -> None:
    c1 = two_tvs.entry1.runtime_data.coordinator
    c2 = two_tvs.entry2.runtime_data.coordinator

    async def broken() -> None:
        raise TeleQontrolError("boom")

    monkeypatch.setattr(two_tvs.entry2.runtime_data.client, "async_poll_state", broken)
    await c2.async_refresh()
    await c1.async_refresh()

    assert c2.last_update_success is False
    assert two_tvs.player(two_tvs.entry2).available is False
    assert c1.last_update_success is True
    assert two_tvs.player(two_tvs.entry1).available is True
    assert c1.data.power is PowerState.ON

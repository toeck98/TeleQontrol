"""Domain actions: single TV, several TVs, validation and the shared service lifecycle."""

from __future__ import annotations

from dataclasses import replace
from typing import Any

import pytest
import voluptuous as vol

from custom_components.teleqontrol import services
from custom_components.teleqontrol.api import TeleQontrolError
from custom_components.teleqontrol.const import (
    CONF_CLIENT_TYPE,
    CONF_HARDWARE,
    DOMAIN,
)
from tests.ha import ha_stub
from tests.ha.fake_tv import FakeTv, Fleet, make_mac
from tests.ha.helpers import HOST_1, HOST_2, make_entry, setup_entry

SEND = "send_keyevent"
PRESET = "apply_picture_preset"


class Env:
    """TV 1 and TV 2 (both awake C7Ks) with a device registry entry each."""

    def __init__(self, hass: Any, fleet: Fleet) -> None:
        self.hass = hass
        self.tv1: FakeTv = fleet.add(HOST_1, serial="SN-A", mac=make_mac(1))
        self.tv2: FakeTv = fleet.add(HOST_2, serial="SN-B", mac=make_mac(2))
        self.entry1 = make_entry(HOST_1, unique_id="SN-A", mac=make_mac(1), title="Living Room")
        self.entry2 = make_entry(HOST_2, unique_id="SN-B", mac=make_mac(2), title="Bedroom")
        self.device1 = ""
        self.device2 = ""

    async def setup(self, *entries: Any) -> None:
        for entry in entries:
            assert await setup_entry(self.hass, entry)
        registry = self.hass.device_registry
        self.device1 = registry.async_get_or_create(
            config_entry_id=self.entry1.entry_id, identifiers={(DOMAIN, "SN-A")}
        ).id
        self.device2 = registry.async_get_or_create(
            config_entry_id=self.entry2.entry_id, identifiers={(DOMAIN, "SN-B")}
        ).id

    async def call(self, service: str, **data: Any) -> None:
        await self.hass.services.async_call(DOMAIN, service, data, blocking=True)

    @staticmethod
    def keys(tv: FakeTv) -> list[str]:
        return [c for c in tv.transport.commands if c.startswith("input keyevent")]

    @staticmethod
    def writes(tv: FakeTv) -> list[str]:
        """Binder setter calls (polls are marker scripts and contain ``@@``)."""
        return [
            c
            for c in tv.transport.commands
            if c.startswith("service call tcl_tv_display") and "@@" not in c
        ]


@pytest.fixture
async def env(hass: Any, fleet: Fleet) -> Env:
    environment = Env(hass, fleet)
    await environment.setup(environment.entry1, environment.entry2)
    return environment


# ------------------------------------------------------------------ lifecycle


async def test_services_are_registered_once_per_domain(env: Env) -> None:
    registry = env.hass.services
    assert registry.async_services_for_domain(DOMAIN) == [PRESET, SEND]
    # Two TVs were set up, but the (idempotent) registration only happened once.
    assert registry.register_calls == 2
    services.async_register_services(env.hass)
    assert registry.register_calls == 2


async def test_unload_keeps_services_until_the_last_tv_is_gone(env: Env) -> None:
    hass = env.hass
    assert await hass.config_entries.async_unload(env.entry1.entry_id)
    assert hass.services.has_service(DOMAIN, SEND)
    assert hass.services.has_service(DOMAIN, PRESET)
    # TV 2 is still addressable after TV 1 left.
    await env.call(SEND, keycode=85)
    assert env.keys(env.tv2) == ["input keyevent 85"]

    assert await hass.config_entries.async_unload(env.entry2.entry_id)
    assert not hass.services.has_service(DOMAIN, SEND)
    assert not hass.services.has_service(DOMAIN, PRESET)
    assert hass.services.async_services_for_domain(DOMAIN) == []


async def test_reloading_a_single_tv_restores_the_services(hass: Any, fleet: Fleet) -> None:
    env = Env(hass, fleet)
    await env.setup(env.entry1)
    assert await hass.config_entries.async_reload(env.entry1.entry_id)
    assert hass.services.has_service(DOMAIN, SEND)
    await env.call(SEND, keycode=4)
    assert env.keys(env.tv1) == ["input keyevent 4"]


async def test_unload_of_an_unloaded_entry_is_harmless(env: Env) -> None:
    assert await env.hass.config_entries.async_unload(env.entry1.entry_id)
    assert await env.hass.config_entries.async_unload(env.entry1.entry_id)
    assert env.hass.services.has_service(DOMAIN, SEND)


def test_unregister_without_registration_is_a_noop(hass: Any) -> None:
    services.async_unregister_services(hass)
    assert not hass.services.has_service(DOMAIN, SEND)


# ---------------------------------------------------------------- send_keyevent


async def test_send_keyevent_to_a_single_tv_by_device(env: Env) -> None:
    await env.call(SEND, device_id=env.device1, keycode=85)
    assert env.keys(env.tv1) == ["input keyevent 85"]
    assert env.keys(env.tv2) == []


async def test_send_keyevent_to_a_single_tv_by_entry(env: Env) -> None:
    await env.call(SEND, entry_id=env.entry2.entry_id, keycode=164)
    assert env.keys(env.tv1) == []
    assert env.keys(env.tv2) == ["input keyevent 164"]


async def test_send_keyevent_to_both_tvs_by_device_list(env: Env) -> None:
    await env.call(SEND, device_id=[env.device1, env.device2], keycode=24)
    assert env.keys(env.tv1) == ["input keyevent 24"]
    assert env.keys(env.tv2) == ["input keyevent 24"]


async def test_send_keyevent_mixed_targets_do_not_duplicate(env: Env) -> None:
    await env.call(SEND, device_id=env.device1, entry_id=[env.entry1.entry_id], keycode=25)
    assert env.keys(env.tv1) == ["input keyevent 25"]
    assert env.keys(env.tv2) == []


async def test_send_keyevent_without_target_addresses_every_loaded_tv(env: Env) -> None:
    await env.call(SEND, keycode=3)
    assert env.keys(env.tv1) == ["input keyevent 3"]
    assert env.keys(env.tv2) == ["input keyevent 3"]


async def test_send_keyevent_without_target_skips_unloaded_tvs(env: Env) -> None:
    assert await env.hass.config_entries.async_unload(env.entry1.entry_id)
    await env.call(SEND, keycode=3)
    assert env.keys(env.tv1) == []
    assert env.keys(env.tv2) == ["input keyevent 3"]


async def test_send_keyevent_refreshes_once_per_tv(env: Env) -> None:
    c1 = env.entry1.runtime_data.coordinator
    c2 = env.entry2.runtime_data.coordinator
    before = (c1.refresh_count, c2.refresh_count)
    await env.call(SEND, keycode=85, device_id=env.device1)
    assert (c1.refresh_count, c2.refresh_count) == (before[0] + 1, before[1])


@pytest.mark.parametrize("keycode", [0, -1, 65536])
async def test_send_keyevent_rejects_invalid_keycodes(env: Env, keycode: int) -> None:
    with pytest.raises(ha_stub.ServiceValidationError) as err:
        await env.call(SEND, keycode=keycode)
    assert err.value.translation_key == "invalid_keycode"
    assert env.keys(env.tv1) == env.keys(env.tv2) == []


async def test_send_keyevent_schema_requires_a_numeric_keycode(env: Env) -> None:
    with pytest.raises(vol.Invalid):
        await env.call(SEND)
    with pytest.raises(vol.Invalid):
        await env.call(SEND, keycode="home")
    with pytest.raises(vol.Invalid):
        await env.call(SEND, keycode=85, device_id=5)


@pytest.mark.parametrize("target", [{"device_id": "nope"}, {"entry_id": "nope"}])
async def test_unknown_targets_are_rejected(env: Env, target: dict[str, str]) -> None:
    with pytest.raises(ha_stub.ServiceValidationError) as err:
        await env.call(SEND, keycode=85, **target)
    assert err.value.translation_key == "unknown_target"
    assert err.value.translation_placeholders == {"target": "nope"}
    assert env.keys(env.tv1) == env.keys(env.tv2) == []


async def test_unloaded_tv_is_an_unknown_target(env: Env) -> None:
    assert await env.hass.config_entries.async_unload(env.entry1.entry_id)
    with pytest.raises(ha_stub.ServiceValidationError) as err:
        await env.call(SEND, keycode=85, device_id=env.device1)
    assert err.value.translation_key == "unknown_target"


async def test_device_of_a_foreign_integration_is_an_unknown_target(env: Env) -> None:
    other = env.hass.device_registry.async_get_or_create(
        config_entry_id="not-ours", identifiers={("other", "x")}
    )
    with pytest.raises(ha_stub.ServiceValidationError) as err:
        await env.call(SEND, keycode=85, device_id=other.id)
    assert err.value.translation_key == "unknown_target"


async def test_no_loaded_tv_is_reported(hass: Any) -> None:
    services.async_register_services(hass)
    with pytest.raises(ha_stub.ServiceValidationError) as err:
        await hass.services.async_call(DOMAIN, SEND, {"keycode": 85}, blocking=True)
    assert err.value.translation_key == "no_loaded_tv"


async def test_keyevent_failure_becomes_a_home_assistant_error(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def broken(_keycode: int) -> None:
        raise TeleQontrolError("boom")

    monkeypatch.setattr(env.entry1.runtime_data.client, "async_send_keyevent", broken)
    with pytest.raises(ha_stub.HomeAssistantError) as err:
        await env.call(SEND, device_id=env.device1, keycode=85)
    assert err.value.translation_key == "command_failed"


# ----------------------------------------------------------- apply_picture_preset


async def test_preset_on_a_single_tv(env: Env) -> None:
    await env.call(
        PRESET,
        device_id=env.device1,
        backlight=80,
        brightness=45,
        contrast=90,
        sharpness=15,
        color_temperature="warm",
        motion_clarity="low",
    )
    picture = env.tv1.picture
    assert (picture["brightness"], picture["contrast"], picture["sharpness"]) == (45, 90, 15)
    assert (picture["color_temperature"], picture["motion_clarity"]) == (2, 1)
    assert env.tv1.backlight == 80
    c1 = env.entry1.runtime_data.coordinator
    assert c1.data.backlight == 80
    assert c1.data.settings["brightness"] == 45
    # TV 2 was neither written nor commanded.
    assert env.tv2.backlight == 50
    assert env.tv2.picture["brightness"] == 50
    assert env.writes(env.tv2) == []


async def test_preset_on_both_tvs_refreshes_each_tv_exactly_once(env: Env) -> None:
    c1 = env.entry1.runtime_data.coordinator
    c2 = env.entry2.runtime_data.coordinator
    before = (c1.refresh_count, c2.refresh_count)

    await env.call(
        PRESET,
        device_id=[env.device1, env.device2],
        brightness=60,
        contrast=70,
        color_temperature="cool",
    )

    for tv in (env.tv1, env.tv2):
        assert tv.picture["brightness"] == 60
        assert tv.picture["contrast"] == 70
        assert tv.picture["color_temperature"] == 0
    assert (c1.refresh_count, c2.refresh_count) == (before[0] + 1, before[1] + 1)


async def test_preset_by_entry_id_and_without_target(env: Env) -> None:
    await env.call(PRESET, entry_id=env.entry2.entry_id, sharpness=33)
    assert env.tv2.picture["sharpness"] == 33
    assert env.tv1.picture["sharpness"] == 10

    await env.call(PRESET, sharpness=44)
    assert env.tv1.picture["sharpness"] == env.tv2.picture["sharpness"] == 44


async def test_preset_values_are_written_in_canonical_order(env: Env) -> None:
    await env.call(PRESET, device_id=env.device1, contrast=11, brightness=22, sharpness=33)
    writes = env.writes(env.tv1)
    assert len(writes) == 3
    assert [w.split()[-3] for w in writes] == ["22", "11", "33"]


async def test_preset_with_picture_mode_is_applied_first(env: Env) -> None:
    await env.call(PRESET, device_id=env.device1, backlight=70, brightness=45, picture_mode="movie")
    assert env.tv1.picture["picture_mode"] == 19
    assert env.tv1.picture["brightness"] == 45
    assert env.tv1.backlight == 70
    writes = env.writes(env.tv1)
    # The picture mode loads its stored values, so it must be written before everything else.
    assert writes[0] == "service call tcl_tv_display 26 i32 0 i32 19 i32 2 i32 2"
    assert len(writes) == 3
    assert env.tv2.picture["picture_mode"] == 21
    assert env.writes(env.tv2) == []
    c1 = env.entry1.runtime_data.coordinator
    assert c1.data.settings["picture_mode"] == 19


async def test_preset_with_only_a_picture_mode(env: Env) -> None:
    await env.call(PRESET, picture_mode="sport")
    assert env.tv1.picture["picture_mode"] == env.tv2.picture["picture_mode"] == 20


async def test_empty_preset_is_rejected(env: Env) -> None:
    with pytest.raises(ha_stub.ServiceValidationError) as err:
        await env.call(PRESET, device_id=env.device1)
    assert err.value.translation_key == "empty_preset"


async def test_preset_schema_rejects_out_of_range_and_unknown_names(env: Env) -> None:
    for data in (
        {"brightness": 101},
        {"contrast": -1},
        {"picture_mode": "vivid"},
        {"color_temperature": "purple"},
        {"motion_clarity": "ludicrous"},
        {"unknown_field": 1},
    ):
        with pytest.raises(vol.Invalid):
            await env.call(PRESET, **data)
    assert env.tv1.picture["brightness"] == 50


async def test_preset_unknown_target_is_rejected(env: Env) -> None:
    with pytest.raises(ha_stub.ServiceValidationError) as err:
        await env.call(PRESET, device_id="nope", brightness=10)
    assert err.value.translation_key == "unknown_target"


async def test_preset_on_a_generic_tv_is_not_supported(hass: Any, fleet: Fleet) -> None:
    env = Env(hass, fleet)
    env.entry2 = make_entry(
        HOST_2,
        unique_id="SN-B",
        mac=make_mac(2),
        title="Bedroom",
        **{CONF_CLIENT_TYPE: "SOME-OTHER-TV", CONF_HARDWARE: "other"},
    )
    await env.setup(env.entry1, env.entry2)
    assert env.entry2.runtime_data.client.profile.profile_id == "generic_android_tv"

    with pytest.raises(ha_stub.ServiceValidationError) as err:
        await env.call(PRESET, device_id=env.device2, brightness=10)
    assert err.value.translation_key == "unsupported_setting"
    assert err.value.translation_placeholders == {
        "setting": "brightness",
        "tv": "Bedroom",
        "profile": "Generic Android TV",
    }

    # Validation happens before any write: a mixed group is not half applied.
    with pytest.raises(ha_stub.ServiceValidationError):
        await env.call(PRESET, device_id=[env.device1, env.device2], brightness=10)
    assert env.tv1.picture["brightness"] == 50

    # The same holds for the picture mode (Multi-TV: C7K writes it, generic refuses it).
    with pytest.raises(ha_stub.ServiceValidationError) as err:
        await env.call(PRESET, device_id=[env.device1, env.device2], picture_mode="movie")
    assert err.value.translation_placeholders["setting"] == "picture_mode"
    assert env.tv1.picture["picture_mode"] == 21
    assert env.writes(env.tv1) == []


async def test_unverified_or_read_only_settings_are_not_supported(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    client = env.entry1.runtime_data.client
    profile = client.profile
    spec = profile.settings["brightness"]
    patched = {**profile.settings, "brightness": replace(spec, verified=False)}
    monkeypatch.setattr(client, "_profile", replace(profile, settings=patched))
    with pytest.raises(ha_stub.ServiceValidationError) as err:
        await env.call(PRESET, device_id=env.device1, brightness=10)
    assert err.value.translation_key == "unsupported_setting"

    patched["brightness"] = replace(spec, setter_tx=None)
    monkeypatch.setattr(client, "_profile", replace(profile, settings=patched))
    with pytest.raises(ha_stub.ServiceValidationError) as err:
        await env.call(PRESET, device_id=env.device1, brightness=10)
    assert err.value.translation_key == "unsupported_setting"


async def test_values_outside_the_profile_range_are_rejected(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    client = env.entry1.runtime_data.client
    profile = client.profile
    narrow = replace(profile.settings["contrast"], min_value=10, max_value=90)
    monkeypatch.setattr(
        client, "_profile", replace(profile, settings={**profile.settings, "contrast": narrow})
    )
    for value in (5, 95):
        with pytest.raises(ha_stub.ServiceValidationError) as err:
            await env.call(PRESET, device_id=env.device1, contrast=value)
        assert err.value.translation_key == "invalid_setting_value"
        assert err.value.translation_placeholders["setting"] == "contrast"
    await env.call(PRESET, device_id=env.device1, contrast=50)
    assert env.tv1.picture["contrast"] == 50


async def test_enum_value_missing_from_the_profile_map_is_rejected(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    client = env.entry1.runtime_data.client
    profile = client.profile
    reduced = replace(profile.settings["color_temperature"], enum_map={1: "standard"})
    monkeypatch.setattr(
        client,
        "_profile",
        replace(profile, settings={**profile.settings, "color_temperature": reduced}),
    )
    with pytest.raises(ha_stub.ServiceValidationError) as err:
        await env.call(PRESET, device_id=env.device1, color_temperature="warm")
    assert err.value.translation_key == "invalid_setting_value"


async def test_preset_partial_failure_still_refreshes_what_was_applied(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    client = env.entry1.runtime_data.client
    coordinator = env.entry1.runtime_data.coordinator
    original = client.async_set_setting

    async def fail_on_contrast(key: str, value: int | bool, **kwargs: Any) -> bool:
        if key == "contrast":
            raise TeleQontrolError("boom")
        return await original(key, value, **kwargs)

    monkeypatch.setattr(client, "async_set_setting", fail_on_contrast)
    before = coordinator.refresh_count
    with pytest.raises(ha_stub.HomeAssistantError) as err:
        await env.call(PRESET, device_id=env.device1, brightness=61, contrast=70, sharpness=20)
    assert err.value.translation_key == "command_failed"
    assert env.tv1.picture["brightness"] == 61
    assert env.tv1.picture["sharpness"] == 10, "settings after the failure are not written"
    assert coordinator.refresh_count == before + 1


async def test_apply_settings_without_changes_does_not_refresh(env: Env) -> None:
    coordinator = env.entry1.runtime_data.coordinator
    before = coordinator.refresh_count
    await coordinator.async_apply_settings({})
    assert coordinator.refresh_count == before

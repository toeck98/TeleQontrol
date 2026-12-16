"""Entity platforms, the coordinator and the shared ADB key management."""

from __future__ import annotations

import dataclasses
import logging
import stat
from datetime import timedelta
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock

import pytest
from homeassistant.components.media_player import (
    MediaPlayerDeviceClass,
    MediaPlayerEntityFeature,
)
from homeassistant.components.number import NumberMode
from homeassistant.components.sensor import SensorDeviceClass, SensorStateClass
from homeassistant.helpers.entity import EntityCategory

import custom_components.teleqontrol.api.client as client_module
import custom_components.teleqontrol.coordinator as coordinator_module
from custom_components.teleqontrol.adb_keys import (
    async_ensure_adb_key,
    default_key_path,
    ensure_key_pair,
    resolve_key_path,
)
from custom_components.teleqontrol.api import (
    TCL_MT9653_A14_PROFILE,
    DeviceIdentity,
    PowerState,
    TclTvClient,
    TclTvState,
    TeleQontrolError,
    TvAuthError,
    TvUnreachableError,
)
from custom_components.teleqontrol.api.profiles.mt9653_a14 import (
    COLOR_TEMPERATURES,
    HDR_MODES,
    MOTION_CLARITY_MODES,
    PICTURE_MODES,
)
from custom_components.teleqontrol.const import (
    CONF_ADB_KEY_PATH,
    CONF_BROADCAST_IP,
    CONF_CLIENT_TYPE,
    CONF_HARDWARE,
    CONF_INPUT_ALIASES,
    CONF_SCAN_INTERVAL,
    CONF_STANDBY_SCAN_INTERVAL,
)
from custom_components.teleqontrol.coordinator import TeleQontrolCoordinator, get_option
from tests.ha import ha_stub
from tests.ha.conftest import KeygenRecorder
from tests.ha.fake_tv import TUNER, FakeTv, Fleet
from tests.ha.helpers import (
    HDMI_1_ID,
    HDMI_2_ID,
    HOST_1,
    MAC_1,
    make_entry,
    setup_entry,
)

BROADCAST = "192.0.2.255"
LOGGER = "custom_components.teleqontrol.coordinator"
SECONDS_30 = timedelta(seconds=30)
SECONDS_120 = timedelta(seconds=120)


class Env:
    """One loaded TV with direct access to its entities."""

    def __init__(self, hass: Any, tv: FakeTv, entry: Any) -> None:
        self.hass = hass
        self.tv = tv
        self.entry = entry

    @property
    def coordinator(self) -> TeleQontrolCoordinator:
        return self.entry.runtime_data.coordinator

    @property
    def client(self) -> TclTvClient:
        return self.entry.runtime_data.client

    def entities(self, platform: str) -> list[Any]:
        return self.hass.entities(self.entry, platform)

    @property
    def player(self) -> Any:
        return self.entities("media_player")[0]

    @property
    def backlight(self) -> Any:
        return self.entities("number")[0]

    @property
    def select(self) -> Any:
        return self.entities("select")[0]

    @property
    def wol_button(self) -> Any:
        return self.entities("button")[0]

    @property
    def refresh_button(self) -> Any:
        return self.entities("button")[1]


async def load(
    hass: Any, fleet: Fleet, tv_kwargs: dict[str, Any] | None = None, **entry: Any
) -> Env:
    tv = fleet.add(HOST_1, **(tv_kwargs or {}))
    config_entry = make_entry(HOST_1, **entry)
    assert await setup_entry(hass, config_entry)
    return Env(hass, tv, config_entry)


@pytest.fixture
async def env(hass: Any, fleet: Fleet) -> Env:
    return await load(hass, fleet)


async def go_deep_standby(env: Env) -> None:
    env.tv.set_deep_standby()
    await env.coordinator.async_refresh()


# ------------------------------------------------------------------ media player


async def test_media_player_static_attributes(env: Env) -> None:
    player = env.player
    assert player.unique_id == "SN-TEST-0001_media_player"
    assert player.has_entity_name is True
    assert player.name is None
    assert player.device_class is MediaPlayerDeviceClass.TV
    assert player.supported_features == (
        MediaPlayerEntityFeature.TURN_ON
        | MediaPlayerEntityFeature.TURN_OFF
        | MediaPlayerEntityFeature.SELECT_SOURCE
        | MediaPlayerEntityFeature.VOLUME_SET
        | MediaPlayerEntityFeature.VOLUME_MUTE
        | MediaPlayerEntityFeature.VOLUME_STEP
    )


async def test_media_player_state_while_on(env: Env) -> None:
    player = env.player
    assert player.state == "on"
    assert player.source == "HDMI 2"
    assert player.source_list == ["HDMI 1", "HDMI 2", "HDMI 3", "HDMI 4", "Live TV"]
    assert player.volume_level == 0.2
    assert player.is_volume_muted is False


async def test_media_player_state_in_standby_and_deep_standby(env: Env) -> None:
    env.tv.awake = False
    await env.coordinator.async_refresh()
    player = env.player
    assert env.coordinator.data.power is PowerState.STANDBY
    assert player.state == "off"
    assert player.source is None
    assert player.volume_level is None
    assert player.is_volume_muted is None
    assert env.coordinator.update_interval == SECONDS_120

    await go_deep_standby(env)
    assert env.coordinator.data.power is PowerState.OFF
    assert env.coordinator.data.is_reachable is False
    assert player.state == "off"
    assert player.available is True, "a TV in deep standby is off, not unavailable"


async def test_media_player_shows_on_while_waking(env: Env) -> None:
    env.coordinator.async_set_updated_data(TclTvState(power=PowerState.WAKING, is_reachable=False))
    assert env.player.state == "on"


async def test_media_player_unknown_active_input_and_volume_clamp(env: Env) -> None:
    env.tv.active_hw = "HW99"
    await env.coordinator.async_refresh()
    assert env.player.source is None
    env.coordinator.data = dataclasses.replace(env.coordinator.data, volume=150)
    assert env.player.volume_level == 1.0


async def test_turn_off_masks_a_stale_awake_reading(env: Env) -> None:
    env.tv.sleep_delay = True  # the panel still reports Awake right after the key press
    await env.player.async_turn_off()
    assert "input keyevent 223" in env.tv.transport.commands
    assert env.coordinator.data.power is PowerState.STANDBY
    assert env.player.state == "off"
    assert env.coordinator.update_interval == SECONDS_120

    env.tv.settle()
    await env.coordinator.async_refresh()
    assert env.coordinator.data.power is PowerState.STANDBY
    assert env.coordinator._standby_hold_until == 0.0, "a real standby reading ends the hold"


async def test_turn_off_hold_expires_if_the_tv_stays_on(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    env.tv.sleep_delay = True
    await env.player.async_turn_off()
    later = coordinator_module._monotonic() + coordinator_module.POWER_OFF_GRACE + 1
    monkeypatch.setattr(coordinator_module, "_monotonic", lambda: later)
    await env.coordinator.async_refresh()
    assert env.coordinator.data.power is PowerState.ON
    assert env.coordinator.update_interval == SECONDS_30


async def test_turn_on_from_deep_standby_uses_wol_and_shows_waking(env: Env, fleet: Fleet) -> None:
    await go_deep_standby(env)
    seen: list[tuple[PowerState, str]] = []

    async def during_wol() -> None:
        await env.coordinator.async_refresh()  # e.g. the periodic poll fires meanwhile
        seen.append((env.coordinator.data.power, env.player.state))

    fleet.wol_hook = during_wol
    await env.player.async_turn_on()

    assert seen == [(PowerState.WAKING, "on")], "the UI must not fall back to off while waking"
    assert fleet.wol == [(MAC_1, "255.255.255.255")]
    assert env.coordinator.data.power is PowerState.ON
    assert env.player.state == "on"
    assert env.coordinator._waking is False


async def test_turn_on_from_standby_falls_back_to_wakeup_keyevent(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def lost_packet(*_args: Any) -> None:
        return None

    monkeypatch.setattr(client_module, "async_send_wol", lost_packet)
    env.tv.awake = False
    await env.coordinator.async_refresh()
    await env.player.async_turn_on()
    assert "input keyevent 224" in env.tv.transport.commands
    assert env.coordinator.data.power is PowerState.ON


async def test_turn_on_timeout_is_logged(env: Env, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.WARNING, logger=LOGGER)
    env.client.async_power_on = AsyncMock(return_value=False)
    await env.player.async_turn_on()
    assert "did not report an awake state" in caplog.text
    assert env.coordinator._waking is False


async def test_turn_on_error_resets_the_waking_flag(env: Env) -> None:
    env.client.async_power_on = AsyncMock(side_effect=TvUnreachableError("gone"))
    with pytest.raises(ha_stub.HomeAssistantError) as err:
        await env.player.async_turn_on()
    assert err.value.translation_key == "tv_unreachable"
    assert env.coordinator._waking is False


async def test_select_source_switches_input(env: Env) -> None:
    await env.player.async_select_source("Live TV")
    assert env.tv.active_hw == "HW2"
    assert env.coordinator.data.active_input == f"{TUNER}/HW2"
    assert env.player.source == "Live TV"

    await env.player.async_select_source("HDMI 1")
    assert env.tv.active_hw == "HW15"
    assert env.player.source == "HDMI 1"


async def test_select_source_rejects_unknown_names(env: Env) -> None:
    with pytest.raises(ha_stub.ServiceValidationError) as err:
        await env.player.async_select_source("Nope")
    assert err.value.translation_key == "unknown_source"
    assert err.value.translation_placeholders == {"source": "Nope"}


async def test_source_aliases_replace_default_names(hass: Any, fleet: Fleet) -> None:
    env = await load(
        hass,
        fleet,
        options={CONF_INPUT_ALIASES: {HDMI_1_ID: "Apple TV", HDMI_2_ID: "  ", "unknown/id": "X"}},
    )
    assert env.player.source_list == ["Apple TV", "HDMI 2", "HDMI 3", "HDMI 4", "Live TV"]
    assert env.player.source == "HDMI 2", "a blank alias keeps the default name"
    await env.player.async_select_source("Apple TV")
    assert env.tv.active_hw == "HW15"
    assert env.player.source == "Apple TV"
    assert env.select.options == env.player.source_list
    assert env.select.current_option == "Apple TV"
    with pytest.raises(ha_stub.ServiceValidationError):
        await env.player.async_select_source("HDMI 1")


async def test_volume_and_mute(env: Env) -> None:
    player = env.player
    await player.async_set_volume_level(0.35)
    assert env.tv.volume == 35
    assert player.volume_level == 0.35

    await player.async_mute_volume(True)
    assert env.tv.muted is True
    assert player.is_volume_muted is True
    await player.async_mute_volume(False)
    assert env.tv.muted is False
    assert player.is_volume_muted is False

    await player.async_volume_up()
    assert env.tv.volume == 36
    await player.async_volume_down()
    await player.async_volume_down()
    assert env.tv.volume == 34
    assert player.volume_level == 0.34


async def test_invalid_volume_becomes_a_home_assistant_error(env: Env) -> None:
    with pytest.raises(ha_stub.HomeAssistantError) as err:
        await env.coordinator.async_set_volume(500)
    assert err.value.translation_key == "command_failed"
    assert "between 0 and 100" in err.value.translation_placeholders["error"]


async def test_client_errors_become_home_assistant_errors(env: Env) -> None:
    env.client.async_select_input = AsyncMock(side_effect=TeleQontrolError("nope"))
    with pytest.raises(ha_stub.HomeAssistantError) as err:
        await env.player.async_select_source("HDMI 1")
    assert err.value.translation_key == "command_failed"
    assert err.value.translation_placeholders == {"error": "nope"}


# ----------------------------------------------------------------------- number


async def test_backlight_number(env: Env) -> None:
    number = env.backlight
    assert number.unique_id == "SN-TEST-0001_backlight"
    assert number.translation_key == "backlight"
    assert number.native_min_value == 0
    assert number.native_max_value == 100
    assert number.native_step == 1
    assert number.native_unit_of_measurement == "%"
    assert number.mode is NumberMode.SLIDER
    assert number.native_value == 50
    assert number.available is True

    await number.async_set_native_value(80.0)
    assert env.tv.backlight == 80
    assert number.native_value == 80
    assert env.coordinator.data.settings["backlight"] == 80


async def test_backlight_number_is_unavailable_in_standby(env: Env) -> None:
    env.tv.awake = False
    await env.coordinator.async_refresh()
    assert env.backlight.available is False
    assert env.backlight.native_value is None


async def test_backlight_write_fails_cleanly_when_the_tv_is_off(env: Env) -> None:
    await go_deep_standby(env)
    with pytest.raises(ha_stub.HomeAssistantError) as err:
        await env.backlight.async_set_native_value(10)
    assert err.value.translation_key == "tv_unreachable"


async def test_no_backlight_number_for_unknown_models(hass: Any, fleet: Fleet) -> None:
    env = await load(hass, fleet, **{CONF_CLIENT_TYPE: "SOME-OTHER-TV", CONF_HARDWARE: "other"})
    assert env.client.profile.profile_id == "generic_android_tv"
    assert env.entities("number") == []
    assert len(env.entities("media_player")) == 1
    assert len(env.entities("select")) == 1
    assert env.entities("sensor") == []
    assert env.entities("binary_sensor") == []
    assert env.entities("switch") == []
    assert len(env.entities("button")) == 2


# ----------------------------------------------------------------------- select


async def test_input_select(env: Env) -> None:
    select = env.select
    assert select.unique_id == "SN-TEST-0001_input_source"
    assert select.translation_key == "input_source"
    assert select.options == ["HDMI 1", "HDMI 2", "HDMI 3", "HDMI 4", "Live TV"]
    assert select.current_option == "HDMI 2"
    assert select.available is True

    await select.async_select_option("HDMI 3")
    assert env.tv.active_hw == "HW17"
    assert select.current_option == "HDMI 3"

    with pytest.raises(ha_stub.ServiceValidationError):
        await select.async_select_option("HDMI 9")


async def test_input_select_in_standby(env: Env) -> None:
    env.tv.awake = False
    await env.coordinator.async_refresh()
    assert env.select.available is False
    assert env.select.current_option is None


# ---------------------------------------------------------------------- buttons


async def test_wol_button_sends_the_magic_packet(env: Env, fleet: Fleet) -> None:
    button = env.wol_button
    assert button.unique_id == "SN-TEST-0001_wake_on_lan"
    assert button.translation_key == "wake_on_lan"
    assert button.entity_category is None
    await go_deep_standby(env)
    assert button.available is True, "the button is most useful while the TV is off"

    await button.async_press()
    assert fleet.wol == [(MAC_1, "255.255.255.255")]


async def test_wol_button_honours_the_broadcast_option(hass: Any, fleet: Fleet) -> None:
    env = await load(hass, fleet, options={CONF_BROADCAST_IP: BROADCAST})
    await env.wol_button.async_press()
    assert fleet.wol == [(MAC_1, BROADCAST)]


async def test_wol_button_without_known_mac_raises_a_clear_error(hass: Any, fleet: Fleet) -> None:
    env = await load(hass, fleet, tv_kwargs={"mac": ""}, mac=None)
    assert env.client.mac is None
    assert "connections" not in env.player.device_info
    with pytest.raises(ha_stub.HomeAssistantError) as err:
        await env.wol_button.async_press()
    assert err.value.translation_key == "no_mac"
    assert fleet.wol == []


@pytest.mark.parametrize("failure", [OSError("network down"), ValueError("bad address")])
async def test_wol_button_reports_send_failures(
    env: Env, monkeypatch: pytest.MonkeyPatch, failure: Exception
) -> None:
    async def failing(*_args: Any) -> None:
        raise failure

    monkeypatch.setattr(coordinator_module, "async_send_wol", failing)
    with pytest.raises(ha_stub.HomeAssistantError) as err:
        await env.wol_button.async_press()
    assert err.value.translation_key == "wol_failed"
    assert err.value.translation_placeholders == {"error": str(failure)}


async def test_refresh_button_polls_the_tv(env: Env) -> None:
    button = env.refresh_button
    assert button.unique_id == "SN-TEST-0001_refresh"
    assert button.translation_key == "refresh"
    assert button.entity_category is EntityCategory.DIAGNOSTIC
    env.tv.backlight = 33
    before = env.coordinator.refresh_count
    await button.async_press()
    assert env.coordinator.refresh_count == before + 1
    assert env.backlight.native_value == 33


# ------------------------------------------------------------------ coordinator


async def test_polling_interval_adapts_to_the_power_state(env: Env) -> None:
    coordinator = env.coordinator
    assert coordinator.update_interval == SECONDS_30
    env.tv.awake = False
    await coordinator.async_refresh()
    assert coordinator.update_interval == SECONDS_120
    await go_deep_standby(env)
    assert coordinator.update_interval == SECONDS_120
    env.tv.wake()
    await coordinator.async_refresh()
    assert coordinator.data.power is PowerState.ON
    assert coordinator.update_interval == SECONDS_30


async def test_configured_intervals_are_used_and_clamped(hass: Any, fleet: Fleet) -> None:
    env = await load(hass, fleet, options={CONF_SCAN_INTERVAL: 10, CONF_STANDBY_SCAN_INTERVAL: 60})
    assert env.coordinator.update_interval == timedelta(seconds=10)
    env.tv.awake = False
    await env.coordinator.async_refresh()
    assert env.coordinator.update_interval == timedelta(seconds=60)


@pytest.mark.parametrize(
    ("scan", "standby", "expected"),
    [(1, 9999, (5, 300)), ("abc", None, (30, 120)), (45, "90", (45, 90))],
)
async def test_interval_values_are_sanitized(
    hass: Any, fleet: Fleet, scan: Any, standby: Any, expected: tuple[int, int]
) -> None:
    options = {CONF_SCAN_INTERVAL: scan, CONF_STANDBY_SCAN_INTERVAL: standby}
    env = await load(hass, fleet, options=options)
    assert (env.coordinator.scan_interval, env.coordinator.standby_scan_interval) == expected


async def test_unreachable_tv_is_logged_only_once(
    env: Env, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO, logger=LOGGER)

    def messages(needle: str) -> list[str]:
        return [r.getMessage() for r in caplog.records if needle in r.getMessage()]

    env.tv.set_deep_standby()
    for _ in range(4):
        await env.coordinator.async_refresh()
        assert env.coordinator.data.power is PowerState.OFF
        assert env.coordinator.data.is_reachable is False
    assert len(messages("not reachable")) == 1
    assert not [r for r in caplog.records if r.levelno >= logging.WARNING]

    env.tv.wake()
    await env.coordinator.async_refresh()
    await env.coordinator.async_refresh()
    assert len(messages("reachable again")) == 1

    env.tv.set_deep_standby()
    await env.coordinator.async_refresh()
    assert len(messages("not reachable")) == 2


async def test_unreachable_error_from_the_client_is_handled_like_deep_standby(
    env: Env, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO, logger=LOGGER)
    env.client.async_poll_state = AsyncMock(side_effect=TvUnreachableError("down"))
    for _ in range(3):
        await env.coordinator.async_refresh()
    assert env.coordinator.last_update_success is True
    assert env.coordinator.data == TclTvState(power=PowerState.OFF, is_reachable=False)
    assert caplog.text.count("not reachable") == 1


async def test_rejected_adb_key_marks_the_update_as_failed(env: Env) -> None:
    env.client.async_poll_state = AsyncMock(side_effect=TvAuthError("denied"))
    await env.coordinator.async_refresh()
    assert env.coordinator.last_update_success is False
    assert isinstance(env.coordinator.last_exception, ha_stub.UpdateFailed)
    assert "ADB key" in str(env.coordinator.last_exception)
    assert env.player.available is False


async def test_other_protocol_errors_mark_the_update_as_failed(env: Env) -> None:
    env.client.async_poll_state = AsyncMock(side_effect=TeleQontrolError("garbled"))
    await env.coordinator.async_refresh()
    assert env.coordinator.last_update_success is False
    assert "garbled" in str(env.coordinator.last_exception)


async def test_optimistic_updates_need_existing_data(hass: Any, fleet: Fleet) -> None:
    fleet.add(HOST_1)
    entry = make_entry(HOST_1)
    client = TclTvClient(HOST_1, profile=TCL_MT9653_A14_PROFILE)
    identity = DeviceIdentity(None, None, None, None, None, None)
    coordinator = TeleQontrolCoordinator(hass, entry, client, identity)
    assert coordinator.data is None
    coordinator._optimistic(volume=1)
    assert coordinator.data is None

    await coordinator.async_set_backlight(70)  # polls afterwards, so data exists now
    assert coordinator.data.backlight == 70


async def test_input_label_map_falls_back_to_profile_inputs(hass: Any, fleet: Fleet) -> None:
    fleet.add(HOST_1)
    entry = make_entry(HOST_1, options={CONF_INPUT_ALIASES: {HDMI_1_ID: "Console"}})
    client = TclTvClient(HOST_1, profile=TCL_MT9653_A14_PROFILE)
    identity = DeviceIdentity(None, None, None, None, None, None, inputs=())
    coordinator = TeleQontrolCoordinator(hass, entry, client, identity)
    labels = coordinator.input_label_map()
    assert list(labels.values()) == ["Console", "HDMI 2", "HDMI 3", "HDMI 4", "Live TV"]


async def test_input_label_map_is_empty_without_any_inputs(hass: Any, fleet: Fleet) -> None:
    fleet.add(HOST_1)
    client = TclTvClient(HOST_1)
    identity = DeviceIdentity(None, None, None, None, None, None, inputs=())
    coordinator = TeleQontrolCoordinator(hass, make_entry(HOST_1), client, identity)
    assert coordinator.input_label_map() == {}


def test_get_option_prefers_options_over_data() -> None:
    entry = make_entry(options={CONF_SCAN_INTERVAL: 7}, **{CONF_STANDBY_SCAN_INTERVAL: 99})
    assert get_option(entry, CONF_SCAN_INTERVAL, 30) == 7
    assert get_option(entry, CONF_STANDBY_SCAN_INTERVAL, 120) == 99
    assert get_option(entry, "missing", "fallback") == "fallback"


# --------------------------------------------------------------------- ADB keys


def test_default_key_path_lives_in_ha_storage(hass: Any, tmp_path: Path) -> None:
    expected = tmp_path / "config" / ".storage" / "teleqontrol" / "adbkey"
    assert default_key_path(hass) == expected
    assert resolve_key_path(hass) == expected
    assert resolve_key_path(hass, {}) == expected
    assert resolve_key_path(hass, {CONF_ADB_KEY_PATH: ""}) == expected


def test_key_path_can_be_overridden_per_entry(hass: Any, tmp_path: Path) -> None:
    custom = tmp_path / "elsewhere" / "key"
    assert resolve_key_path(hass, {CONF_ADB_KEY_PATH: str(custom)}) == custom


async def test_key_pair_is_generated_once_and_protected(
    hass: Any, tmp_path: Path, keygen: KeygenRecorder
) -> None:
    path = Path(await async_ensure_adb_key(hass))
    assert path == tmp_path / "config" / ".storage" / "teleqontrol" / "adbkey"
    assert path.is_file()
    assert Path(f"{path}.pub").is_file()
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert hass.executor_jobs == ["ensure_key_pair"], "generation must not block the event loop"
    assert keygen.paths == [str(path)]

    path.write_text("existing-key", encoding="utf-8")
    assert await async_ensure_adb_key(hass) == str(path)
    assert await async_ensure_adb_key(hass, {}) == str(path)
    assert keygen.paths == [str(path)], "an existing key pair is reused, never regenerated"
    assert path.read_text(encoding="utf-8") == "existing-key"


async def test_incomplete_key_pair_is_regenerated(hass: Any, keygen: KeygenRecorder) -> None:
    path = Path(await async_ensure_adb_key(hass))
    Path(f"{path}.pub").unlink()
    await async_ensure_adb_key(hass)
    assert len(keygen.paths) == 2
    assert Path(f"{path}.pub").is_file()


async def test_custom_key_path_is_created_on_demand(
    hass: Any, tmp_path: Path, keygen: KeygenRecorder
) -> None:
    custom = tmp_path / "custom" / "dir" / "key"
    result = await async_ensure_adb_key(hass, {CONF_ADB_KEY_PATH: str(custom)})
    assert result == str(custom)
    assert custom.is_file()
    assert keygen.paths == [str(custom)]
    assert not default_key_path(hass).exists()


def test_ensure_key_pair_is_idempotent(tmp_path: Path, keygen: KeygenRecorder) -> None:
    private = tmp_path / "keys" / "adbkey"
    ensure_key_pair(private)
    ensure_key_pair(private)
    assert keygen.paths == [str(private)]


# ------------------------------------------------- profile driven picture entities


def find(env: Env, platform: str, key: str) -> Any:
    unique_id = f"SN-TEST-0001_{key}"
    return next(e for e in env.entities(platform) if e.unique_id == unique_id)


async def refresh(env: Env) -> None:
    await env.coordinator.async_refresh()


async def test_c7k_creates_all_profile_driven_entities(env: Env) -> None:
    def ids(platform: str) -> list[str]:
        return [e.unique_id.removeprefix("SN-TEST-0001_") for e in env.entities(platform)]

    assert ids("number") == ["backlight", "brightness", "contrast", "sharpness"]
    assert ids("select") == ["input_source", "picture_mode", "color_temperature", "motion_clarity"]
    assert ids("sensor") == ["hdr_mode", "vrr_refresh_rate"]
    assert ids("binary_sensor") == ["earc_status", "hdmi_signal"]
    assert ids("switch") == ["vrr_mode", "allm_mode"]
    # No duplicates: writable settings never remain as read-only diagnostics.
    assert "picture_mode" not in ids("sensor")
    assert not {"vrr_mode", "allm_mode"} & set(ids("binary_sensor"))
    # Read-only settings never become writable entities.
    assert not {"hdr_mode", "earc_status"} & set(ids("select") + ids("switch"))


@pytest.mark.parametrize(
    ("key", "initial"), [("brightness", 50), ("contrast", 100), ("sharpness", 10)]
)
async def test_picture_number_entities(env: Env, key: str, initial: int) -> None:
    number = find(env, "number", key)
    assert number.translation_key == key
    assert (number.native_min_value, number.native_max_value, number.native_step) == (0, 100, 1)
    assert number.native_unit_of_measurement is None
    assert number.mode is NumberMode.SLIDER
    assert number.available is True
    assert number.native_value == initial

    await number.async_set_native_value(70.4)
    assert env.tv.picture[key] == 70
    assert number.native_value == 70
    assert env.coordinator.data.settings[key] == 70
    assert env.coordinator.data.backlight == 50, "only the backlight setting mirrors .backlight"


async def test_picture_numbers_in_standby_and_without_value(env: Env) -> None:
    number = find(env, "number", "contrast")
    env.coordinator.data.settings.pop("contrast")
    assert number.native_value is None
    env.tv.awake = False
    await refresh(env)
    assert number.available is False
    assert number.native_value is None


async def test_setting_select_entities(env: Env) -> None:
    temperature = find(env, "select", "color_temperature")
    assert temperature.translation_key == "color_temperature"
    assert temperature.options == list(COLOR_TEMPERATURES.values())
    assert temperature.current_option == "standard"
    assert temperature.available is True

    await temperature.async_select_option("warm")
    assert env.tv.picture["color_temperature"] == 2
    assert temperature.current_option == "warm"

    clarity = find(env, "select", "motion_clarity")
    assert clarity.translation_key == "motion_clarity"
    assert clarity.options == list(MOTION_CLARITY_MODES.values())
    assert clarity.current_option == "off"
    await clarity.async_select_option("24p_film")
    assert env.tv.picture["motion_clarity"] == 5
    assert clarity.current_option == "24p_film"


async def test_setting_select_rejects_unknown_options(env: Env) -> None:
    temperature = find(env, "select", "color_temperature")
    with pytest.raises(ha_stub.ServiceValidationError) as err:
        await temperature.async_select_option("ultraviolet")
    assert err.value.translation_key == "unknown_option"
    assert env.tv.picture["color_temperature"] == 1


async def test_setting_select_unknown_values_and_standby(env: Env) -> None:
    temperature = find(env, "select", "color_temperature")
    env.tv.picture["color_temperature"] = 99  # not in the enum map
    await refresh(env)
    assert temperature.current_option is None
    env.coordinator.data.settings.pop("color_temperature")
    assert temperature.current_option is None
    env.tv.awake = False
    await refresh(env)
    assert temperature.available is False
    assert temperature.current_option is None


async def test_setting_select_write_fails_cleanly_when_the_tv_is_off(env: Env) -> None:
    await go_deep_standby(env)
    with pytest.raises(ha_stub.HomeAssistantError) as err:
        await find(env, "select", "motion_clarity").async_select_option("high")
    assert err.value.translation_key == "tv_unreachable"


async def test_hdr_mode_sensor(env: Env) -> None:
    sensor = find(env, "sensor", "hdr_mode")
    assert sensor.translation_key == "hdr_mode"
    assert sensor.device_class is SensorDeviceClass.ENUM
    assert sensor.entity_category is EntityCategory.DIAGNOSTIC
    assert sensor.options == list(HDR_MODES.values())
    assert sensor.native_value == "hdr10"

    env.tv.picture["hdr_mode"] = 5
    await refresh(env)
    assert sensor.native_value == "dolby_vision"
    env.tv.picture["hdr_mode"] = 42  # unknown ID: must not become an invalid enum state
    await refresh(env)
    assert sensor.native_value is None
    env.coordinator.data.settings.pop("hdr_mode")
    assert sensor.native_value is None


async def test_vrr_refresh_rate_sensor(env: Env) -> None:
    sensor = find(env, "sensor", "vrr_refresh_rate")
    assert sensor.translation_key == "vrr_refresh_rate"
    assert sensor.device_class is SensorDeviceClass.FREQUENCY
    assert sensor.entity_category is EntityCategory.DIAGNOSTIC
    assert sensor.native_unit_of_measurement == "Hz"
    assert sensor.state_class is SensorStateClass.MEASUREMENT
    assert sensor.suggested_display_precision == 0
    assert sensor.native_value == 120.0

    env.tv.vrr_refresh_rate = 60.0
    await refresh(env)
    assert sensor.native_value == 60.0


async def test_picture_mode_select(env: Env) -> None:
    select = find(env, "select", "picture_mode")
    assert select.translation_key == "picture_mode"
    assert select.options == list(PICTURE_MODES.values())
    assert select.available is True
    assert select.current_option == "game"

    await select.async_select_option("movie")
    assert env.tv.picture["picture_mode"] == 19
    assert "service call tcl_tv_display 26 i32 0 i32 19 i32 2 i32 2" in env.tv.transport.commands
    assert select.current_option == "movie"

    env.tv.picture["picture_mode"] = 29
    await refresh(env)
    assert select.current_option == "filmmaker"
    env.tv.picture["picture_mode"] = 3  # unmapped (SDR) ID
    await refresh(env)
    assert select.current_option is None
    env.coordinator.data.settings.pop("picture_mode")
    assert select.current_option is None


async def test_picture_mode_select_rejects_unknown_options(env: Env) -> None:
    with pytest.raises(ha_stub.ServiceValidationError) as err:
        await find(env, "select", "picture_mode").async_select_option("vivid")
    assert err.value.translation_key == "unknown_option"
    assert env.tv.picture["picture_mode"] == 21


async def test_diagnostic_sensors_are_empty_in_standby(env: Env) -> None:
    env.tv.awake = False
    await refresh(env)
    for key in ("hdr_mode", "vrr_refresh_rate"):
        assert find(env, "sensor", key).native_value is None
    assert find(env, "binary_sensor", "earc_status").is_on is None
    assert find(env, "select", "picture_mode").current_option is None
    for key in ("vrr_mode", "allm_mode"):
        assert find(env, "switch", key).is_on is None


async def test_vrr_refresh_rate_sensor_without_reading(env: Env) -> None:
    env.coordinator.async_set_updated_data(
        dataclasses.replace(env.coordinator.data, vrr_refresh_rate=None)
    )
    assert find(env, "sensor", "vrr_refresh_rate").native_value is None


@pytest.mark.parametrize(
    ("key", "translation_key", "initial"),
    [("earc_status", "earc", False)],
)
async def test_binary_sensors(env: Env, key: str, translation_key: str, initial: bool) -> None:
    sensor = find(env, "binary_sensor", key)
    assert sensor.translation_key == translation_key
    assert sensor.entity_category is EntityCategory.DIAGNOSTIC
    assert sensor.is_on is initial

    env.tv.picture[key] = int(not initial)
    await refresh(env)
    assert sensor.is_on is (not initial)
    env.coordinator.data.settings.pop(key)
    assert sensor.is_on is None


async def test_hdmi_signal_binary_sensor(env: Env) -> None:
    sensor = find(env, "binary_sensor", "hdmi_signal")
    assert sensor.translation_key == "hdmi_signal"
    assert sensor.device_class == ha_stub.BinarySensorDeviceClass.CONNECTIVITY
    assert sensor.is_on is True

    env.tv.input_signal = False
    await refresh(env)
    assert sensor.is_on is False

    env.tv.awake = False
    await refresh(env)
    assert sensor.is_on is None


@pytest.mark.parametrize(
    ("key", "translation_key", "setter_tx"),
    [
        ("vrr_mode", "vrr", 124),
        ("allm_mode", "allm", 126),
    ],
)
async def test_setting_switches(env: Env, key: str, translation_key: str, setter_tx: int) -> None:
    switch = find(env, "switch", key)
    assert switch.translation_key == translation_key
    assert switch.is_on is True

    await switch.async_turn_off()
    assert env.tv.picture[key] == 0
    assert f"service call tcl_tv_display {setter_tx} i32 0 i32 0 i32 2" in env.tv.transport.commands
    assert switch.is_on is False

    await switch.async_turn_on()
    assert env.tv.picture[key] == 1
    assert f"service call tcl_tv_display {setter_tx} i32 0 i32 1 i32 2" in env.tv.transport.commands
    assert switch.is_on is True

    env.tv.picture[key] = 0
    await refresh(env)
    assert switch.is_on is False
    env.coordinator.data.settings.pop(key)
    assert switch.is_on is None


async def test_switch_write_fails_cleanly_when_the_tv_is_off(env: Env) -> None:
    await go_deep_standby(env)
    with pytest.raises(ha_stub.HomeAssistantError) as err:
        await find(env, "switch", "vrr_mode").async_turn_off()
    assert err.value.translation_key == "tv_unreachable"


async def test_read_only_settings_are_never_written(env: Env) -> None:
    commands_before = len(env.tv.transport.commands)
    for key in ("hdr_mode", "earc_status"):
        with pytest.raises(ha_stub.HomeAssistantError) as err:
            await env.coordinator.async_set_setting(key, 1)
        assert err.value.translation_key == "command_failed"
    assert env.tv.transport.commands[commands_before:] == []


async def test_set_setting_updates_state_optimistically(env: Env, monkeypatch: Any) -> None:
    refreshes = AsyncMock()
    monkeypatch.setattr(env.coordinator, "async_request_refresh", refreshes)
    await env.coordinator.async_set_setting("sharpness", 33)
    assert env.coordinator.data.settings["sharpness"] == 33
    await env.coordinator.async_set_setting("backlight", 12)
    assert env.coordinator.data.backlight == 12
    assert env.coordinator.data.settings["backlight"] == 12
    assert refreshes.await_count == 2

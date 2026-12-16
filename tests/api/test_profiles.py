"""Tests for device profiles, the registry and the plain data models."""

from __future__ import annotations

import dataclasses

import pytest

from custom_components.teleqontrol.api import (
    GENERIC_ANDROID_TV_PROFILE,
    KNOWN_PROFILES,
    TCL_MT9653_A14_PROFILE,
    DeviceIdentity,
    DeviceProfile,
    InputSource,
    PowerState,
    SettingKind,
    SettingSpec,
    TclTvState,
    build_service_call,
    get_profile,
    resolve_profile,
)
from custom_components.teleqontrol.api.profiles.mt9653_a14 import (
    EN_APPLY_ALL_PICMODE,
    EN_APPLY_CURRENT,
    EN_PIC_MODE_FIELD_NORMAL,
    EN_TCL_ACT_EXEC,
    EN_TCL_ACT_EXEC_SAVE,
    EN_TCL_ACT_SAVE,
)

CLIENT_TYPE = "TCL-EU-MT9653-S1"

UNVERIFIED_TX = {
    "dynamic_contrast": (48, 47),
    "gamma_level": (52, 51),
    "led_motion_clarity": (85, 84),
    "local_dimming": (97, 96),
    "micro_dimming": (99, 98),
    "mix_dimming": (105, 104),
}
# Verified live, getter *and* setter (write-tested on a C7K): (getter TX, setter TX).
VERIFIED_WRITABLE_TX = {
    "picture_mode": (27, 26),
    "vrr_mode": (125, 124),
    "allm_mode": (127, 126),
}
# Verified live (getter) incl. the setter layout from ITvPqManager.
VERIFIED_PQ_NUMBERS = {
    "brightness": (30, 29),
    "contrast": (32, 31),
    "sharpness": (36, 35),
}
VERIFIED_PQ_ENUMS = {
    "color_temperature": (54, 53),
    "motion_clarity": (77, 76),
}
UNVERIFIED_HDMI_TX = {
    "night_mode": (10017, 10016),
    "bass_enhancer": (10019, 10018),
    "dialog_enhancer": (10023, 10022),
}
HDMI_TX = {**UNVERIFIED_HDMI_TX, "earc_status": (10001, None)}
VERIFIED_KEYS = {
    "backlight",
    "hdr_mode",
    "earc_status",
    *VERIFIED_WRITABLE_TX,
    *VERIFIED_PQ_NUMBERS,
    *VERIFIED_PQ_ENUMS,
}


# --------------------------------------------------------------- C7K profile


def test_verified_settings_are_exactly_the_live_verified_ones() -> None:
    verified = TCL_MT9653_A14_PROFILE.verified_settings()
    assert {spec.key for spec in verified} == VERIFIED_KEYS


def test_act_and_apply_type_constants() -> None:
    assert (EN_APPLY_CURRENT, EN_APPLY_ALL_PICMODE) == (0, 1)
    assert (EN_TCL_ACT_EXEC, EN_TCL_ACT_SAVE, EN_TCL_ACT_EXEC_SAVE) == (0, 1, 2)


def test_backlight_spec_matches_reference() -> None:
    spec = TCL_MT9653_A14_PROFILE.settings["backlight"]
    assert spec.service == "tcl_tv_display"
    assert (spec.getter_tx, spec.setter_tx) == (101, 100)
    assert spec.kind is SettingKind.NUMBER
    assert (spec.min_value, spec.max_value) == (0, 100)
    assert spec.setter_prefix_args == (0,)
    assert spec.setter_suffix_args == (EN_TCL_ACT_EXEC_SAVE,)
    assert spec.verified is True


@pytest.mark.parametrize(("key", "tx"), list(VERIFIED_PQ_NUMBERS.items()))
def test_verified_picture_numbers(key: str, tx: tuple[int, int]) -> None:
    spec = TCL_MT9653_A14_PROFILE.settings[key]
    assert spec.service == "tcl_tv_display"
    assert (spec.getter_tx, spec.setter_tx) == tx
    assert spec.kind is SettingKind.NUMBER
    assert (spec.min_value, spec.max_value) == (0, 100)
    assert spec.getter_args == (0,)
    assert spec.setter_prefix_args == (0, 0)
    assert spec.setter_suffix_args == (2,)
    assert spec.verified is True


@pytest.mark.parametrize(("key", "tx"), list(VERIFIED_PQ_ENUMS.items()))
def test_verified_picture_enums(key: str, tx: tuple[int, int]) -> None:
    spec = TCL_MT9653_A14_PROFILE.settings[key]
    assert (spec.getter_tx, spec.setter_tx) == tx
    assert spec.kind is SettingKind.ENUM
    assert spec.getter_args == (0,)
    assert spec.setter_prefix_args == (0, 0)
    assert spec.setter_suffix_args == (2,)
    assert spec.verified is True


def test_hdr_mode_is_verified_and_read_only() -> None:
    spec = TCL_MT9653_A14_PROFILE.settings["hdr_mode"]
    assert (spec.getter_tx, spec.setter_tx) == (172, None)
    assert spec.verified is True
    assert spec.enum_map == {
        0: "sdr",
        1: "hdr10",
        2: "hdr10_plus",
        3: "hlg",
        4: "hlg18",
        5: "dolby_vision",
        6: "hdr10_plus_premium",
        7: "unknown",
    }


def test_color_temperature_enum_map() -> None:
    spec = TCL_MT9653_A14_PROFILE.settings["color_temperature"]
    assert spec.enum_map == {
        0: "cool",
        1: "standard",
        2: "warm",
        3: "personal",
        4: "custom_1",
        5: "cool_1",
        6: "cool_2",
        7: "cool_3",
        8: "cool_4",
        9: "warm_1",
        10: "warm_2",
        11: "warm_3",
        12: "warm_4",
    }


def test_motion_clarity_enum_map() -> None:
    spec = TCL_MT9653_A14_PROFILE.settings["motion_clarity"]
    assert spec.enum_map == {
        0: "off",
        1: "low",
        2: "mid",
        3: "high",
        4: "custom",
        5: "24p_film",
    }


@pytest.mark.parametrize("key", ["dynamic_contrast", "led_motion_clarity"])
def test_getters_that_need_an_i32_argument(key: str) -> None:
    spec = TCL_MT9653_A14_PROFILE.settings[key]
    assert spec.getter_args == (0,)
    assert spec.verified is False


def test_partially_mapped_local_dimming_stays_unverified() -> None:
    assert TCL_MT9653_A14_PROFILE.settings["local_dimming"].verified is False


@pytest.mark.parametrize(("key", "tx"), list(VERIFIED_WRITABLE_TX.items()))
def test_live_verified_writable_settings(key: str, tx: tuple[int, int]) -> None:
    spec = TCL_MT9653_A14_PROFILE.settings[key]
    assert spec.service == "tcl_tv_display"
    assert (spec.getter_tx, spec.setter_tx) == tx
    assert spec.verified is True


def test_picture_mode_constants() -> None:
    assert EN_PIC_MODE_FIELD_NORMAL == 2


@pytest.mark.parametrize("key", ["vrr_mode", "allm_mode"])
def test_gaming_flags_are_writable_booleans(key: str) -> None:
    spec = TCL_MT9653_A14_PROFILE.settings[key]
    assert spec.kind is SettingKind.BOOL
    assert spec.getter_args == (0,)
    # ``service call tcl_tv_display 124|126 i32 0 i32 <0|1> i32 2`` (verified live).
    assert spec.setter_prefix_args == (0,)
    assert spec.setter_suffix_args == (EN_TCL_ACT_EXEC_SAVE,)


def test_picture_mode_enum_map_and_setter_are_verified_live() -> None:
    spec = TCL_MT9653_A14_PROFILE.settings["picture_mode"]
    assert (spec.getter_tx, spec.setter_tx) == (27, 26)
    # ``service call tcl_tv_display 26 i32 0 i32 <mode> i32 2 i32 2`` (verified live).
    assert spec.setter_prefix_args == (EN_APPLY_CURRENT,)
    assert spec.setter_suffix_args == (EN_PIC_MODE_FIELD_NORMAL, EN_TCL_ACT_EXEC_SAVE)
    assert spec.kind is SettingKind.ENUM
    # Getter values observed live on a C7K playing HDR10 content.
    assert spec.enum_map == {
        16: "standard",
        17: "dynamic",
        19: "movie",
        20: "sport",
        21: "game",
        24: "pc",
        26: "intelligent",
        27: "imax",
        29: "filmmaker",
    }
    assert spec.verified is True


def test_local_dimming_values_are_not_named_yet() -> None:
    spec = TCL_MT9653_A14_PROFILE.settings["local_dimming"]
    assert spec.enum_map == {}  # only 1 and 3 were observed; names are still unknown
    assert spec.verified is False


@pytest.mark.parametrize(("key", "tx"), list(UNVERIFIED_TX.items()))
def test_prepared_display_settings(key: str, tx: tuple[int, int]) -> None:
    spec = TCL_MT9653_A14_PROFILE.settings[key]
    assert spec.service == "tcl_tv_display"
    assert (spec.getter_tx, spec.setter_tx) == tx
    assert spec.verified is False


@pytest.mark.parametrize(("key", "tx"), list(HDMI_TX.items()))
def test_hdmi_settings(key: str, tx: tuple[int, int | None]) -> None:
    spec = TCL_MT9653_A14_PROFILE.settings[key]
    assert spec.service == "hdmi_control"
    assert (spec.getter_tx, spec.setter_tx) == tx
    # night_mode/bass_enhancer/dialog_enhancer return -1 without a CEC/eARC soundbar.
    assert spec.verified is (key == "earc_status")


def test_profile_contains_exactly_the_documented_settings() -> None:
    expected = {
        "backlight",
        "hdr_mode",
        *VERIFIED_WRITABLE_TX,
        *VERIFIED_PQ_NUMBERS,
        *VERIFIED_PQ_ENUMS,
        *UNVERIFIED_TX,
        *HDMI_TX,
    }
    assert set(TCL_MT9653_A14_PROFILE.settings) == expected


def test_poll_flags() -> None:
    assert TCL_MT9653_A14_PROFILE.poll_active_input is True
    assert TCL_MT9653_A14_PROFILE.poll_audio is True
    assert TCL_MT9653_A14_PROFILE.vrr_refresh_rate_tx == 147
    assert GENERIC_ANDROID_TV_PROFILE.poll_active_input is False
    assert GENERIC_ANDROID_TV_PROFILE.poll_audio is False
    assert GENERIC_ANDROID_TV_PROFILE.vrr_refresh_rate_tx is None


def test_state_defaults_for_media_fields() -> None:
    state = TclTvState(PowerState.ON, True)
    assert state.volume is None
    assert state.is_muted is None
    assert state.vrr_refresh_rate is None


def test_settings_are_keyed_by_their_own_key() -> None:
    for key, spec in TCL_MT9653_A14_PROFILE.settings.items():
        assert spec.key == key


def test_all_specs_build_valid_service_calls() -> None:
    for spec in TCL_MT9653_A14_PROFILE.settings.values():
        build_service_call(spec.service, spec.getter_tx, *spec.getter_args)
        if spec.setter_tx is not None:
            build_service_call(
                spec.service,
                spec.setter_tx,
                *spec.setter_prefix_args,
                0,
                *spec.setter_suffix_args,
            )


def test_default_inputs() -> None:
    inputs = TCL_MT9653_A14_PROFILE.default_inputs
    assert [i.label for i in inputs] == ["HDMI 1", "HDMI 2", "HDMI 3", "HDMI 4", "Live TV"]
    assert [i.input_id.rsplit("/", 1)[1] for i in inputs] == [
        "HW15",
        "HW16",
        "HW17",
        "HW18",
        "HW2",
    ]
    assert [i.is_tuner for i in inputs] == [False] * 4 + [True]
    assert inputs[0].input_id == "com.tcl.tvinput/.TvPassThroughService/HW15"
    assert inputs[4].input_id == "com.tcl.tvinput/.TunerInputService/HW2"


def test_power_keyevents() -> None:
    assert TCL_MT9653_A14_PROFILE.sleep_keyevent == 223
    assert TCL_MT9653_A14_PROFILE.wakeup_keyevent == 224


def test_profiles_are_immutable_and_hashable() -> None:
    with pytest.raises(dataclasses.FrozenInstanceError):
        TCL_MT9653_A14_PROFILE.name = "other"  # type: ignore[misc]
    with pytest.raises(dataclasses.FrozenInstanceError):
        TCL_MT9653_A14_PROFILE.settings["backlight"].verified = False  # type: ignore[misc]
    assert isinstance(hash(TCL_MT9653_A14_PROFILE), int)


def test_setting_spec_defaults() -> None:
    spec = SettingSpec("x", "svc", 1, None, SettingKind.BOOL)
    assert spec.min_value is None
    assert spec.max_value is None
    assert spec.getter_args == ()
    assert spec.enum_map == {}
    assert spec.verified is False


def test_setting_spec_enum_maps_are_not_shared() -> None:
    first = SettingSpec("a", "svc", 1, 2, SettingKind.ENUM)
    second = SettingSpec("b", "svc", 1, 2, SettingKind.ENUM)
    assert first.enum_map is not second.enum_map


# ------------------------------------------------------------ generic profile


def test_generic_profile_has_no_vendor_settings() -> None:
    assert GENERIC_ANDROID_TV_PROFILE.settings == {}
    assert GENERIC_ANDROID_TV_PROFILE.default_inputs == ()
    assert GENERIC_ANDROID_TV_PROFILE.verified_settings() == []
    assert GENERIC_ANDROID_TV_PROFILE.sleep_keyevent == 223
    assert GENERIC_ANDROID_TV_PROFILE.wakeup_keyevent == 224


def test_generic_profile_matches_nothing() -> None:
    assert not GENERIC_ANDROID_TV_PROFILE.matches(CLIENT_TYPE, "mt5896", "14")
    assert not GENERIC_ANDROID_TV_PROFILE.matches(None, None)


# ------------------------------------------------------------------- registry


def test_resolve_by_client_type() -> None:
    assert resolve_profile(CLIENT_TYPE, "mt5896", "14") is TCL_MT9653_A14_PROFILE


def test_resolve_is_case_insensitive_and_trims() -> None:
    assert resolve_profile(f" {CLIENT_TYPE.lower()} ", None, "14") is TCL_MT9653_A14_PROFILE


def test_resolve_accepts_dotted_android_version() -> None:
    assert resolve_profile(CLIENT_TYPE, None, "14.0.1") is TCL_MT9653_A14_PROFILE


def test_resolve_unknown_android_version_does_not_block() -> None:
    assert resolve_profile(CLIENT_TYPE, "mt5896", None) is TCL_MT9653_A14_PROFILE


def test_resolve_by_hardware_when_client_type_unknown() -> None:
    assert resolve_profile(None, "mt5896", "14") is TCL_MT9653_A14_PROFILE
    assert resolve_profile("", "MT5896", None) is TCL_MT9653_A14_PROFILE


def test_resolve_known_other_client_type_is_generic_even_with_same_hardware() -> None:
    assert resolve_profile("TCL-EU-OTHER", "mt5896", "14") is GENERIC_ANDROID_TV_PROFILE


def test_resolve_wrong_android_version_is_generic() -> None:
    assert resolve_profile(CLIENT_TYPE, "mt5896", "12") is GENERIC_ANDROID_TV_PROFILE


def test_resolve_unknown_hardware_is_generic() -> None:
    assert resolve_profile(None, "other", "14") is GENERIC_ANDROID_TV_PROFILE


def test_resolve_nothing_known_is_generic() -> None:
    assert resolve_profile(None, None, None) is GENERIC_ANDROID_TV_PROFILE


def test_get_profile() -> None:
    assert get_profile("tcl_mt9653_a14") is TCL_MT9653_A14_PROFILE
    assert get_profile("generic_android_tv") is GENERIC_ANDROID_TV_PROFILE
    assert get_profile("nope") is None


def test_known_profiles_have_unique_ids() -> None:
    ids = [p.profile_id for p in (*KNOWN_PROFILES, GENERIC_ANDROID_TV_PROFILE)]
    assert len(ids) == len(set(ids))


def test_custom_profile_without_android_restriction() -> None:
    profile = DeviceProfile("p", "P", ("X-1",), (), {}, ())
    assert profile.matches("x-1", None, "9")
    assert not profile.matches("x-2", None, "9")


# --------------------------------------------------------------------- models


def test_power_state_values() -> None:
    assert [s.value for s in PowerState] == ["on", "standby", "waking", "off"]
    assert PowerState("on") is PowerState.ON


def test_state_defaults_do_not_share_settings_dict() -> None:
    first = TclTvState(PowerState.ON, True)
    second = TclTvState(PowerState.OFF, False)
    assert first.settings == {}
    assert first.settings is not second.settings
    assert first.wakefulness is None
    assert first.backlight is None
    assert first.active_input is None


def test_models_are_frozen() -> None:
    with pytest.raises(dataclasses.FrozenInstanceError):
        TclTvState(PowerState.ON, True).power = PowerState.OFF  # type: ignore[misc]
    with pytest.raises(dataclasses.FrozenInstanceError):
        InputSource("id", "label").label = "x"  # type: ignore[misc]


def test_identity_defaults() -> None:
    identity = DeviceIdentity(None, None, None, None, None, None)
    assert identity.inputs == ()
    assert InputSource("id", "label").is_tuner is False

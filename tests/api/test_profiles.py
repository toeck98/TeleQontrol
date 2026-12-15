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

CLIENT_TYPE = "TCL-EU-MT9653-S1"

UNVERIFIED_TX = {
    "picture_mode": (27, 26),
    "brightness": (30, 29),
    "contrast": (32, 31),
    "sharpness": (36, 35),
    "dynamic_contrast": (48, 47),
    "gamma_level": (52, 51),
    "color_temperature": (54, 53),
    "motion_clarity": (77, 76),
    "led_motion_clarity": (85, 84),
    "local_dimming": (97, 96),
    "micro_dimming": (99, 98),
    "mix_dimming": (105, 104),
    "vrr_mode": (125, 124),
    "allm_mode": (127, 126),
    "hdr_mode": (172, 173),
}
HDMI_TX = {
    "night_mode": (10017, 10016),
    "bass_enhancer": (10019, 10018),
    "dialog_enhancer": (10023, 10022),
    "earc_status": (10001, None),
}


# --------------------------------------------------------------- C7K profile


def test_backlight_is_the_only_verified_setting() -> None:
    verified = TCL_MT9653_A14_PROFILE.verified_settings()
    assert [spec.key for spec in verified] == ["backlight"]


def test_backlight_spec_matches_reference() -> None:
    spec = TCL_MT9653_A14_PROFILE.settings["backlight"]
    assert spec.service == "tcl_tv_display"
    assert (spec.getter_tx, spec.setter_tx) == (101, 100)
    assert spec.kind is SettingKind.NUMBER
    assert (spec.min_value, spec.max_value) == (0, 100)
    assert spec.setter_prefix_args == (0,)
    assert spec.setter_suffix_args == (0,)
    assert spec.verified is True


@pytest.mark.parametrize(("key", "tx"), list(UNVERIFIED_TX.items()))
def test_prepared_display_settings(key: str, tx: tuple[int, int]) -> None:
    spec = TCL_MT9653_A14_PROFILE.settings[key]
    assert spec.service == "tcl_tv_display"
    assert (spec.getter_tx, spec.setter_tx) == tx
    assert spec.verified is False


@pytest.mark.parametrize(("key", "tx"), list(HDMI_TX.items()))
def test_prepared_hdmi_settings(key: str, tx: tuple[int, int | None]) -> None:
    spec = TCL_MT9653_A14_PROFILE.settings[key]
    assert spec.service == "hdmi_control"
    assert (spec.getter_tx, spec.setter_tx) == tx
    assert spec.verified is False


def test_profile_contains_exactly_the_documented_settings() -> None:
    expected = {"backlight", *UNVERIFIED_TX, *HDMI_TX}
    assert set(TCL_MT9653_A14_PROFILE.settings) == expected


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

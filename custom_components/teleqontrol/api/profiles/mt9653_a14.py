"""Profile for TCL TVs on the MediaTek MT9653 platform running Android 14 (e.g. C7K).

Source: ``docs/c7k-api-reference.md``. Only ``backlight`` has been verified live. All
other settings use transaction codes extracted from the framework JARs; their argument
layout is derived from the method signatures by analogy with ``setBacklight(I, I, I)``
(``prefix, value, suffix``) and MUST be verified before ``verified`` is set to True
(Phase 2). Until then writes are blocked by the client.
"""

from __future__ import annotations

from ..models import InputSource
from .base import DeviceProfile, SettingKind, SettingSpec

_DISPLAY = "tcl_tv_display"
_HDMI = "hdmi_control"
_PASSTHROUGH = "com.tcl.tvinput/.TvPassThroughService"
_TUNER = "com.tcl.tvinput/.TunerInputService"


def _display(
    key: str,
    getter_tx: int,
    setter_tx: int,
    kind: SettingKind,
    *,
    getter_args: tuple[int, ...] = (),
    setter_prefix_args: tuple[int, ...] = (),
    setter_suffix_args: tuple[int, ...] = (),
) -> SettingSpec:
    """Build an unverified ``tcl_tv_display`` setting."""
    return SettingSpec(
        key=key,
        service=_DISPLAY,
        getter_tx=getter_tx,
        setter_tx=setter_tx,
        kind=kind,
        getter_args=getter_args,
        setter_prefix_args=setter_prefix_args,
        setter_suffix_args=setter_suffix_args,
    )


def _hdmi(key: str, getter_tx: int, setter_tx: int | None, kind: SettingKind) -> SettingSpec:
    """Build an unverified ``hdmi_control`` setting (argument layout still unknown)."""
    return SettingSpec(
        key=key,
        service=_HDMI,
        getter_tx=getter_tx,
        setter_tx=setter_tx,
        kind=kind,
    )


_ENUM = SettingKind.ENUM
_NUMBER = SettingKind.NUMBER
_BOOL = SettingKind.BOOL

_SETTINGS: tuple[SettingSpec, ...] = (
    # Verified live: 20 -> 100 -> 20.
    SettingSpec(
        key="backlight",
        service=_DISPLAY,
        getter_tx=101,
        setter_tx=100,
        kind=_NUMBER,
        min_value=0,
        max_value=100,
        setter_prefix_args=(0,),
        setter_suffix_args=(0,),
        verified=True,
    ),
    # setX(I, I, I, I): prefix (0,), suffix (0, 0); getX(I) takes one argument.
    _display("picture_mode", 27, 26, _ENUM, setter_prefix_args=(0,), setter_suffix_args=(0, 0)),
    _display(
        "brightness",
        30,
        29,
        _NUMBER,
        getter_args=(0,),
        setter_prefix_args=(0,),
        setter_suffix_args=(0, 0),
    ),
    _display(
        "contrast",
        32,
        31,
        _NUMBER,
        getter_args=(0,),
        setter_prefix_args=(0,),
        setter_suffix_args=(0, 0),
    ),
    _display(
        "sharpness",
        36,
        35,
        _NUMBER,
        getter_args=(0,),
        setter_prefix_args=(0,),
        setter_suffix_args=(0, 0),
    ),
    # Signature unknown ("-" in the reference): no arguments assumed.
    _display("dynamic_contrast", 48, 47, _ENUM),
    # setX(I, I, I): prefix (0,), suffix (0,).
    _display("gamma_level", 52, 51, _ENUM, setter_prefix_args=(0,), setter_suffix_args=(0,)),
    _display(
        "color_temperature",
        54,
        53,
        _ENUM,
        getter_args=(0,),
        setter_prefix_args=(0,),
        setter_suffix_args=(0, 0),
    ),
    _display(
        "motion_clarity",
        77,
        76,
        _ENUM,
        getter_args=(0,),
        setter_prefix_args=(0,),
        setter_suffix_args=(0, 0),
    ),
    _display("led_motion_clarity", 85, 84, _ENUM),
    _display("local_dimming", 97, 96, _ENUM, setter_prefix_args=(0,), setter_suffix_args=(0,)),
    _display("micro_dimming", 99, 98, _ENUM),
    _display("mix_dimming", 105, 104, _ENUM),
    _display(
        "vrr_mode",
        125,
        124,
        _ENUM,
        getter_args=(0,),
        setter_prefix_args=(0,),
        setter_suffix_args=(0,),
    ),
    _display(
        "allm_mode",
        127,
        126,
        _BOOL,
        getter_args=(0,),
        setter_prefix_args=(0,),
        setter_suffix_args=(0,),
    ),
    # The reference lists getter 172 and setter 173 for HDR mode (as extracted).
    _display("hdr_mode", 172, 173, _ENUM),
    _hdmi("night_mode", 10017, 10016, _BOOL),
    _hdmi("bass_enhancer", 10019, 10018, _ENUM),
    _hdmi("dialog_enhancer", 10023, 10022, _ENUM),
    # Read-only: there is no setter for the eARC status.
    _hdmi("earc_status", 10001, None, _ENUM),
)

TCL_MT9653_A14_PROFILE = DeviceProfile(
    profile_id="tcl_mt9653_a14",
    name="TCL MT9653 (Android 14, e.g. C7K)",
    match_client_types=("TCL-EU-MT9653-S1",),
    match_hardware=("mt5896",),
    settings={spec.key: spec for spec in _SETTINGS},
    default_inputs=(
        InputSource(f"{_PASSTHROUGH}/HW15", "HDMI 1"),
        InputSource(f"{_PASSTHROUGH}/HW16", "HDMI 2"),
        InputSource(f"{_PASSTHROUGH}/HW17", "HDMI 3"),
        InputSource(f"{_PASSTHROUGH}/HW18", "HDMI 4"),
        InputSource(f"{_TUNER}/HW2", "Live TV", is_tuner=True),
    ),
    match_android_versions=("14",),
)

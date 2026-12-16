"""Profile for TCL TVs on the MediaTek MT9653 platform running Android 14 (e.g. C7K).

Source: ``docs/c7k-api-reference.md``. Settings with ``verified=True`` were confirmed
live on a C7K (getter and, where a setter exists, the argument layout taken from the
``ITvPqManager`` signatures). Everything else uses transaction codes extracted from the
framework JARs; its argument layout is derived by analogy and MUST be verified before
``verified`` is set to True. Until then writes are blocked by the client.

Setter layout of the verified picture settings: ``prefix (EN_APPLY_CURRENT, 0)``,
``value``, ``suffix (EN_TCL_ACT_EXEC_SAVE,)``. ``EnTclActType`` 2 (``EXEC_SAVE``)
applies the value immediately *and* persists it.
"""

from __future__ import annotations

from ..models import InputSource
from .base import DeviceProfile, SettingKind, SettingSpec

_DISPLAY = "tcl_tv_display"
_HDMI = "hdmi_control"
_PASSTHROUGH = "com.tcl.tvinput/.TvPassThroughService"
_TUNER = "com.tcl.tvinput/.TunerInputService"

# EnApplyType (verified from the com.tcl.tv.display.jar <clinit>).
EN_APPLY_CURRENT = 0
EN_APPLY_ALL_PICMODE = 1

# EnTclActType (verified from the com.tcl.tv.display.jar <clinit>).
EN_TCL_ACT_EXEC = 0
EN_TCL_ACT_SAVE = 1
EN_TCL_ACT_EXEC_SAVE = 2  # apply immediately and persist

# EnPicModeField (second-to-last argument of ``setPictureMode``). ``2`` (NORMAL) was
# verified live on a C7K (19 -> 19, 21 -> 21).
EN_PIC_MODE_FIELD_NORMAL = 2

_PQ_PREFIX = (EN_APPLY_CURRENT, 0)
_PQ_SUFFIX = (EN_TCL_ACT_EXEC_SAVE,)

HDR_MODES: dict[int, str] = {
    0: "sdr",
    1: "hdr10",
    2: "hdr10_plus",
    3: "hlg",
    4: "hlg18",
    5: "dolby_vision",
    6: "hdr10_plus_premium",
    7: "unknown",
}
PICTURE_MODES: dict[int, str] = {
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
COLOR_TEMPERATURES: dict[int, str] = {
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
MOTION_CLARITY_MODES: dict[int, str] = {
    0: "off",
    1: "low",
    2: "mid",
    3: "high",
    4: "custom",
    5: "24p_film",
}


def _display(
    key: str,
    getter_tx: int,
    setter_tx: int | None,
    kind: SettingKind,
    *,
    getter_args: tuple[int, ...] = (),
    setter_prefix_args: tuple[int, ...] = (),
    setter_suffix_args: tuple[int, ...] = (),
    min_value: int | None = None,
    max_value: int | None = None,
    enum_map: dict[int, str] | None = None,
    verified: bool = False,
) -> SettingSpec:
    """Build a ``tcl_tv_display`` setting (unverified unless stated otherwise)."""
    return SettingSpec(
        key=key,
        service=_DISPLAY,
        getter_tx=getter_tx,
        setter_tx=setter_tx,
        kind=kind,
        min_value=min_value,
        max_value=max_value,
        getter_args=getter_args,
        setter_prefix_args=setter_prefix_args,
        setter_suffix_args=setter_suffix_args,
        enum_map=enum_map or {},
        verified=verified,
    )


def _hdmi(
    key: str,
    getter_tx: int,
    setter_tx: int | None,
    kind: SettingKind,
    *,
    verified: bool = False,
) -> SettingSpec:
    """Build an ``hdmi_control`` setting (setter argument layout still unknown)."""
    return SettingSpec(
        key=key,
        service=_HDMI,
        getter_tx=getter_tx,
        setter_tx=setter_tx,
        kind=kind,
        verified=verified,
    )


def _pq_number(key: str, getter_tx: int, setter_tx: int) -> SettingSpec:
    """Verified 0..100 picture setting ``getX(I)`` / ``setX(I, I, I, I)``."""
    return _display(
        key,
        getter_tx,
        setter_tx,
        _NUMBER,
        getter_args=(0,),
        setter_prefix_args=_PQ_PREFIX,
        setter_suffix_args=_PQ_SUFFIX,
        min_value=0,
        max_value=100,
        verified=True,
    )


def _pq_enum(key: str, getter_tx: int, setter_tx: int, enum_map: dict[int, str]) -> SettingSpec:
    """Verified enum picture setting ``getX(I)`` / ``setX(I, I, I, I)``."""
    return _display(
        key,
        getter_tx,
        setter_tx,
        _ENUM,
        getter_args=(0,),
        setter_prefix_args=_PQ_PREFIX,
        setter_suffix_args=_PQ_SUFFIX,
        enum_map=enum_map,
        verified=True,
    )


_ENUM = SettingKind.ENUM
_NUMBER = SettingKind.NUMBER
_BOOL = SettingKind.BOOL

_SETTINGS: tuple[SettingSpec, ...] = (
    # Verified live: 20 -> 100 -> 20 (suffix 2 = EXEC_SAVE: apply and persist).
    _display(
        "backlight",
        101,
        100,
        _NUMBER,
        setter_prefix_args=(EN_APPLY_CURRENT,),
        setter_suffix_args=_PQ_SUFFIX,
        min_value=0,
        max_value=100,
        verified=True,
    ),
    # Getter and enum map verified live on a C7K (HDR10 content, 9 IDs). Setter verified
    # live: ``service call tcl_tv_display 26 i32 0 i32 <mode> i32 2 i32 2`` (19 -> 19,
    # 21 -> 21): prefix EN_APPLY_CURRENT, value, suffix (EN_PIC_MODE_FIELD_NORMAL, EXEC_SAVE).
    _display(
        "picture_mode",
        27,
        26,
        _ENUM,
        setter_prefix_args=(EN_APPLY_CURRENT,),
        setter_suffix_args=(EN_PIC_MODE_FIELD_NORMAL, EN_TCL_ACT_EXEC_SAVE),
        enum_map=PICTURE_MODES,
        verified=True,
    ),
    # Getters verified live: 50, 100, 10.
    _pq_number("brightness", 30, 29),
    _pq_number("contrast", 32, 31),
    _pq_number("sharpness", 36, 35),
    # Getter verified live (needs i32 0, otherwise an empty parcel); setter unknown.
    _display("dynamic_contrast", 48, 47, _ENUM, getter_args=(0,)),
    _display("gamma_level", 52, 51, _ENUM, setter_prefix_args=(0,), setter_suffix_args=(0,)),
    _pq_enum("color_temperature", 54, 53, COLOR_TEMPERATURES),
    _pq_enum("motion_clarity", 77, 76, MOTION_CLARITY_MODES),
    # Getter verified live (needs i32 0); setter unknown.
    _display("led_motion_clarity", 85, 84, _ENUM, getter_args=(0,)),
    # Getter verified live: observed 1 (Game/PC) and 3 (Movie/Filmmaker/Standard); the
    # value names are not mapped yet, so there is no enum map.
    _display("local_dimming", 97, 96, _ENUM, setter_prefix_args=(0,), setter_suffix_args=(0,)),
    _display("micro_dimming", 99, 98, _ENUM),
    _display("mix_dimming", 105, 104, _ENUM),
    # Booleans: getters verified live while toggling GameMode (1 and 0); setters verified
    # live as well: ``service call tcl_tv_display 124|126 i32 0 i32 <0|1> i32 2`` (1 -> 0 -> 1).
    _display(
        "vrr_mode",
        125,
        124,
        _BOOL,
        getter_args=(0,),
        setter_prefix_args=(0,),
        setter_suffix_args=(EN_TCL_ACT_EXEC_SAVE,),
        verified=True,
    ),
    _display(
        "allm_mode",
        127,
        126,
        _BOOL,
        getter_args=(0,),
        setter_prefix_args=(0,),
        setter_suffix_args=(EN_TCL_ACT_EXEC_SAVE,),
        verified=True,
    ),
    # Read-only: getHdrMode is TX 172 and there is no usable setter (TX 173 was a
    # mis-extraction).
    _display("hdr_mode", 172, None, _ENUM, enum_map=HDR_MODES, verified=True),
    # The three audio settings below return -1 while no CEC/eARC soundbar is connected,
    # hence they stay unverified.
    _hdmi("night_mode", 10017, 10016, _BOOL),
    _hdmi("bass_enhancer", 10019, 10018, _ENUM),
    _hdmi("dialog_enhancer", 10023, 10022, _ENUM),
    # Read-only: there is no setter for the eARC status. Verified live: 0.
    _hdmi("earc_status", 10001, None, _ENUM, verified=True),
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
    poll_active_input=True,
    poll_audio=True,
    # getVrrRefreshRate() -> F
    vrr_refresh_rate_tx=147,
)

"""Tests for Binder parcel parsing and ``service call`` command building."""

from __future__ import annotations

import pytest

from custom_components.teleqontrol.api import (
    BinderTransactionError,
    build_service_call,
    parse_parcel_bool,
    parse_parcel_float32,
    parse_parcel_int32,
    parse_parcel_words,
)

SINGLE_LINE = "Result: Parcel(00000000 00000014   '........')\n"
MULTI_LINE = """\
Result: Parcel(
  0x00000000: 00000000 00000001 00000002 00000003 '................'
  0x00000010: 00000004 00000005                   '........        ')
"""


def test_parse_words_single_line() -> None:
    assert parse_parcel_words(SINGLE_LINE) == [0, 0x14]


def test_parse_words_multi_line() -> None:
    assert parse_parcel_words(MULTI_LINE) == [0, 1, 2, 3, 4, 5]


def test_parse_words_ignores_ascii_column() -> None:
    output = "Result: Parcel(00000000 00000001   'deadbeef.)(\\'.')"
    assert parse_parcel_words(output) == [0, 1]


def test_parse_words_without_ascii_column() -> None:
    assert parse_parcel_words("Result: Parcel(00000000 0000002a)") == [0, 0x2A]


def test_parse_words_uppercase_hex() -> None:
    assert parse_parcel_words("Result: Parcel(00000000 FFFFFFFE)") == [0, 0xFFFFFFFE]


def test_parse_words_null_parcel_is_empty() -> None:
    assert parse_parcel_words("Result: Parcel(NULL PARCEL)") == []


def test_parse_words_without_parcel_raises() -> None:
    with pytest.raises(BinderTransactionError, match="no parcel"):
        parse_parcel_words("Service tcl_tv_display does not exist")


def test_int32_positive() -> None:
    assert parse_parcel_int32(SINGLE_LINE) == 20


@pytest.mark.parametrize(
    ("word", "expected"),
    [
        ("ffffffff", -1),
        ("80000000", -(2**31)),
        ("7fffffff", 2**31 - 1),
        ("00000000", 0),
    ],
)
def test_int32_is_signed(word: str, expected: int) -> None:
    assert parse_parcel_int32(f"Result: Parcel(00000000 {word}   '........')") == expected


@pytest.mark.parametrize(
    ("word", "expected"),
    [
        ("42f00000", 120.0),
        ("42700000", 60.0),
        ("00000000", 0.0),
        ("bf800000", -1.0),
        ("3fc00000", 1.5),
    ],
)
def test_float32(word: str, expected: float) -> None:
    assert parse_parcel_float32(f"Result: Parcel(00000000 {word}   'B.......')") == expected


def test_float32_exception_header_raises() -> None:
    with pytest.raises(BinderTransactionError, match="exception"):
        parse_parcel_float32("Result: Parcel(fffffffc 42f00000)")


def test_float32_empty_and_missing_value_raise() -> None:
    with pytest.raises(BinderTransactionError, match="empty"):
        parse_parcel_float32("Result: Parcel()")
    with pytest.raises(BinderTransactionError, match="no return value"):
        parse_parcel_float32("Result: Parcel(00000000)")


def test_int32_exception_header_raises() -> None:
    with pytest.raises(BinderTransactionError, match="binder exception 0xffffffff"):
        parse_parcel_int32("Result: Parcel(ffffffff 00000000)")


def test_int32_empty_parcel_raises() -> None:
    with pytest.raises(BinderTransactionError, match="empty parcel"):
        parse_parcel_int32("Result: Parcel(NULL PARCEL)")


def test_int32_missing_return_value_raises() -> None:
    with pytest.raises(BinderTransactionError, match="no return value"):
        parse_parcel_int32("Result: Parcel(00000000)")


@pytest.mark.parametrize(("word", "expected"), [("00000001", True), ("00000000", False)])
def test_bool(word: str, expected: bool) -> None:
    assert parse_parcel_bool(f"Result: Parcel(00000000 {word}   '........')") is expected


def test_bool_any_nonzero_is_true() -> None:
    assert parse_parcel_bool("Result: Parcel(00000000 00000002)") is True


def test_bool_exception_header_raises() -> None:
    with pytest.raises(BinderTransactionError):
        parse_parcel_bool("Result: Parcel(fffffffc 00000001)")


def test_build_call_without_args() -> None:
    assert build_service_call("tcl_tv_display", 101) == "service call tcl_tv_display 101"


def test_build_call_with_args() -> None:
    command = build_service_call("tcl_tv_display", 100, 0, 55, 0)
    assert command == "service call tcl_tv_display 100 i32 0 i32 55 i32 0"


def test_build_call_negative_arg() -> None:
    command = build_service_call("hdmi_control", 10016, -1)
    assert command == "service call hdmi_control 10016 i32 -1"


def test_build_call_slash_service_name() -> None:
    service = "vendor.tcl.audio.ITclAudio/default"
    assert build_service_call(service, 1) == f"service call {service} 1"


@pytest.mark.parametrize(
    "service",
    [
        "",
        "a;reboot",
        "a b",
        "a\n",
        "$(id)",
        "`id`",
        "a|b",
        "a&b",
        "a>b",
        "-x",
        "café",
    ],
)
def test_build_call_rejects_unsafe_service(service: str) -> None:
    with pytest.raises(ValueError, match="invalid service name"):
        build_service_call(service, 1)


@pytest.mark.parametrize("tx_code", [0, -1, True, "1", 1.5])
def test_build_call_rejects_bad_tx(tx_code: object) -> None:
    with pytest.raises(ValueError, match="transaction code"):
        build_service_call("tcl_tv_display", tx_code)  # type: ignore[arg-type]


@pytest.mark.parametrize("arg", ["1; reboot", 1.5, True, None])
def test_build_call_rejects_non_int_args(arg: object) -> None:
    with pytest.raises(ValueError, match="invalid i32 argument"):
        build_service_call("tcl_tv_display", 1, arg)  # type: ignore[arg-type]


@pytest.mark.parametrize("arg", [2**31, -(2**31) - 1])
def test_build_call_rejects_out_of_range_args(arg: int) -> None:
    with pytest.raises(ValueError, match="out of range"):
        build_service_call("tcl_tv_display", 1, arg)

"""Tests for the read-only probe CLI (``scripts/c7k_probe.py``)."""

from __future__ import annotations

import importlib.util
import sys
from collections.abc import Callable
from pathlib import Path
from types import ModuleType

import pytest

from custom_components.teleqontrol.api import (
    GENERIC_ANDROID_TV_PROFILE,
    TCL_MT9653_A14_PROFILE,
    DeviceProfile,
    TclTvClient,
)
from tests.api.fakes import FakeTransport

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "c7k_probe.py"
HOST = "192.0.2.10"
MAC = "02:00:00:00:00:01"  # secrets-ok
IDENTIFY_OUTPUT = (
    "@@TQ:serial@@\nSN-TEST-1\n"
    "@@TQ:release@@\n14\n"
    "@@TQ:hardware@@\nmt5896\n"
    "@@TQ:client_type@@\nTCL-EU-MT9653-S1\n"
    f"@@TQ:eth0@@\n2: eth0: <UP,LOWER_UP> state UP\n    link/ether {MAC} brd ff:ff:ff:ff:ff:ff\n"
    "@@TQ:inputs@@\nTvInputInfo{id=com.tcl.tvinput/.TvPassThroughService/HW15}\n"
)


def load_probe() -> ModuleType:
    spec = importlib.util.spec_from_file_location("c7k_probe_under_test", SCRIPT)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


probe = load_probe()


def parcel(value: int) -> str:
    return f"Result: Parcel(00000000 {value & 0xFFFFFFFF:08x}   '........')"


def tv(values: dict[int, int], *, identify: str = "") -> FakeTransport:
    """A transport answering getter calls from ``values`` (keyed by transaction code)."""

    def handler(command: str) -> str:
        if command.startswith("service call"):
            return parcel(values.get(int(command.split()[3]), 0))
        return identify

    return FakeTransport(handler)


def client_for(
    transport: FakeTransport, profile: DeviceProfile | None = TCL_MT9653_A14_PROFILE
) -> TclTvClient:
    return TclTvClient(HOST, transport=transport, profile=profile)


# ------------------------------------------------------------------- helpers


def test_decode_reading_success() -> None:
    spec = TCL_MT9653_A14_PROFILE.settings["backlight"]
    reading = probe.decode_reading(spec, parcel(20))
    assert reading.key == "backlight"
    assert (reading.service, reading.tx, reading.verified) == ("tcl_tv_display", 101, True)
    assert reading.words == (0, 20)
    assert reading.value == 20
    assert reading.raw == "00000000 00000014"
    assert reading.decoded == "20"


def test_decode_reading_keeps_words_on_binder_exception() -> None:
    spec = TCL_MT9653_A14_PROFILE.settings["backlight"]
    reading = probe.decode_reading(spec, "Result: Parcel(ffffffff 00000000)")
    assert reading.words == (0xFFFFFFFF, 0)
    assert reading.value is None
    assert reading.raw.startswith("ERR: binder exception 0xffffffff")
    assert reading.decoded == "-"


def test_decode_reading_without_parcel() -> None:
    spec = TCL_MT9653_A14_PROFILE.settings["backlight"]
    reading = probe.decode_reading(spec, "Service tcl_tv_display does not exist")
    assert reading.words is None
    assert reading.raw.startswith("ERR: no parcel")


def test_diff_readings_reports_only_changed_getters() -> None:
    backlight = TCL_MT9653_A14_PROFILE.settings["backlight"]
    contrast = TCL_MT9653_A14_PROFILE.settings["contrast"]
    before = {
        "backlight": probe.decode_reading(backlight, parcel(20)),
        "contrast": probe.decode_reading(contrast, parcel(50)),
    }
    after = {
        "backlight": probe.decode_reading(backlight, parcel(30)),
        "contrast": probe.decode_reading(contrast, parcel(50)),
        "new_key": probe.decode_reading(contrast, parcel(1)),
    }
    changes = probe.diff_readings(before, after)
    assert [(key, old.value, new.value) for key, old, new in changes] == [("backlight", 20, 30)]
    assert probe.diff_readings(before, before) == []


def test_format_diff() -> None:
    backlight = TCL_MT9653_A14_PROFILE.settings["backlight"]
    old = probe.decode_reading(backlight, parcel(20))
    new = probe.decode_reading(backlight, parcel(30))
    assert probe.format_diff([]) == "No getter changed."
    text = probe.format_diff([("backlight", old, new)])
    assert text.startswith("backlight: 20 -> 30")
    assert "00000000 00000014 -> 00000000 0000001e" in text


def test_format_table_aligns_columns() -> None:
    backlight = TCL_MT9653_A14_PROFILE.settings["backlight"]
    local_dimming = TCL_MT9653_A14_PROFILE.settings["local_dimming"]
    readings = [
        probe.decode_reading(backlight, parcel(20)),
        probe.decode_reading(local_dimming, "garbage"),
    ]
    lines = probe.format_table(readings).splitlines()
    assert len(lines) == 4
    assert lines[0].split() == ["SETTING", "SERVICE", "TX", "VERIFIED", "RAW", "PARCEL", "INT32"]
    assert set(lines[1].replace(" ", "")) == {"-"}
    assert lines[2].split()[:4] == ["backlight", "tcl_tv_display", "101", "yes"]
    assert lines[3].split()[:4] == ["local_dimming", "tcl_tv_display", "97", "no"]
    assert lines[3].rstrip() == lines[3]
    assert lines[0].index("TX") == lines[2].index("101")


# ------------------------------------------------------------------ commands


async def test_snapshot_command_prints_all_getters(capsys: pytest.CaptureFixture[str]) -> None:
    transport = tv({101: 20, 127: 1})
    assert await probe.cmd_snapshot(client_for(transport)) == 0
    out = capsys.readouterr().out
    lines = out.splitlines()
    assert len(lines) == len(TCL_MT9653_A14_PROFILE.settings) + 2
    backlight_row = next(line for line in lines if line.startswith("backlight"))
    assert "00000014" in backlight_row
    assert backlight_row.split()[-1] == "20"
    allm_row = next(line for line in lines if line.startswith("allm_mode"))
    assert allm_row.split()[-1] == "1"


async def test_snapshot_never_writes(capsys: pytest.CaptureFixture[str]) -> None:
    transport = tv({})
    await probe.cmd_snapshot(client_for(transport))
    capsys.readouterr()
    setter_txs = {
        str(spec.setter_tx)
        for spec in TCL_MT9653_A14_PROFILE.settings.values()
        if spec.setter_tx is not None
    }
    getter_txs = {str(spec.getter_tx) for spec in TCL_MT9653_A14_PROFILE.settings.values()}
    used = {command.split()[3] for command in transport.commands if "service call" in command}
    assert used <= getter_txs
    assert not (used & (setter_txs - getter_txs))


async def test_snapshot_with_generic_profile(capsys: pytest.CaptureFixture[str]) -> None:
    assert await probe.cmd_snapshot(client_for(tv({}), GENERIC_ANDROID_TV_PROFILE)) == 0
    assert "defines no getters" in capsys.readouterr().out


async def test_diff_command_prints_only_changed_getters(
    capsys: pytest.CaptureFixture[str],
) -> None:
    values = {101: 20, 127: 1}
    transport = tv(values)

    async def user_changes_backlight() -> None:
        values[101] = 30

    assert await probe.cmd_diff(client_for(transport), user_changes_backlight) == 0
    out = capsys.readouterr().out.strip()
    assert out.splitlines() == [
        "backlight: 20 -> 30   (raw: 00000000 00000014 -> 00000000 0000001e)"
    ]


async def test_diff_command_without_changes(capsys: pytest.CaptureFixture[str]) -> None:
    async def nothing() -> None:
        return None

    assert await probe.cmd_diff(client_for(tv({})), nothing) == 0
    assert capsys.readouterr().out.strip() == "No getter changed."


async def test_diff_command_with_generic_profile(capsys: pytest.CaptureFixture[str]) -> None:
    async def fail() -> None:
        raise AssertionError("must not wait for input")

    client = client_for(tv({}), GENERIC_ANDROID_TV_PROFILE)
    assert await probe.cmd_diff(client, fail) == 0
    assert "nothing to compare" in capsys.readouterr().out


async def test_identify_command(capsys: pytest.CaptureFixture[str]) -> None:
    client = client_for(tv({}, identify=IDENTIFY_OUTPUT), profile=None)
    assert await probe.cmd_identify(client) == 0
    out = capsys.readouterr().out
    assert "TCL-EU-MT9653-S1" in out
    assert "SN-TEST-1" in out
    assert MAC in out
    assert "tcl_mt9653_a14" in out
    assert "11 verified" in out
    assert "com.tcl.tvinput/.TvPassThroughService/HW15" in out
    assert "HDMI 1" in out


async def test_identify_command_without_inputs(capsys: pytest.CaptureFixture[str]) -> None:
    client = client_for(tv({}, identify="@@TQ:hardware@@\nother\n"), profile=None)
    assert await probe.cmd_identify(client) == 0
    out = capsys.readouterr().out
    assert "generic_android_tv" in out
    assert "(none found)" in out


# ------------------------------------------------------------------------ CLI


def test_parser_defaults_and_subcommands() -> None:
    args = probe.build_parser().parse_args(["--host", HOST, "snapshot"])
    assert (args.host, args.port, args.command) == (HOST, 5555, "snapshot")
    assert args.adb_key == probe.DEFAULT_ADB_KEY


def test_parser_accepts_overrides() -> None:
    argv = ["--host", HOST, "--port", "5556", "--adb-key", "key", "identify"]
    args = probe.build_parser().parse_args(argv)
    assert (args.port, args.adb_key, args.command) == (5556, "key", "identify")


@pytest.mark.parametrize("argv", [[], ["identify"], ["--host", HOST], ["--host", HOST, "flash"]])
def test_parser_rejects_invalid_invocations(argv: list[str]) -> None:
    with pytest.raises(SystemExit):
        probe.build_parser().parse_args(argv)


def test_parser_has_no_write_subcommands() -> None:
    parser = probe.build_parser()
    choices = next(a.choices for a in parser._actions if getattr(a, "choices", None))
    assert sorted(choices) == ["diff", "identify", "snapshot", "watch"]


async def test_watch_command_logs_initial_and_changes(capsys: pytest.CaptureFixture[str]) -> None:
    values = {27: 21, 97: 1}

    async def fake_sleep(_interval: float) -> None:
        values[27] = 5

    client = client_for(tv(values), TCL_MT9653_A14_PROFILE)
    assert await probe.cmd_watch(client, max_polls=1, sleep=fake_sleep) == 0
    out = capsys.readouterr().out
    assert "initial  picture_mode: 21" in out
    assert "initial  local_dimming: 1" in out
    assert "picture_mode: 21 -> 5" in out


async def test_watch_command_rejects_unknown_setting(capsys: pytest.CaptureFixture[str]) -> None:
    client = client_for(tv({}), TCL_MT9653_A14_PROFILE)
    assert await probe.cmd_watch(client, ["does_not_exist"], max_polls=0) == 2
    assert "unknown setting" in capsys.readouterr().err


async def test_watch_command_empty_profile(capsys: pytest.CaptureFixture[str]) -> None:
    client = client_for(tv({}), GENERIC_ANDROID_TV_PROFILE)
    assert await probe.cmd_watch(client, max_polls=0) == 0
    assert "nothing to watch" in capsys.readouterr().out


def _patch_client(
    monkeypatch: pytest.MonkeyPatch, transport: FakeTransport
) -> Callable[[], list[tuple[str, int, str | None]]]:
    calls: list[tuple[str, int, str | None]] = []

    def factory(host: str, port: int, adb_key_path: str | None = None) -> TclTvClient:
        calls.append((host, port, adb_key_path))
        return TclTvClient(host, port, transport=transport)

    monkeypatch.setattr(probe, "TclTvClient", factory)
    return lambda: calls


def test_main_runs_identify(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    transport = tv({}, identify=IDENTIFY_OUTPUT)
    calls = _patch_client(monkeypatch, transport)
    assert probe.main(["--host", HOST, "--adb-key", "k", "identify"]) == 0
    assert calls() == [(HOST, 5555, "k")]
    assert "tcl_mt9653_a14" in capsys.readouterr().out
    assert transport.close_calls == 1


def test_main_reports_unreachable_tv(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    transport = tv({})
    transport.reachable = False
    _patch_client(monkeypatch, transport)
    assert probe.main(["--host", HOST, "snapshot"]) == 1
    assert capsys.readouterr().err.startswith("error:")

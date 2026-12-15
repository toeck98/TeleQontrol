#!/usr/bin/env python3
"""Read-only diagnostic CLI for TCL Google TVs (standalone, no Home Assistant needed).

Subcommands:

* ``identify``  - show device identity, discovered inputs and the selected profile
* ``snapshot``  - read every getter of the profile (raw parcel words + decoded int32)
* ``diff``      - snapshot, wait for you to change one setting on the TV, snapshot
                  again and print only the getters whose value changed

The tool only runs shell reads and Binder *getter* transactions; it never writes any
setting. Use ``diff`` to map unknown enum values (Phase 2): change one setting on the
TV, press Enter, and see which getter flipped.

Example::

    python scripts/c7k_probe.py --host 192.0.2.10 identify
"""

from __future__ import annotations

import argparse
import asyncio
import importlib
import sys
import types
from collections.abc import Awaitable, Callable, Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_ADB_KEY = "~/.config/teleqontrol/adbkey"


def _bootstrap_package() -> None:
    """Make ``custom_components.teleqontrol.api`` importable on its own.

    The protocol core has no Home Assistant dependency. If the integration's package
    ``__init__`` cannot be imported (e.g. Home Assistant is not installed), stub the
    parent packages so only ``teleqontrol.api`` and ``teleqontrol.const`` are loaded.
    """
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    try:
        importlib.import_module("custom_components.teleqontrol")
    except ImportError:
        package_dir = ROOT / "custom_components"
        for name, path in (
            ("custom_components", package_dir),
            ("custom_components.teleqontrol", package_dir / "teleqontrol"),
        ):
            if name not in sys.modules:
                stub = types.ModuleType(name)
                stub.__path__ = [str(path)]
                sys.modules[name] = stub


_bootstrap_package()

from custom_components.teleqontrol.api import (  # noqa: E402
    BinderTransactionError,
    SettingSpec,
    TclTvClient,
    TeleQontrolError,
    parse_parcel_int32,
    parse_parcel_words,
)


@dataclass(frozen=True)
class Reading:
    """The outcome of one getter call."""

    key: str
    service: str
    tx: int
    verified: bool
    words: tuple[int, ...] | None = None
    value: int | None = None
    error: str | None = None

    @property
    def raw(self) -> str:
        """Raw parcel words (hex) or the error text."""
        if self.error is not None:
            return f"ERR: {self.error}"
        return " ".join(f"{word:08x}" for word in self.words or ())

    @property
    def decoded(self) -> str:
        """Decoded signed int32, or ``-`` if the call failed."""
        return "-" if self.value is None else str(self.value)

    def same_as(self, other: Reading) -> bool:
        """Whether both readings carry the same raw result."""
        return (self.words, self.error) == (other.words, other.error)


def decode_reading(spec: SettingSpec, raw: str) -> Reading:
    """Decode the raw ``service call`` output of ``spec``'s getter."""
    base = (spec.key, spec.service, spec.getter_tx, spec.verified)
    words: tuple[int, ...] | None = None
    try:
        words = tuple(parse_parcel_words(raw))
        value = parse_parcel_int32(raw)
    except BinderTransactionError as err:
        return Reading(*base, words=words, error=str(err))
    return Reading(*base, words=words, value=value)


async def take_snapshot(client: TclTvClient) -> dict[str, Reading]:
    """Read every getter of the client's profile (reads only)."""
    readings: dict[str, Reading] = {}
    for key, spec in client.profile.settings.items():
        readings[key] = decode_reading(spec, await client.async_read_setting_raw(key))
    return readings


def diff_readings(
    before: dict[str, Reading], after: dict[str, Reading]
) -> list[tuple[str, Reading, Reading]]:
    """Return ``(key, old, new)`` for every getter whose raw result changed."""
    return [
        (key, before[key], reading)
        for key, reading in after.items()
        if key in before and not before[key].same_as(reading)
    ]


def format_table(readings: Iterable[Reading]) -> str:
    """Render readings as a fixed-width table."""
    rows = [("SETTING", "SERVICE", "TX", "VERIFIED", "RAW PARCEL", "INT32")]
    rows.extend(
        (r.key, r.service, str(r.tx), "yes" if r.verified else "no", r.raw, r.decoded)
        for r in readings
    )
    widths = [max(len(row[column]) for row in rows) for column in range(len(rows[0]))]
    lines = [
        "  ".join(cell.ljust(width) for cell, width in zip(row, widths, strict=True)).rstrip()
        for row in rows
    ]
    lines.insert(1, "  ".join("-" * width for width in widths))
    return "\n".join(lines)


def format_diff(changes: Sequence[tuple[str, Reading, Reading]]) -> str:
    """Render changed getters as ``key: old -> new``."""
    if not changes:
        return "No getter changed."
    return "\n".join(
        f"{key}: {old.decoded} -> {new.decoded}   (raw: {old.raw} -> {new.raw})"
        for key, old, new in changes
    )


async def cmd_identify(client: TclTvClient) -> int:
    """Print identity, inputs and the selected profile."""
    identity = await client.async_identify()
    profile = client.profile
    print("Device identity")
    for label, value in (
        ("serial", identity.serial),
        ("model", identity.model),
        ("client type", identity.client_type),
        ("hardware", identity.hardware),
        ("android", identity.android_version),
        ("mac", identity.mac),
    ):
        print(f"  {label:<12} {value if value is not None else '-'}")
    print("Inputs")
    if identity.inputs:
        for source in identity.inputs:
            kind = "tuner" if source.is_tuner else "hdmi/passthrough"
            print(f"  {source.label:<10} {source.input_id}  [{kind}]")
    else:
        print("  (none found)")
    verified = len(profile.verified_settings())
    print("Profile")
    print(f"  {profile.profile_id}: {profile.name}")
    print(f"  settings: {len(profile.settings)} ({verified} verified)")
    return 0


async def cmd_snapshot(client: TclTvClient) -> int:
    """Identify (to pick the profile), then print all getters as a table."""
    await client.async_identify()
    if not client.profile.settings:
        print(f"Profile {client.profile.profile_id!r} defines no getters; nothing to read.")
        return 0
    print(format_table((await take_snapshot(client)).values()))
    return 0


async def _wait_for_enter() -> None:
    await asyncio.to_thread(input, "Change ONE setting on the TV now, then press Enter... ")


async def cmd_diff(
    client: TclTvClient,
    wait: Callable[[], Awaitable[None]] = _wait_for_enter,
) -> int:
    """Take two snapshots around a manual change and print what changed."""
    await client.async_identify()
    if not client.profile.settings:
        print(f"Profile {client.profile.profile_id!r} defines no getters; nothing to compare.")
        return 0
    before = await take_snapshot(client)
    await wait()
    after = await take_snapshot(client)
    print(format_diff(diff_readings(before, after)))
    return 0


def build_parser() -> argparse.ArgumentParser:
    """Create the argument parser."""
    parser = argparse.ArgumentParser(
        description="Read-only diagnostics for TCL Google TVs.",
        epilog="Output may contain your TV's serial and MAC address; redact before sharing.",
    )
    parser.add_argument("--host", required=True, help="TV host name or IP address")
    parser.add_argument("--port", type=int, default=5555, help="ADB port (default: 5555)")
    parser.add_argument(
        "--adb-key",
        default=DEFAULT_ADB_KEY,
        help=f"ADB private key path, generated on first use (default: {DEFAULT_ADB_KEY})",
    )
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("identify", help="show identity, inputs and selected profile")
    sub.add_parser("snapshot", help="read all getters of the profile")
    sub.add_parser("diff", help="show which getters change after a manual change on the TV")
    return parser


async def _run(args: argparse.Namespace) -> int:
    commands: dict[str, Callable[[TclTvClient], Awaitable[int]]] = {
        "identify": cmd_identify,
        "snapshot": cmd_snapshot,
        "diff": cmd_diff,
    }
    async with TclTvClient(args.host, args.port, adb_key_path=args.adb_key) as client:
        return await commands[args.command](client)


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entry point; returns the process exit code."""
    args = build_parser().parse_args(argv)
    try:
        return asyncio.run(_run(args))
    except TeleQontrolError as err:
        print(f"error: {err}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    sys.exit(main())

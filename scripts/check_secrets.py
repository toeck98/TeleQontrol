#!/usr/bin/env python3
"""PII / secret guard for TeleQontrol (CI and local use, stdlib only).

Scans all files tracked by git (plus untracked, non-ignored files) for:

* private keys (PEM headers),
* private LAN IPv4 addresses (10.0.0.0/8, 172.16.0.0/12, 192.168.0.0/16),
* MAC addresses.

RFC 5737 documentation addresses (192.0.2.x, 198.51.100.x, 203.0.113.x) are not
private ranges and therefore always allowed; use them in docs and tests.
A line containing the marker ``secrets-ok`` is skipped (e.g. to document the
patterns themselves). This script is excluded from scanning because it
necessarily contains the patterns.
"""

from __future__ import annotations

import re
import subprocess
import sys
from collections.abc import Iterable, Sequence
from pathlib import Path
from typing import NamedTuple

ALLOW_MARKER = "secrets-ok"
SELF = Path(__file__).resolve()

_OCTET = r"(?:25[0-5]|2[0-4]\d|1?\d?\d)"
_TAIL = rf"\.{_OCTET}\.{_OCTET}"

PATTERNS: dict[str, re.Pattern[str]] = {
    "private key": re.compile(r"BEGIN.*PRIVATE KEY"),
    "private LAN IP": re.compile(
        rf"(?<![\d.])(?:10\.{_OCTET}{_TAIL}|192\.168{_TAIL}|172\.(?:1[6-9]|2\d|3[01]){_TAIL})"
        r"(?![\d])"
    ),
    "MAC address": re.compile(
        r"(?<![0-9A-Fa-f:-])(?:[0-9A-Fa-f]{2}[:-]){5}[0-9A-Fa-f]{2}(?![0-9A-Fa-f:-])"
    ),
}

# Obvious placeholder MACs that carry no information.
_PLACEHOLDER_MACS = {"00:00:00:00:00:00", "ff:ff:ff:ff:ff:ff", "aa:bb:cc:dd:ee:ff"}


class Finding(NamedTuple):
    """A single policy violation."""

    path: str
    line: int
    kind: str


def scan_text(text: str, path: str = "<text>") -> list[Finding]:
    """Return all findings in ``text``."""
    findings: list[Finding] = []
    for lineno, line in enumerate(text.splitlines(), start=1):
        if ALLOW_MARKER in line:
            continue
        for kind, pattern in PATTERNS.items():
            for match in pattern.finditer(line):
                if kind == "MAC address" and match.group().lower().replace("-", ":") in (
                    _PLACEHOLDER_MACS
                ):
                    continue
                findings.append(Finding(path, lineno, kind))
    return findings


def scan_file(path: Path, root: Path) -> list[Finding]:
    """Scan one file; binary / unreadable files are skipped."""
    if path.resolve() == SELF:
        return []
    try:
        text = path.read_text(encoding="utf-8")
    except (UnicodeDecodeError, OSError):
        return []
    display = path.relative_to(root) if path.is_relative_to(root) else path
    return scan_text(text, str(display))


def list_files(root: Path) -> list[Path]:
    """List tracked and untracked-but-not-ignored files via git."""
    result = subprocess.run(
        ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"],  # noqa: S607
        cwd=root,
        check=True,
        capture_output=True,
    )
    names = [n for n in result.stdout.decode().split("\0") if n]
    return [root / n for n in names if (root / n).is_file()]


def scan_paths(paths: Iterable[Path], root: Path) -> list[Finding]:
    """Scan many files."""
    findings: list[Finding] = []
    for path in paths:
        findings.extend(scan_file(path, root))
    return findings


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entry point; returns the process exit code."""
    args = list(sys.argv[1:] if argv is None else argv)
    root = Path(__file__).resolve().parent.parent
    paths = [Path(a).resolve() for a in args] if args else list_files(root)
    findings = scan_paths(paths, root)
    for f in findings:
        # Never print the matched value itself, only its location.
        print(f"{f.path}:{f.line}: {f.kind} detected")
    if findings:
        print(f"FAILED: {len(findings)} potential PII/secret finding(s).", file=sys.stderr)
        return 1
    print("OK: no private keys, LAN IPs or MAC addresses found.")
    return 0


if __name__ == "__main__":
    sys.exit(main())

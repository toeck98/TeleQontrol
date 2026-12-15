"""Parsing of Android ``service call`` output and safe command construction."""

from __future__ import annotations

import re
import struct

from .exceptions import BinderTransactionError

_SERVICE_NAME_RE = re.compile(r"[A-Za-z0-9_./-]+")
_HEX_WORD_RE = re.compile(r"\b[0-9A-Fa-f]{8}\b")
_OFFSET_PREFIX_RE = re.compile(r"^\s*0x[0-9A-Fa-f]+:")

_INT32_MIN = -(2**31)
_INT32_MAX = 2**31 - 1
_UINT32_RANGE = 2**32
_EXCERPT_LENGTH = 80


def _excerpt(output: str) -> str:
    """Return a short single-line excerpt of ``output`` for error messages."""
    return " ".join(output.split())[:_EXCERPT_LENGTH]


def _is_plain_int(value: object) -> bool:
    """Return True for real ints (``bool`` is rejected on purpose)."""
    return isinstance(value, int) and not isinstance(value, bool)


def _to_int32(word: int) -> int:
    """Reinterpret an unsigned 32-bit word as a signed int32."""
    return word - _UINT32_RANGE if word > _INT32_MAX else word


def parse_parcel_words(output: str) -> list[int]:
    """Parse a ``Result: Parcel(...)`` output into unsigned 32-bit words.

    Handles the single-line form (``Parcel(00000000 00000014   '........')``) as well as
    the multi-line form with ``0x...:`` offsets. The ASCII column in single quotes is
    ignored.

    Raises:
        BinderTransactionError: if the output contains no ``Parcel(`` at all (e.g. the
            service does not exist).
    """
    start = output.find("Parcel(")
    if start == -1:
        raise BinderTransactionError(f"no parcel in service output: {_excerpt(output)!r}")
    body = output[start + len("Parcel(") :]
    words: list[int] = []
    for line in body.splitlines():
        # The hex words never contain a quote; everything after the first quote is the
        # ASCII column (which may itself contain quotes or parentheses).
        hex_part = _OFFSET_PREFIX_RE.sub("", line).split("'", 1)[0]
        words.extend(int(token, 16) for token in _HEX_WORD_RE.findall(hex_part))
    return words


def _return_word(output: str) -> int:
    """Validate the Binder exception header and return the raw first payload word."""
    words = parse_parcel_words(output)
    if not words:
        raise BinderTransactionError("empty parcel")
    if words[0] != 0:
        raise BinderTransactionError(f"binder exception 0x{words[0]:08x}")
    if len(words) < 2:
        raise BinderTransactionError("parcel contains no return value")
    return words[1]


def parse_parcel_int32(output: str) -> int:
    """Return the signed int32 return value of a ``service call`` parcel."""
    return _to_int32(_return_word(output))


def parse_parcel_bool(output: str) -> bool:
    """Return the boolean return value of a ``service call`` parcel."""
    return _return_word(output) != 0


def parse_parcel_float32(output: str) -> float:
    """Return the IEEE-754 float32 return value of a ``service call`` parcel.

    The raw word is the bit pattern of the float, e.g. ``0x42f00000`` -> ``120.0``.
    """
    return float(struct.unpack("<f", struct.pack("<I", _return_word(output)))[0])


def build_service_call(service: str, tx_code: int, *int_args: int) -> str:
    """Build a ``service call`` shell command with only validated components.

    Raises:
        ValueError: for a service name outside ``[A-Za-z0-9_./-]`` (or starting with
            ``-``), a non-positive transaction code or a non-int32 argument. This keeps
            arbitrary input out of the shell command line.
    """
    if not _SERVICE_NAME_RE.fullmatch(service) or service.startswith("-"):
        raise ValueError(f"invalid service name: {service!r}")
    if not _is_plain_int(tx_code) or tx_code <= 0:
        raise ValueError(f"invalid transaction code: {tx_code!r}")
    parts = ["service", "call", service, str(tx_code)]
    for arg in int_args:
        if not _is_plain_int(arg):
            raise ValueError(f"invalid i32 argument: {arg!r}")
        if not _INT32_MIN <= arg <= _INT32_MAX:
            raise ValueError(f"i32 argument out of range: {arg}")
        parts.extend(("i32", str(arg)))
    return " ".join(parts)

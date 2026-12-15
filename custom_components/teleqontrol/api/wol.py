"""Wake-on-LAN helpers (pure stdlib, no Home Assistant imports)."""

from __future__ import annotations

import asyncio
import ipaddress
import re
import socket

from ..const import WOL_PORT

_MAC_SEPARATED_RE = re.compile(
    r"[0-9A-Fa-f]{2}(?P<sep>[:-])(?:[0-9A-Fa-f]{2}(?P=sep)){4}[0-9A-Fa-f]{2}"
)
_MAC_PLAIN_RE = re.compile(r"[0-9A-Fa-f]{12}")
_MAC_BYTES = 6
_MAGIC_PACKET_REPEATS = 16


def normalize_mac(mac: str) -> str:
    """Normalize a MAC address to upper-case ``AA:BB:CC:DD:EE:FF``.

    Accepts ``:`` or ``-`` separated octets, or no separator at all.

    Raises:
        ValueError: if ``mac`` is not a valid 48-bit MAC address.
    """
    candidate = mac.strip()
    if _MAC_SEPARATED_RE.fullmatch(candidate):
        digits = candidate.replace(":", "").replace("-", "")
    elif _MAC_PLAIN_RE.fullmatch(candidate):
        digits = candidate
    else:
        raise ValueError("invalid MAC address")
    digits = digits.upper()
    return ":".join(digits[i : i + 2] for i in range(0, 12, 2))


def build_magic_packet(mac: str) -> bytes:
    """Build the 102-byte Wake-on-LAN magic packet for ``mac``."""
    mac_bytes = bytes.fromhex(normalize_mac(mac).replace(":", ""))
    return b"\xff" * _MAC_BYTES + mac_bytes * _MAGIC_PACKET_REPEATS


async def async_send_wol(
    mac: str,
    broadcast_ip: str = "255.255.255.255",
    port: int = WOL_PORT,
    repeat: int = 3,
    interval: float = 0.2,
) -> None:
    """Send the magic packet ``repeat`` times as a UDP broadcast.

    Raises:
        ValueError: for an invalid MAC, broadcast address, port, repeat or interval.
        OSError: if the socket cannot send (e.g. no route).
    """
    packet = build_magic_packet(mac)
    ipaddress.IPv4Address(broadcast_ip)  # raises ValueError for garbage
    if not 0 < port <= 65535:
        raise ValueError(f"invalid UDP port: {port}")
    if repeat < 1:
        raise ValueError("repeat must be >= 1")
    if interval < 0:
        raise ValueError("interval must be >= 0")

    loop = asyncio.get_running_loop()
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        sock.setblocking(False)
        for attempt in range(repeat):
            if attempt:
                await asyncio.sleep(interval)
            await loop.sock_sendto(sock, packet, (broadcast_ip, port))
    finally:
        sock.close()

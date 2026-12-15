"""Tests for the Wake-on-LAN helpers."""

from __future__ import annotations

import asyncio
import socket
from typing import ClassVar

import pytest

import custom_components.teleqontrol.api.wol as wol_module
from custom_components.teleqontrol.api import async_send_wol, build_magic_packet, normalize_mac

MAC = "02:00:00:00:00:01"  # secrets-ok
MAC_BYTES = bytes([0x02, 0, 0, 0, 0, 0x01])


@pytest.mark.parametrize(
    "variant",
    [
        MAC,
        MAC.lower(),
        MAC.replace(":", "-"),
        MAC.replace(":", ""),
        f"  {MAC}\n",
    ],
)
def test_normalize_accepts_all_notations(variant: str) -> None:
    assert normalize_mac(variant) == MAC


def test_normalize_uppercases() -> None:
    assert normalize_mac("0a:0b:0c:0d:0e:0f") == "0A:0B:0C:0D:0E:0F"  # secrets-ok


@pytest.mark.parametrize(
    "invalid",
    [
        "",
        "not a mac",
        MAC[:-3],
        MAC + ":02",
        MAC.replace("01", "0g"),
        MAC.replace(":", "-", 1),
        MAC.replace(":", "")[:-1],
        MAC.replace(":", ".", 1),
    ],
)
def test_normalize_rejects_invalid(invalid: str) -> None:
    with pytest.raises(ValueError, match="invalid MAC"):
        normalize_mac(invalid)


def test_magic_packet_layout() -> None:
    packet = build_magic_packet(MAC)
    assert len(packet) == 102
    assert packet[:6] == b"\xff" * 6
    assert packet[6:] == MAC_BYTES * 16


def test_magic_packet_normalizes_input() -> None:
    assert build_magic_packet(MAC.replace(":", "-").lower()) == build_magic_packet(MAC)


def test_magic_packet_rejects_invalid_mac() -> None:
    with pytest.raises(ValueError, match="invalid MAC"):
        build_magic_packet("zz")


async def test_send_wol_delivers_packets_over_loopback() -> None:
    loop = asyncio.get_running_loop()
    receiver = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        receiver.bind(("127.0.0.1", 0))
        receiver.setblocking(False)
        port = receiver.getsockname()[1]
        await async_send_wol(MAC, "127.0.0.1", port, repeat=3, interval=0)
        packets = [await asyncio.wait_for(loop.sock_recv(receiver, 2048), 1) for _ in range(3)]
    finally:
        receiver.close()
    assert packets == [build_magic_packet(MAC)] * 3


class SpySocket(socket.socket):
    """A real socket that records options and can fail on send."""

    instances: ClassVar[list[SpySocket]] = []
    fail_send: ClassVar[bool] = False

    def __init__(self, *args: int) -> None:
        super().__init__(*args)
        self.options: list[tuple[int, int, int]] = []
        self.sent: list[bytes] = []
        self.was_closed = False
        SpySocket.instances.append(self)

    def setsockopt(self, level: int, optname: int, value: int) -> None:
        self.options.append((level, optname, value))
        super().setsockopt(level, optname, value)

    def sendto(self, data: bytes, address: tuple[str, int]) -> int:
        if SpySocket.fail_send:
            raise OSError("network unreachable")
        self.sent.append(data)
        return len(data)

    def close(self) -> None:
        self.was_closed = True
        super().close()


@pytest.fixture
def spy_sockets(monkeypatch: pytest.MonkeyPatch) -> None:
    """Replace ``socket.socket`` with :class:`SpySocket` for the duration of a test."""
    SpySocket.instances = []
    SpySocket.fail_send = False
    monkeypatch.setattr(wol_module.socket, "socket", SpySocket)


def _udp() -> list[SpySocket]:
    """UDP sockets only (the event loop may create unrelated sockets of its own)."""
    return [s for s in SpySocket.instances if s.type == socket.SOCK_DGRAM]


@pytest.mark.usefixtures("spy_sockets")
async def test_send_wol_enables_broadcast_and_repeats(monkeypatch: pytest.MonkeyPatch) -> None:
    delays: list[float] = []
    real_sleep = asyncio.sleep

    async def fake_sleep(delay: float) -> None:
        delays.append(delay)
        await real_sleep(0)

    monkeypatch.setattr(wol_module.asyncio, "sleep", fake_sleep)
    await async_send_wol(MAC, "198.51.100.255", 7, repeat=3, interval=0.25)
    (sock,) = _udp()
    assert (socket.SOL_SOCKET, socket.SO_BROADCAST, 1) in sock.options
    assert sock.sent == [build_magic_packet(MAC)] * 3
    assert delays == [0.25, 0.25]
    assert sock.was_closed


@pytest.mark.usefixtures("spy_sockets")
async def test_send_wol_closes_socket_on_error() -> None:
    SpySocket.fail_send = True
    with pytest.raises(OSError, match="unreachable"):
        await async_send_wol(MAC, "198.51.100.255")
    (sock,) = _udp()
    assert sock.was_closed


@pytest.mark.parametrize(
    "kwargs",
    [
        {"broadcast_ip": "not-an-ip"},
        {"port": 0},
        {"port": 70000},
        {"repeat": 0},
        {"interval": -1.0},
    ],
)
async def test_send_wol_validates_arguments(kwargs: dict[str, object]) -> None:
    with pytest.raises(ValueError, match=r"."):
        await async_send_wol(MAC, **kwargs)  # type: ignore[arg-type]


async def test_send_wol_rejects_invalid_mac() -> None:
    with pytest.raises(ValueError, match="invalid MAC"):
        await async_send_wol("zz")

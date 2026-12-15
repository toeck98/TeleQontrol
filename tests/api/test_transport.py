"""Tests for ``AdbTransport`` against a fake ``adb_shell`` backend."""

from __future__ import annotations

import ast
import asyncio
import stat
import sys
import types
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

import pytest

import custom_components.teleqontrol.api.transport as transport_module
from custom_components.teleqontrol.api import (
    AdbTransport,
    TeleQontrolError,
    TvAuthError,
    TvUnreachableError,
)

HOST_A = "192.0.2.10"
HOST_B = "192.0.2.11"


class DeviceAuthError(Exception):
    """Mimics ``adb_shell.exceptions.DeviceAuthError`` (matched by class name)."""


class TcpTimeoutException(Exception):
    """Mimics ``adb_shell.exceptions.TcpTimeoutException``."""


class InvalidResponseError(Exception):
    """Mimics an ``adb_shell`` protocol error (matched by module name)."""

    __module__ = "adb_shell.exceptions"


class FakeAdbDevice:
    """Stand-in for ``AdbDeviceTcpAsync``."""

    def __init__(
        self,
        plan: FakeBackend,
        host: str,
        port: int,
        default_transport_timeout_s: float | None = None,
    ) -> None:
        self.plan = plan
        self.host = host
        self.port = port
        self.available = False
        self.closed = False
        self.connect_kwargs: dict[str, Any] = {}
        self.shell_kwargs: dict[str, Any] = {}

    async def connect(self, **kwargs: Any) -> None:
        self.connect_kwargs = kwargs
        await self.plan.on_connect(self)
        self.available = True

    async def shell(self, command: str, **kwargs: Any) -> str:
        self.shell_kwargs = kwargs
        self.plan.commands.append((self.host, command))
        return await self.plan.on_shell(self, command)

    async def close(self) -> None:
        self.available = False
        self.closed = True
        if self.plan.close_error is not None:
            raise self.plan.close_error


class FakeBackend:
    """Scriptable replacement for the lazily imported ``adb_shell`` pieces."""

    def __init__(self) -> None:
        self.devices: list[FakeAdbDevice] = []
        self.commands: list[tuple[str, str]] = []
        self.connect_results: list[BaseException | None] = []
        self.shell_results: list[BaseException | str] = []
        self.close_error: BaseException | None = None
        self.signers: list[tuple[str, str]] = []
        self.keygen_calls: list[str] = []
        self.shell_hook: Callable[[FakeAdbDevice, str], Awaitable[str]] | None = None
        self.connect_hook: Callable[[FakeAdbDevice], Awaitable[None]] | None = None

    def make_device(
        self, host: str, port: int, default_transport_timeout_s: float | None = None
    ) -> FakeAdbDevice:
        device = FakeAdbDevice(self, host, port, default_transport_timeout_s)
        self.devices.append(device)
        return device

    def make_signer(self, pub: str, priv: str) -> tuple[str, str]:
        self.signers.append((pub, priv))
        return (pub, priv)

    def keygen(self, path: str) -> None:
        self.keygen_calls.append(path)
        Path(path).write_text("PRIVATE")
        Path(f"{path}.pub").write_text("PUBLIC")

    async def on_connect(self, device: FakeAdbDevice) -> None:
        if self.connect_hook is not None:
            await self.connect_hook(device)
        if self.connect_results:
            result = self.connect_results.pop(0)
            if result is not None:
                raise result

    async def on_shell(self, device: FakeAdbDevice, command: str) -> str:
        if self.shell_hook is not None:
            return await self.shell_hook(device, command)
        if self.shell_results:
            result = self.shell_results.pop(0)
            if isinstance(result, BaseException):
                raise result
            return result
        return f"out:{command}"


@pytest.fixture
def backend(monkeypatch: pytest.MonkeyPatch) -> FakeBackend:
    plan = FakeBackend()
    fake = transport_module._AdbBackend(
        device_cls=plan.make_device,
        signer_cls=plan.make_signer,
        keygen=plan.keygen,
    )
    monkeypatch.setattr(transport_module, "_load_adb_backend", lambda: fake)
    return plan


# ----------------------------------------------------------------- connect


async def test_connect_and_close(backend: FakeBackend) -> None:
    transport = AdbTransport(HOST_A, 5556, connect_timeout=3, auth_timeout=4)
    assert transport.is_connected is False
    await transport.async_connect()
    assert transport.is_connected is True
    device = backend.devices[0]
    assert (device.host, device.port) == (HOST_A, 5556)
    assert device.connect_kwargs == {
        "rsa_keys": None,
        "transport_timeout_s": 3,
        "auth_timeout_s": 4,
    }
    await transport.async_close()
    assert transport.is_connected is False
    assert device.closed


async def test_connect_is_idempotent(backend: FakeBackend) -> None:
    transport = AdbTransport(HOST_A)
    await transport.async_connect()
    await transport.async_connect()
    assert len(backend.devices) == 1


async def test_close_without_connection_is_a_noop(backend: FakeBackend) -> None:
    await AdbTransport(HOST_A).async_close()
    assert backend.devices == []


async def test_close_swallows_device_errors(backend: FakeBackend) -> None:
    transport = AdbTransport(HOST_A)
    await transport.async_connect()
    backend.close_error = OSError("already gone")
    await transport.async_close()
    assert transport.is_connected is False


async def test_reconnect_after_close(backend: FakeBackend) -> None:
    transport = AdbTransport(HOST_A)
    await transport.async_connect()
    await transport.async_close()
    await transport.async_connect()
    assert len(backend.devices) == 2
    assert transport.is_connected


async def test_connect_refused_maps_to_unreachable(backend: FakeBackend) -> None:
    backend.connect_results = [ConnectionRefusedError("refused")]
    transport = AdbTransport(HOST_A)
    with pytest.raises(TvUnreachableError, match="refused"):
        await transport.async_connect()
    assert transport.is_connected is False
    assert backend.devices[0].closed


async def test_connect_timeout_maps_to_unreachable(backend: FakeBackend) -> None:
    backend.connect_results = [TcpTimeoutException()]
    with pytest.raises(TvUnreachableError, match="timed out"):
        await AdbTransport(HOST_A).async_connect()


async def test_connect_auth_failure_maps_to_auth_error(backend: FakeBackend) -> None:
    backend.connect_results = [DeviceAuthError()]
    with pytest.raises(TvAuthError):
        await AdbTransport(HOST_A).async_connect()


async def test_connect_unknown_errors_propagate(backend: FakeBackend) -> None:
    backend.connect_results = [KeyError("bug")]
    transport = AdbTransport(HOST_A)
    with pytest.raises(KeyError):
        await transport.async_connect()
    assert backend.devices[0].closed


async def test_connect_outer_timeout(backend: FakeBackend, monkeypatch: pytest.MonkeyPatch) -> None:
    async def hang(device: FakeAdbDevice) -> None:
        await asyncio.Event().wait()

    backend.connect_hook = hang
    monkeypatch.setattr(transport_module, "_OUTER_TIMEOUT_MARGIN", 0.0)
    transport = AdbTransport(HOST_A, connect_timeout=0.01, auth_timeout=0.01)
    with pytest.raises(TvUnreachableError, match="timed out"):
        await transport.async_connect()
    assert backend.devices[0].closed


async def test_cancelled_connect_closes_the_device(backend: FakeBackend) -> None:
    started = asyncio.Event()

    async def hang(device: FakeAdbDevice) -> None:
        started.set()
        await asyncio.Event().wait()

    backend.connect_hook = hang
    task = asyncio.create_task(AdbTransport(HOST_A).async_connect())
    await asyncio.wait_for(started.wait(), 1)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert backend.devices[0].closed


# ------------------------------------------------------------------- signer


async def test_key_pair_is_generated_and_used(backend: FakeBackend, tmp_path: Path) -> None:
    key = tmp_path / "keys" / "adbkey"
    transport = AdbTransport(HOST_A, adb_key_path=key)
    await transport.async_connect()
    assert backend.keygen_calls == [str(key)]
    assert stat.S_IMODE(key.stat().st_mode) == 0o600
    assert backend.signers == [("PUBLIC", "PRIVATE")]
    assert backend.devices[0].connect_kwargs["rsa_keys"] == [("PUBLIC", "PRIVATE")]


async def test_existing_key_pair_is_reused(backend: FakeBackend, tmp_path: Path) -> None:
    key = tmp_path / "adbkey"
    key.write_text("MY-PRIVATE")
    (tmp_path / "adbkey.pub").write_text("MY-PUBLIC")
    await AdbTransport(HOST_A, adb_key_path=str(key)).async_connect()
    assert backend.keygen_calls == []
    assert backend.signers == [("MY-PUBLIC", "MY-PRIVATE")]


# -------------------------------------------------------------------- shell


async def test_shell_connects_lazily_and_returns_output(backend: FakeBackend) -> None:
    transport = AdbTransport(HOST_A, command_timeout=7)
    assert await transport.async_shell("echo hi") == "out:echo hi"
    assert transport.is_connected
    assert backend.devices[0].shell_kwargs == {
        "transport_timeout_s": 7,
        "read_timeout_s": 7,
        "timeout_s": 7,
    }


async def test_shell_explicit_timeout_overrides_default(backend: FakeBackend) -> None:
    transport = AdbTransport(HOST_A, command_timeout=7)
    await transport.async_shell("x", 2.5)
    assert backend.devices[0].shell_kwargs["timeout_s"] == 2.5


async def test_shell_reuses_the_connection(backend: FakeBackend) -> None:
    transport = AdbTransport(HOST_A)
    await transport.async_shell("a")
    await transport.async_shell("b")
    assert len(backend.devices) == 1
    assert [c for _, c in backend.commands] == ["a", "b"]


async def test_shell_reconnects_once_after_a_dropped_connection(backend: FakeBackend) -> None:
    backend.shell_results = [BrokenPipeError("pipe"), "recovered"]
    transport = AdbTransport(HOST_A)
    assert await transport.async_shell("cmd") == "recovered"
    assert len(backend.devices) == 2
    assert backend.devices[0].closed
    assert transport.is_connected


async def test_shell_gives_up_after_one_reconnect(backend: FakeBackend) -> None:
    backend.shell_results = [ConnectionResetError("a"), ConnectionResetError("b"), "never"]
    transport = AdbTransport(HOST_A)
    with pytest.raises(TvUnreachableError, match="failed"):
        await transport.async_shell("cmd")
    assert len(backend.devices) == 2
    assert transport.is_connected is False
    assert backend.shell_results == ["never"]


async def test_adb_shell_protocol_errors_trigger_reconnect(backend: FakeBackend) -> None:
    backend.shell_results = [InvalidResponseError("garbled"), "ok"]
    assert await AdbTransport(HOST_A).async_shell("cmd") == "ok"
    assert len(backend.devices) == 2


@pytest.mark.parametrize("error", [TcpTimeoutException(), TimeoutError()])
async def test_shell_timeouts_are_not_retried(backend: FakeBackend, error: Exception) -> None:
    backend.shell_results = [error, "would run twice"]
    transport = AdbTransport(HOST_A)
    with pytest.raises(TvUnreachableError, match="timed out"):
        await transport.async_shell("input keyevent 24")
    assert len(backend.devices) == 1
    assert transport.is_connected is False
    assert len(backend.commands) == 1


async def test_shell_outer_timeout(backend: FakeBackend, monkeypatch: pytest.MonkeyPatch) -> None:
    async def hang(device: FakeAdbDevice, command: str) -> str:
        await asyncio.Event().wait()
        return ""

    backend.shell_hook = hang
    monkeypatch.setattr(transport_module, "_OUTER_TIMEOUT_MARGIN", 0.0)
    transport = AdbTransport(HOST_A)
    with pytest.raises(TvUnreachableError, match="timed out"):
        await transport.async_shell("sleep 100", 0.01)
    assert transport.is_connected is False


async def test_shell_auth_error(backend: FakeBackend) -> None:
    backend.shell_results = [DeviceAuthError()]
    transport = AdbTransport(HOST_A)
    with pytest.raises(TvAuthError):
        await transport.async_shell("cmd")
    assert len(backend.devices) == 1


async def test_shell_unknown_errors_propagate_and_reset_the_connection(
    backend: FakeBackend,
) -> None:
    backend.shell_results = [ValueError("bug")]
    transport = AdbTransport(HOST_A)
    with pytest.raises(ValueError, match="bug"):
        await transport.async_shell("cmd")
    assert transport.is_connected is False


async def test_shell_connection_failure_is_not_retried(backend: FakeBackend) -> None:
    backend.connect_results = [ConnectionRefusedError("refused")]
    with pytest.raises(TvUnreachableError):
        await AdbTransport(HOST_A).async_shell("cmd")
    assert len(backend.devices) == 1


async def test_cancelled_shell_closes_the_connection(backend: FakeBackend) -> None:
    started = asyncio.Event()

    async def hang(device: FakeAdbDevice, command: str) -> str:
        started.set()
        await asyncio.Event().wait()
        return ""

    backend.shell_hook = hang
    transport = AdbTransport(HOST_A)
    task = asyncio.create_task(transport.async_shell("cmd"))
    await asyncio.wait_for(started.wait(), 1)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert transport.is_connected is False
    assert backend.devices[0].closed


# -------------------------------------------------------------- isolation


async def test_transports_have_independent_locks_and_state(backend: FakeBackend) -> None:
    first = AdbTransport(HOST_A)
    second = AdbTransport(HOST_B)
    assert first._lock is not second._lock

    release = asyncio.Event()
    started = asyncio.Event()

    async def hook(device: FakeAdbDevice, command: str) -> str:
        if device.host == HOST_A:
            started.set()
            await release.wait()
        return f"{device.host}:{command}"

    backend.shell_hook = hook
    slow = asyncio.create_task(first.async_shell("slow"))
    await asyncio.wait_for(started.wait(), 1)
    assert first._lock.locked()
    assert not second._lock.locked()

    assert await asyncio.wait_for(second.async_shell("fast"), 1) == f"{HOST_B}:fast"
    assert not slow.done()
    release.set()
    assert await asyncio.wait_for(slow, 1) == f"{HOST_A}:slow"

    await second.async_close()
    assert first.is_connected is True
    assert second.is_connected is False


async def test_commands_on_one_transport_are_serialized(backend: FakeBackend) -> None:
    active = 0
    peak = 0

    async def hook(device: FakeAdbDevice, command: str) -> str:
        nonlocal active, peak
        active += 1
        peak = max(peak, active)
        await asyncio.sleep(0.01)
        active -= 1
        return command

    backend.shell_hook = hook
    transport = AdbTransport(HOST_A)
    results = await asyncio.gather(*(transport.async_shell(f"c{i}") for i in range(4)))
    assert results == ["c0", "c1", "c2", "c3"]
    assert peak == 1


# ------------------------------------------------------- lazy adb_shell import


def _fake_module(name: str, **attributes: object) -> types.ModuleType:
    module = types.ModuleType(name)
    for key, value in attributes.items():
        setattr(module, key, value)
    return module


def _install_fake_adb_shell(monkeypatch: pytest.MonkeyPatch) -> dict[str, object]:
    marker = {"device": object(), "signer": object(), "keygen": object()}
    modules = [
        _fake_module("adb_shell"),
        _fake_module("adb_shell.adb_device_async", AdbDeviceTcpAsync=marker["device"]),
        _fake_module("adb_shell.auth"),
        _fake_module("adb_shell.auth.keygen", keygen=marker["keygen"]),
        _fake_module("adb_shell.auth.sign_pythonrsa", PythonRSASigner=marker["signer"]),
    ]
    for module in modules:
        monkeypatch.setitem(sys.modules, module.__name__, module)
    return marker


def test_backend_is_imported_lazily(monkeypatch: pytest.MonkeyPatch) -> None:
    marker = _install_fake_adb_shell(monkeypatch)
    backend = transport_module._load_adb_backend()
    assert backend.device_cls is marker["device"]
    assert backend.signer_cls is marker["signer"]
    assert backend.keygen is marker["keygen"]


def test_missing_adb_shell_gives_a_clear_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(sys.modules, "adb_shell.adb_device_async", None)
    with pytest.raises(TeleQontrolError, match="adb-shell is not installed"):
        transport_module._load_adb_backend()


async def test_connect_without_adb_shell_raises_clear_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setitem(sys.modules, "adb_shell.adb_device_async", None)
    with pytest.raises(TeleQontrolError, match="pip install"):
        await AdbTransport(HOST_A).async_connect()


def _imported_roots(tree: ast.Module, *, top_level_only: bool) -> set[str]:
    nodes = tree.body if top_level_only else list(ast.walk(tree))
    roots: set[str] = set()
    for node in nodes:
        if isinstance(node, ast.Import):
            roots.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            roots.add(node.module.split(".")[0])
    return roots


def test_core_has_no_homeassistant_imports_and_imports_adb_shell_lazily() -> None:
    api_dir = Path(transport_module.__file__).parent
    sources = sorted(api_dir.rglob("*.py"))
    assert len(sources) >= 10
    for source in sources:
        tree = ast.parse(source.read_text())
        assert "homeassistant" not in _imported_roots(tree, top_level_only=False), source
        assert "adb_shell" not in _imported_roots(tree, top_level_only=True), source

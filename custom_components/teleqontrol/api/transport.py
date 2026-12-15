"""Shell transport abstraction and the ``adb-shell`` based implementation.

``adb_shell`` is imported lazily on first connect, so the rest of the core (and its
tests) works in environments without the package installed. Every transport instance
owns its connection state and its own lock; nothing is shared between instances.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import os
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from ..const import DEFAULT_PORT
from .exceptions import TeleQontrolError, TvAuthError, TvUnreachableError

_LOGGER = logging.getLogger(__name__)

_TIMEOUT_ERROR_NAMES = frozenset({"TcpTimeoutException", "AdbTimeoutError"})
_AUTH_ERROR_NAMES = frozenset({"DeviceAuthError"})
_OUTER_TIMEOUT_MARGIN = 2.0


class ShellTransport(Protocol):
    """Minimal interface the client needs from a device connection."""

    @property
    def is_connected(self) -> bool:
        """Whether a connection is currently established."""

    async def async_connect(self) -> None:
        """Establish the connection (no-op if already connected)."""

    async def async_close(self) -> None:
        """Close the connection (no-op if not connected)."""

    async def async_shell(
        self,
        command: str,
        timeout: float | None = None,  # noqa: ASYNC109
    ) -> str:
        """Run ``command`` in the device shell and return its output."""


@dataclass(frozen=True)
class _AdbBackend:
    """The pieces of ``adb_shell`` the transport needs."""

    device_cls: Any
    signer_cls: Any
    keygen: Callable[[str], None]


def _load_adb_backend() -> _AdbBackend:
    """Import ``adb_shell`` lazily."""
    try:
        from adb_shell.adb_device_async import AdbDeviceTcpAsync
        from adb_shell.auth.keygen import keygen
        from adb_shell.auth.sign_pythonrsa import PythonRSASigner
    except ImportError as err:
        raise TeleQontrolError(
            "adb-shell is not installed; install it with: pip install 'teleqontrol[adb]'"
        ) from err
    return _AdbBackend(device_cls=AdbDeviceTcpAsync, signer_cls=PythonRSASigner, keygen=keygen)


def _classify(err: BaseException) -> tuple[TeleQontrolError, bool] | None:
    """Map a low-level error to ``(core error, retryable)``.

    Returns ``None`` for errors that are not connection related (programming errors),
    which must propagate unchanged. Timeouts are not retryable: the state of the
    remote command is unknown, so replaying it could execute it twice.
    """
    names = {cls.__name__ for cls in type(err).__mro__}
    if names & _AUTH_ERROR_NAMES:
        return TvAuthError("TV rejected the ADB key (authorize it on the TV)"), False
    if isinstance(err, TimeoutError) or names & _TIMEOUT_ERROR_NAMES:
        return TvUnreachableError("ADB connection timed out"), False
    if isinstance(err, OSError) or type(err).__module__.startswith("adb_shell"):
        return TvUnreachableError(f"ADB connection failed: {err}"), True
    return None


class _ConnectionDropped(TvUnreachableError):
    """Internal: an established connection broke while running a command."""


async def _close_quietly(device: Any) -> None:
    """Close an adb-shell device, ignoring any error."""
    with contextlib.suppress(Exception):
        await device.close()


class AdbTransport:
    """Async ADB-over-TCP shell transport for a single TV."""

    def __init__(
        self,
        host: str,
        port: int = DEFAULT_PORT,
        *,
        adb_key_path: str | os.PathLike[str] | None = None,
        connect_timeout: float = 10.0,
        auth_timeout: float = 10.0,
        command_timeout: float = 15.0,
    ) -> None:
        """Initialise the transport; no I/O happens until the first connect."""
        self._host = host
        self._port = port
        self._key_path = adb_key_path
        self._connect_timeout = connect_timeout
        self._auth_timeout = auth_timeout
        self._command_timeout = command_timeout
        self._lock = asyncio.Lock()
        self._device: Any = None

    @property
    def is_connected(self) -> bool:
        """Whether an ADB connection is currently established."""
        return self._device is not None and bool(self._device.available)

    async def async_connect(self) -> None:
        """Connect (and authenticate) if not already connected."""
        async with self._lock:
            await self._connect_locked()

    async def async_close(self) -> None:
        """Close the connection if open."""
        async with self._lock:
            await self._close_locked()

    async def async_shell(
        self,
        command: str,
        timeout: float | None = None,  # noqa: ASYNC109
    ) -> str:
        """Run ``command``; reconnect once if the established connection dropped."""
        limit = self._command_timeout if timeout is None else timeout
        async with self._lock:
            try:
                return await self._shell_once(command, limit)
            except _ConnectionDropped:
                _LOGGER.debug("ADB connection dropped, reconnecting once")
            try:
                return await self._shell_once(command, limit)
            except _ConnectionDropped as err:
                raise TvUnreachableError(str(err)) from err

    async def _shell_once(self, command: str, limit: float) -> str:
        """Run one command, connecting first if necessary."""
        await self._connect_locked()
        device = self._device
        try:
            result = await asyncio.wait_for(
                device.shell(
                    command,
                    transport_timeout_s=limit,
                    read_timeout_s=limit,
                    timeout_s=limit,
                ),
                timeout=limit + _OUTER_TIMEOUT_MARGIN,
            )
        except asyncio.CancelledError:
            await self._close_locked()
            raise
        except Exception as err:
            await self._close_locked()
            classified = _classify(err)
            if classified is None:
                raise
            mapped, retryable = classified
            if retryable:
                raise _ConnectionDropped(str(mapped)) from err
            raise mapped from err
        return str(result)

    async def _connect_locked(self) -> None:
        if self.is_connected:
            return
        await self._close_locked()
        backend = _load_adb_backend()
        signer = None
        if self._key_path is not None:
            signer = await asyncio.to_thread(self._load_signer, backend, self._key_path)
        device = backend.device_cls(
            self._host,
            self._port,
            default_transport_timeout_s=self._connect_timeout,
        )
        try:
            await asyncio.wait_for(
                device.connect(
                    rsa_keys=[signer] if signer is not None else None,
                    transport_timeout_s=self._connect_timeout,
                    auth_timeout_s=self._auth_timeout,
                ),
                timeout=self._connect_timeout + self._auth_timeout + _OUTER_TIMEOUT_MARGIN,
            )
        except asyncio.CancelledError:
            await _close_quietly(device)
            raise
        except Exception as err:
            await _close_quietly(device)
            classified = _classify(err)
            if classified is None:
                raise
            raise classified[0] from err
        self._device = device

    async def _close_locked(self) -> None:
        device, self._device = self._device, None
        if device is not None:
            await _close_quietly(device)

    @staticmethod
    def _load_signer(backend: _AdbBackend, key_path: str | os.PathLike[str]) -> Any:
        """Load the RSA signer, generating a key pair on first use (blocking I/O)."""
        private_path = Path(key_path).expanduser()
        public_path = Path(f"{private_path}.pub")
        if not (private_path.exists() and public_path.exists()):
            private_path.parent.mkdir(parents=True, exist_ok=True)
            backend.keygen(str(private_path))
            private_path.chmod(0o600)
        return backend.signer_cls(public_path.read_text(), private_path.read_text())

"""Shared fakes for the protocol core tests."""

from __future__ import annotations

import inspect
from collections.abc import Awaitable, Callable

from custom_components.teleqontrol.api import TvUnreachableError

Handler = Callable[[str], str | Awaitable[str]]


class FakeTransport:
    """In-memory ``ShellTransport`` whose answers come from a handler callable."""

    def __init__(self, handler: Handler | None = None) -> None:
        self.handler = handler
        self.connected = False
        self.reachable = True
        self.fail_connects = 0
        self.commands: list[str] = []
        self.connect_calls = 0
        self.close_calls = 0

    @property
    def is_connected(self) -> bool:
        return self.connected

    async def async_connect(self) -> None:
        self.connect_calls += 1
        if self.fail_connects > 0:
            self.fail_connects -= 1
            raise TvUnreachableError("TV did not answer")
        if not self.reachable:
            raise TvUnreachableError("TV is off")
        self.connected = True

    async def async_close(self) -> None:
        self.close_calls += 1
        self.connected = False

    async def async_shell(
        self,
        command: str,
        timeout: float | None = None,  # noqa: ASYNC109
    ) -> str:
        if not (self.connected and self.reachable):
            self.connected = False
            raise TvUnreachableError("not connected")
        self.commands.append(command)
        if self.handler is None:
            return ""
        result = self.handler(command)
        if inspect.isawaitable(result):
            return await result
        return result

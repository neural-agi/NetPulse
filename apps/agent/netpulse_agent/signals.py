from __future__ import annotations

import asyncio
import signal
import sys
from collections.abc import Callable
from types import FrameType


class ShutdownSignals:
    """Temporarily route supported process signals to a runtime stop callback."""

    def __init__(
        self,
        loop: asyncio.AbstractEventLoop,
        request_stop: Callable[[], None],
        *,
        platform: str = sys.platform,
    ) -> None:
        self._loop = loop
        self._request_stop = request_stop
        self._platform = platform
        self._previous: dict[signal.Signals, signal.Handlers] = {}

    def install(self) -> None:
        supported = [signal.SIGINT, signal.SIGTERM]
        if self._platform == "win32" and hasattr(signal, "SIGBREAK"):
            supported.append(signal.SIGBREAK)
        try:
            for sig in supported:
                self._previous[sig] = signal.signal(sig, self._handle_signal)
        except BaseException as install_error:
            try:
                self.restore()
            except BaseException as restore_error:
                raise BaseExceptionGroup(
                    "signal installation and rollback failed",
                    [install_error, restore_error],
                ) from None
            raise

    def restore(self) -> None:
        failures = []
        still_installed = {}
        for sig, previous in self._previous.items():
            try:
                signal.signal(sig, previous)
            except BaseException as error:
                failures.append(error)
                still_installed[sig] = previous
        self._previous = still_installed
        if len(failures) == 1:
            raise failures[0]
        if failures:
            raise BaseExceptionGroup("failed to restore signal handlers", failures)

    def _handle_signal(self, _signum: int, _frame: FrameType | None) -> None:
        self._loop.call_soon_threadsafe(self._request_stop)

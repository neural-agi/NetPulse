from __future__ import annotations

import asyncio
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from threading import BoundedSemaphore
from typing import TypeVar

T = TypeVar("T")


class WorkerCapacityError(RuntimeError):
    """Raised when all bounded synchronous worker slots are still occupied."""


class BoundedWorker:
    """Run blocking OS calls without allowing cancelled work to accumulate unboundedly."""

    def __init__(self, *, max_workers: int, thread_name_prefix: str) -> None:
        if max_workers < 1:
            raise ValueError("max_workers must be positive")
        self._slots = BoundedSemaphore(max_workers)
        self._executor = ThreadPoolExecutor(
            max_workers=max_workers, thread_name_prefix=thread_name_prefix
        )

    async def run(self, function: Callable[..., T], /, *args: object) -> T:
        if not self._slots.acquire(blocking=False):
            raise WorkerCapacityError("blocking worker capacity is exhausted")
        try:
            future: Future[T] = self._executor.submit(function, *args)
        except BaseException:
            self._slots.release()
            raise
        future.add_done_callback(lambda _: self._slots.release())
        return await asyncio.wrap_future(future)

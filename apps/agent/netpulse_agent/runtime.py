from __future__ import annotations

import asyncio
import logging
import math
import time
from collections.abc import Awaitable, Callable
from enum import StrEnum

from netpulse_agent.cycle import run_cycle
from netpulse_agent.models import ProbeDefinition, ProbeResult, ProbeStatus


class RuntimeState(StrEnum):
    STARTING = "starting"
    RUNNING = "running"
    STOPPING = "stopping"
    STOPPED = "stopped"


CycleRunner = Callable[..., Awaitable[list[ProbeResult]]]
WaitForStop = Callable[[asyncio.Event, float], Awaitable[None]]
WaitForTask = Callable[[asyncio.Task[None], float], Awaitable[bool]]


async def _wait_for_stop(event: asyncio.Event, delay: float) -> None:
    try:
        await asyncio.wait_for(event.wait(), timeout=delay)
    except TimeoutError:
        pass


async def _wait_for_task(task: asyncio.Task[None], timeout: float) -> bool:
    done, _ = await asyncio.wait({task}, timeout=timeout)
    return task in done


class RuntimeShutdownTimeout(TimeoutError):
    """Raised when a cancelled probe cycle does not finish within the shutdown limit."""


class AgentRuntime:
    """Run sequential probe cycles on a monotonic, skip-missed interval grid."""

    def __init__(
        self,
        definitions: list[ProbeDefinition],
        *,
        concurrency: int = 4,
        interval_seconds: float = 30.0,
        shutdown_timeout_seconds: float = 5.0,
        cycle_runner: CycleRunner = run_cycle,
        monotonic: Callable[[], float] = time.monotonic,
        wait_for_stop: WaitForStop = _wait_for_stop,
        wait_for_task: WaitForTask = _wait_for_task,
        logger: logging.Logger | None = None,
    ) -> None:
        if interval_seconds <= 0:
            raise ValueError("interval_seconds must be positive")
        if shutdown_timeout_seconds <= 0:
            raise ValueError("shutdown_timeout_seconds must be positive")
        if concurrency < 1:
            raise ValueError("concurrency must be positive")
        self.definitions = definitions
        self.concurrency = concurrency
        self.interval_seconds = interval_seconds
        self.shutdown_timeout_seconds = shutdown_timeout_seconds
        self._cycle_runner = cycle_runner
        self._monotonic = monotonic
        self._wait_for_stop = wait_for_stop
        self._wait_for_task = wait_for_task
        self._logger = logger or logging.getLogger(__name__)
        self._stop_event = asyncio.Event()
        self._run_task: asyncio.Task[None] | None = None
        self._active_cycle: asyncio.Task[None] | None = None
        self._shutdown_task: asyncio.Task[None] | None = None
        self._started = False
        self.state = RuntimeState.STOPPED
        self._cycle_number = 0

    async def run(self) -> None:
        if self._started:
            raise RuntimeError("an AgentRuntime instance can only be run once")
        self._started = True
        self._run_task = asyncio.current_task()
        self._set_state(RuntimeState.STARTING)
        try:
            self._set_state(RuntimeState.RUNNING)
            next_deadline = self._monotonic()
            while not self._stop_event.is_set():
                self._cycle_number += 1
                self._active_cycle = asyncio.create_task(
                    self._execute_cycle(self._cycle_number),
                    name=f"netpulse-cycle-{self._cycle_number}",
                )
                if not await self._wait_for_cycle_or_stop(self._active_cycle):
                    break

                next_deadline += self.interval_seconds
                now = self._monotonic()
                if next_deadline < now:
                    missed = math.ceil((now - next_deadline) / self.interval_seconds)
                    next_deadline += missed * self.interval_seconds
                    self._logger.warning(
                        "runtime_cycles_skipped",
                        extra={"missed_cycles": missed, "cycle_number": self._cycle_number},
                    )
                await self._wait_for_stop(
                    self._stop_event, max(0.0, next_deadline - self._monotonic())
                )
            await self._ensure_shutdown()
        except asyncio.CancelledError:
            self.request_stop()
            try:
                await self._ensure_shutdown()
            except RuntimeShutdownTimeout:
                # Preserve cancellation; the failed shutdown is logged and state stays STOPPING.
                pass
            raise
        except RuntimeShutdownTimeout:
            raise
        except BaseException:
            self.request_stop()
            try:
                await self._ensure_shutdown()
            except RuntimeShutdownTimeout:
                self._logger.error("runtime_shutdown_failed_after_runtime_error")
            raise
        finally:
            self._run_task = None

    def request_stop(self) -> None:
        """Synchronously request stop; safe to schedule from a signal callback."""
        if self.state is RuntimeState.STOPPING or (
            self.state is RuntimeState.STOPPED and self._started
        ):
            return
        if self.state is RuntimeState.STOPPED:
            self._stop_event.set()
            return
        self._set_state(RuntimeState.STOPPING)
        self._stop_event.set()
        if self._active_cycle is not None and not self._active_cycle.done():
            self._active_cycle.cancel()

    async def stop(self) -> None:
        self.request_stop()
        if not self._started:
            return
        if asyncio.current_task() is self._active_cycle:
            return
        await self._ensure_shutdown()
        task = self._run_task
        if task is not None and task is not asyncio.current_task():
            await asyncio.shield(task)

    async def _wait_for_cycle_or_stop(self, cycle_task: asyncio.Task[None]) -> bool:
        stop_task = asyncio.create_task(self._stop_event.wait(), name="netpulse-stop-wait")
        try:
            await asyncio.wait({cycle_task, stop_task}, return_when=asyncio.FIRST_COMPLETED)
            if self._stop_event.is_set():
                return False
            await cycle_task
            self._active_cycle = None
            return True
        finally:
            if not stop_task.done():
                stop_task.cancel()
            await asyncio.gather(stop_task, return_exceptions=True)

    async def _ensure_shutdown(self) -> None:
        if self._shutdown_task is None:
            self._set_state(RuntimeState.STOPPING)
            self._shutdown_task = asyncio.create_task(
                self._finish_shutdown(), name="netpulse-shutdown"
            )
        await asyncio.shield(self._shutdown_task)

    async def _finish_shutdown(self) -> None:
        task = self._active_cycle
        if task is not None and not task.done():
            if not task.cancelling():
                task.cancel()
            if not await self._wait_for_task(task, self.shutdown_timeout_seconds):
                self._logger.error(
                    "runtime_shutdown_timeout",
                    extra={
                        "cycle_number": self._cycle_number,
                        "timeout_seconds": self.shutdown_timeout_seconds,
                    },
                )
                task.add_done_callback(self._clear_late_cycle_reference)
                raise RuntimeShutdownTimeout("active cycle did not finish shutdown")
        if task is not None:
            try:
                await task
            except asyncio.CancelledError:
                current = asyncio.current_task()
                if current is not None and current.cancelling():
                    raise
            except BaseException as error:
                self._logger.error(
                    "runtime_cycle_failed_during_shutdown",
                    extra={
                        "cycle_number": self._cycle_number,
                        "error_type": type(error).__name__,
                    },
                    exc_info=(type(error), error, error.__traceback__),
                )
                raise
            finally:
                if task.done() and self._active_cycle is task:
                    self._active_cycle = None
        self._set_state(RuntimeState.STOPPED)

    def _clear_late_cycle_reference(self, task: asyncio.Task[None]) -> None:
        try:
            error = task.exception()
        except asyncio.CancelledError:
            error = None
        try:
            if error is not None:
                self._logger.error(
                    "runtime_cycle_failed_after_shutdown_timeout",
                    extra={
                        "cycle_number": self._cycle_number,
                        "error_type": type(error).__name__,
                    },
                    exc_info=(type(error), error, error.__traceback__),
                )
        finally:
            if self._active_cycle is task:
                self._active_cycle = None

    async def _execute_cycle(self, cycle_number: int) -> None:
        started = self._monotonic()
        self._logger.info("runtime_cycle_started", extra={"cycle_number": cycle_number})
        try:
            results = await self._cycle_runner(self.definitions, concurrency=self.concurrency)
        except asyncio.CancelledError:
            self._logger.info("runtime_cycle_cancelled", extra={"cycle_number": cycle_number})
            raise
        except Exception as error:
            self._logger.error(
                "runtime_cycle_failed",
                extra={
                    "cycle_number": cycle_number,
                    "duration_ms": (self._monotonic() - started) * 1000,
                    "error_type": type(error).__name__,
                },
                exc_info=(type(error), error, error.__traceback__),
            )
            return
        self._logger.info(
            "runtime_cycle_completed",
            extra={
                "cycle_number": cycle_number,
                "duration_ms": (self._monotonic() - started) * 1000,
                "result_count": len(results),
                "failed_count": sum(item.status is ProbeStatus.FAILURE for item in results),
                "unsupported_count": sum(
                    item.status is ProbeStatus.UNSUPPORTED for item in results
                ),
            },
        )

    def _set_state(self, state: RuntimeState) -> None:
        if self.state is state:
            return
        self.state = state
        self._logger.info("runtime_lifecycle", extra={"state": state.value})

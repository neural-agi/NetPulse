from __future__ import annotations

import asyncio
import io
import json
import logging
import signal
import sys
from pathlib import Path

import pytest

from netpulse_agent.cli import main
from netpulse_agent.models import ProbeDefinition, ProbeResult, ProbeStatus, ProbeType
from netpulse_agent.runtime import (
    AgentRuntime,
    RuntimeShutdownTimeout,
    RuntimeState,
    _wait_for_task,
)
from netpulse_agent.signals import ShutdownSignals


def definition() -> ProbeDefinition:
    return ProbeDefinition("local", ProbeType.DNS, "localhost")


class FakeClock:
    def __init__(self, value: float = 0.0) -> None:
        self.value = value

    def __call__(self) -> float:
        return self.value


def success_result() -> ProbeResult:
    return ProbeResult.create(
        probe_type=ProbeType.DNS,
        target_id="local",
        status=ProbeStatus.SUCCESS,
    )


def test_runtime_rejects_invalid_interval_and_concurrency() -> None:
    with pytest.raises(ValueError, match="interval_seconds"):
        AgentRuntime([definition()], interval_seconds=0)
    with pytest.raises(ValueError, match="concurrency"):
        AgentRuntime([definition()], concurrency=0)


@pytest.mark.asyncio
async def test_shutdown_requested_before_runtime_starts_prevents_first_cycle() -> None:
    calls = 0

    async def cycle(definitions, *, concurrency):
        nonlocal calls
        calls += 1
        return []

    runtime = AgentRuntime([definition()], cycle_runner=cycle)
    await runtime.stop()
    await runtime.run()
    assert calls == 0
    assert runtime.state is RuntimeState.STOPPED


@pytest.mark.asyncio
async def test_runtime_starts_immediately_and_transitions_through_lifecycle(caplog) -> None:
    caplog.set_level("INFO", logger="netpulse_agent.runtime")
    clock = FakeClock(12)
    events = []

    async def cycle(definitions, *, concurrency):
        events.append(("cycle", clock.value, concurrency))
        return [success_result()]

    async def wait_then_stop(event, delay):
        events.append(("wait", delay))
        event.set()

    runtime = AgentRuntime(
        [definition()],
        concurrency=3,
        cycle_runner=cycle,
        monotonic=clock,
        wait_for_stop=wait_then_stop,
    )
    assert runtime.state is RuntimeState.STOPPED
    await runtime.run()
    assert events == [("cycle", 12, 3), ("wait", 30.0)]
    assert runtime.state is RuntimeState.STOPPED
    assert [record.state for record in caplog.records if record.message == "runtime_lifecycle"] == [
        "starting",
        "running",
        "stopping",
        "stopped",
    ]
    with pytest.raises(RuntimeError, match="only be run once"):
        await runtime.run()


@pytest.mark.asyncio
async def test_runtime_uses_monotonic_interval_without_cumulative_drift() -> None:
    clock = FakeClock(100)
    starts = []
    waits = 0

    async def cycle(definitions, *, concurrency):
        starts.append(clock.value)
        return []

    async def advance(event, delay):
        nonlocal waits
        waits += 1
        clock.value += delay
        if waits == 3:
            event.set()

    runtime = AgentRuntime(
        [definition()], cycle_runner=cycle, monotonic=clock, wait_for_stop=advance
    )
    await runtime.run()
    assert starts == [100, 130, 160]


@pytest.mark.asyncio
async def test_runtime_never_overlaps_cycles() -> None:
    active = 0
    maximum = 0
    cycles = 0
    waits = 0

    async def cycle(definitions, *, concurrency):
        nonlocal active, maximum, cycles
        active += 1
        maximum = max(maximum, active)
        cycles += 1
        await asyncio.sleep(0)
        active -= 1
        return []

    async def stop_after_next(event, delay):
        nonlocal waits
        waits += 1
        if waits == 3:
            event.set()

    runtime = AgentRuntime([definition()], cycle_runner=cycle, wait_for_stop=stop_after_next)
    await runtime.run()
    assert cycles == 3
    assert maximum == 1
    assert active == 0


@pytest.mark.asyncio
async def test_slow_cycle_skips_expired_slots_without_catch_up() -> None:
    clock = FakeClock()
    starts = []
    waits = []

    async def cycle(definitions, *, concurrency):
        starts.append(clock.value)
        clock.value += 35
        return []

    async def advance(event, delay):
        waits.append(delay)
        clock.value += delay
        if len(waits) == 3:
            event.set()

    runtime = AgentRuntime(
        [definition()], cycle_runner=cycle, monotonic=clock, wait_for_stop=advance
    )
    await runtime.run()
    assert starts == [0, 60, 120]
    assert waits == [25, 25, 25]


@pytest.mark.asyncio
async def test_cycle_exception_is_logged_and_next_cycle_runs(caplog) -> None:
    clock = FakeClock()
    cycles = 0
    waits = 0

    async def cycle(definitions, *, concurrency):
        nonlocal cycles
        cycles += 1
        if cycles == 1:
            raise ValueError("do not expose exception details")
        return []

    async def advance(event, delay):
        nonlocal waits
        waits += 1
        clock.value += delay
        if waits == 2:
            event.set()

    runtime = AgentRuntime(
        [definition()], cycle_runner=cycle, monotonic=clock, wait_for_stop=advance
    )
    await runtime.run()
    assert cycles == 2
    failed = [record for record in caplog.records if record.message == "runtime_cycle_failed"]
    assert len(failed) == 1
    assert failed[0].error_type == "ValueError"
    assert failed[0].exc_info is not None


@pytest.mark.asyncio
async def test_probe_failure_is_counted_without_stopping_runtime(caplog) -> None:
    caplog.set_level("INFO", logger="netpulse_agent.runtime")
    clock = FakeClock()
    cycles = 0

    async def cycle(definitions, *, concurrency):
        nonlocal cycles
        cycles += 1
        status = ProbeStatus.FAILURE if cycles == 1 else ProbeStatus.SUCCESS
        return [
            ProbeResult.create(
                probe_type=ProbeType.DNS,
                target_id="local",
                status=status,
            )
        ]

    async def wait(event, delay):
        clock.value += delay
        if cycles == 2:
            event.set()

    runtime = AgentRuntime([definition()], cycle_runner=cycle, monotonic=clock, wait_for_stop=wait)
    await runtime.run()
    completions = [
        record for record in caplog.records if record.message == "runtime_cycle_completed"
    ]
    assert cycles == 2
    assert [record.failed_count for record in completions] == [1, 0]


@pytest.mark.asyncio
async def test_shutdown_during_idle_interval_is_idempotent_and_leaves_no_cycle_task() -> None:
    wait_started = asyncio.Event()

    async def cycle(definitions, *, concurrency):
        return []

    async def wait_for_stop(event, delay):
        wait_started.set()
        await event.wait()

    runtime = AgentRuntime([definition()], cycle_runner=cycle, wait_for_stop=wait_for_stop)
    task = asyncio.create_task(runtime.run())
    await wait_started.wait()
    await asyncio.gather(runtime.stop(), runtime.stop(), runtime.stop())
    await task
    assert runtime.state is RuntimeState.STOPPED
    assert not [
        task for task in asyncio.all_tasks() if task.get_name().startswith("netpulse-cycle-")
    ]


@pytest.mark.asyncio
async def test_shutdown_during_active_cycle_cancels_and_awaits_cycle() -> None:
    started = asyncio.Event()
    cleaned = asyncio.Event()

    async def cycle(definitions, *, concurrency):
        started.set()
        try:
            await asyncio.Event().wait()
        finally:
            cleaned.set()
        return []

    runtime = AgentRuntime([definition()], cycle_runner=cycle)
    task = asyncio.create_task(runtime.run())
    await started.wait()
    await runtime.stop()
    await task
    assert cleaned.is_set()
    assert runtime.state is RuntimeState.STOPPED
    assert not [
        task for task in asyncio.all_tasks() if task.get_name().startswith("netpulse-cycle-")
    ]


@pytest.mark.asyncio
async def test_external_cancellation_propagates_after_cycle_cleanup() -> None:
    started = asyncio.Event()
    cleaned = asyncio.Event()

    async def cycle(definitions, *, concurrency):
        started.set()
        try:
            await asyncio.Event().wait()
        finally:
            cleaned.set()
        return []

    runtime = AgentRuntime([definition()], cycle_runner=cycle)
    task = asyncio.create_task(runtime.run())
    await started.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert cleaned.is_set()
    assert runtime.state is RuntimeState.STOPPED


@pytest.mark.asyncio
async def test_fatal_cycle_error_during_shutdown_is_surfaced(caplog) -> None:
    class FatalCycleError(BaseException):
        pass

    started = asyncio.Event()

    async def cycle(definitions, *, concurrency):
        started.set()
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            raise FatalCycleError("fatal cancellation cleanup") from None

    runtime = AgentRuntime([definition()], cycle_runner=cycle)
    run_task = asyncio.create_task(runtime.run())
    await started.wait()
    with pytest.raises(FatalCycleError):
        await runtime.stop()
    with pytest.raises(FatalCycleError):
        await run_task
    assert runtime.state is RuntimeState.STOPPING
    assert runtime._active_cycle is None
    assert any(
        record.getMessage() == "runtime_cycle_failed_during_shutdown" for record in caplog.records
    )


@pytest.mark.asyncio
async def test_shutdown_timeout_keeps_stopping_state_until_late_cycle_finishes() -> None:
    started = asyncio.Event()
    cancellation_started = asyncio.Event()
    release = asyncio.Event()

    async def cycle(definitions, *, concurrency):
        started.set()
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            cancellation_started.set()
            await release.wait()
            raise

    async def report_timeout(task, timeout):
        assert task.cancelling()
        assert timeout == 0.25
        return False

    runtime = AgentRuntime(
        [definition()],
        cycle_runner=cycle,
        wait_for_task=report_timeout,
        shutdown_timeout_seconds=0.25,
    )
    run_task = asyncio.create_task(runtime.run())
    await started.wait()
    with pytest.raises(RuntimeShutdownTimeout):
        await runtime.stop()
    assert cancellation_started.is_set()
    assert runtime.state is RuntimeState.STOPPING
    assert runtime._active_cycle is not None

    release.set()
    with pytest.raises(RuntimeShutdownTimeout):
        await run_task
    await asyncio.sleep(0)
    await asyncio.sleep(0)
    assert runtime.state is RuntimeState.STOPPING
    assert runtime._active_cycle is None


@pytest.mark.asyncio
async def test_late_cycle_exception_is_retrieved_after_shutdown_timeout(caplog) -> None:
    class FatalCycleError(BaseException):
        pass

    started = asyncio.Event()
    release = asyncio.Event()
    loop = asyncio.get_running_loop()
    loop_errors = []
    previous_handler = loop.get_exception_handler()
    loop.set_exception_handler(lambda _loop, context: loop_errors.append(context))

    async def cycle(definitions, *, concurrency):
        started.set()
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            await release.wait()
            raise FatalCycleError("controlled late cycle failure") from None

    async def timeout_without_waiting(task, timeout):
        return False

    runtime = AgentRuntime(
        [definition()], cycle_runner=cycle, wait_for_task=timeout_without_waiting
    )
    run_task = asyncio.create_task(runtime.run())
    try:
        await started.wait()
        with pytest.raises(RuntimeShutdownTimeout):
            await runtime.stop()
        late_task = runtime._active_cycle
        assert late_task is not None
        callback_finished = asyncio.Event()
        late_task.add_done_callback(lambda _task: callback_finished.set())
        release.set()
        with pytest.raises(RuntimeShutdownTimeout):
            await run_task
        await callback_finished.wait()
        assert any(
            record.getMessage() == "runtime_cycle_failed_after_shutdown_timeout"
            and record.error_type == "FatalCycleError"
            for record in caplog.records
        )
        assert runtime.state is RuntimeState.STOPPING
        assert runtime._active_cycle is None
        del late_task
        import gc

        gc.collect()
        assert loop_errors == []
    finally:
        loop.set_exception_handler(previous_handler)


@pytest.mark.asyncio
async def test_two_stop_callers_share_blocked_shutdown_cleanup() -> None:
    started = asyncio.Event()
    cancellation_seen = asyncio.Event()
    release = asyncio.Event()
    cleanup_started = asyncio.Event()

    async def cycle(definitions, *, concurrency):
        started.set()
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            cancellation_seen.set()
            await release.wait()
            raise

    async def wait_for_cycle(task, timeout):
        cleanup_started.set()
        try:
            await task
        except asyncio.CancelledError:
            return True

    runtime = AgentRuntime([definition()], cycle_runner=cycle, wait_for_task=wait_for_cycle)
    run_task = asyncio.create_task(runtime.run())
    await started.wait()
    first_stop = asyncio.create_task(runtime.stop())
    await cleanup_started.wait()
    shutdown_task = runtime._shutdown_task
    second_stop = asyncio.create_task(runtime.stop())
    await asyncio.sleep(0)
    assert runtime._shutdown_task is shutdown_task
    assert cancellation_seen.is_set()
    release.set()
    await asyncio.gather(first_stop, second_stop, run_task)
    assert runtime.state is RuntimeState.STOPPED


@pytest.mark.asyncio
async def test_cancelling_stop_caller_does_not_cancel_shared_cleanup() -> None:
    started = asyncio.Event()
    cancellation_seen = asyncio.Event()
    release = asyncio.Event()
    cleanup_started = asyncio.Event()

    async def cycle(definitions, *, concurrency):
        started.set()
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            cancellation_seen.set()
            await release.wait()
            raise

    async def wait_for_cycle(task, timeout):
        cleanup_started.set()
        try:
            await task
        except asyncio.CancelledError:
            return True

    runtime = AgentRuntime([definition()], cycle_runner=cycle, wait_for_task=wait_for_cycle)
    run_task = asyncio.create_task(runtime.run())
    await started.wait()
    stop_caller = asyncio.create_task(runtime.stop())
    await cleanup_started.wait()
    shutdown_task = runtime._shutdown_task
    stop_caller.cancel()
    with pytest.raises(asyncio.CancelledError):
        await stop_caller
    assert shutdown_task is not None and not shutdown_task.cancelled()
    assert cancellation_seen.is_set()
    release.set()
    await run_task
    assert runtime.state is RuntimeState.STOPPED


@pytest.mark.asyncio
async def test_shutdown_racing_cycle_completion_finishes_without_restart() -> None:
    runtime = None
    cycle_count = 0
    loop = asyncio.get_running_loop()

    async def cycle(definitions, *, concurrency):
        nonlocal cycle_count
        cycle_count += 1
        loop.call_soon(runtime.request_stop)
        return []

    runtime = AgentRuntime([definition()], cycle_runner=cycle)
    await runtime.run()
    assert cycle_count == 1
    assert runtime.state is RuntimeState.STOPPED
    assert runtime._active_cycle is None


@pytest.mark.asyncio
async def test_late_success_after_timeout_does_not_mark_runtime_stopped() -> None:
    started = asyncio.Event()
    release = asyncio.Event()

    async def cycle(definitions, *, concurrency):
        started.set()
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            await release.wait()
            return []

    async def timeout_without_waiting(task, timeout):
        return False

    runtime = AgentRuntime(
        [definition()], cycle_runner=cycle, wait_for_task=timeout_without_waiting
    )
    run_task = asyncio.create_task(runtime.run())
    await started.wait()
    with pytest.raises(RuntimeShutdownTimeout):
        await runtime.stop()
    late_task = runtime._active_cycle
    assert late_task is not None
    callback_finished = asyncio.Event()
    late_task.add_done_callback(lambda _task: callback_finished.set())
    release.set()
    with pytest.raises(RuntimeShutdownTimeout):
        await run_task
    await callback_finished.wait()
    assert late_task is not None and late_task.result() is None
    assert runtime.state is RuntimeState.STOPPING
    assert runtime._active_cycle is None


@pytest.mark.asyncio
async def test_repeated_signals_after_timeout_do_not_repeat_cleanup(monkeypatch) -> None:
    handlers = {}
    started = asyncio.Event()
    release = asyncio.Event()
    cancellations = 0

    def fake_signal(sig, handler):
        handlers[sig] = handler
        return signal.SIG_DFL

    monkeypatch.setattr(signal, "signal", fake_signal)

    async def cycle(definitions, *, concurrency):
        nonlocal cancellations
        started.set()
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            cancellations += 1
            await release.wait()
            return []

    async def timeout_without_waiting(task, timeout):
        return False

    runtime = AgentRuntime(
        [definition()], cycle_runner=cycle, wait_for_task=timeout_without_waiting
    )
    shutdown = ShutdownSignals(asyncio.get_running_loop(), runtime.request_stop, platform="darwin")
    shutdown.install()
    try:
        run_task = asyncio.create_task(runtime.run())
        await started.wait()
        handlers[signal.SIGTERM](signal.SIGTERM, None)
        with pytest.raises(RuntimeShutdownTimeout):
            await run_task
        shutdown_task = runtime._shutdown_task
        handlers[signal.SIGINT](signal.SIGINT, None)
        handlers[signal.SIGTERM](signal.SIGTERM, None)
        await asyncio.sleep(0)
        assert runtime._shutdown_task is shutdown_task
        assert cancellations == 1
        release.set()
        await asyncio.sleep(0)
        await asyncio.sleep(0)
        assert runtime.state is RuntimeState.STOPPING
        assert runtime._active_cycle is None
    finally:
        shutdown.restore()


@pytest.mark.asyncio
async def test_real_asyncio_wait_timeout_returns_without_cancelling_task() -> None:
    task = asyncio.create_task(asyncio.Event().wait())
    try:
        assert await _wait_for_task(task, 0.001) is False
        assert not task.done()
        assert not task.cancelling()
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)


@pytest.mark.asyncio
@pytest.mark.parametrize("platform", ["darwin", "linux", "win32"])
async def test_signal_handlers_use_portable_signal_api(monkeypatch, platform) -> None:
    handlers = {}
    restored = {}
    original = {}
    requested = asyncio.Event()
    supported = [signal.SIGINT, signal.SIGTERM]
    if platform == "win32" and hasattr(signal, "SIGBREAK"):
        supported.append(signal.SIGBREAK)
    for index, sig in enumerate(supported):
        original[sig] = lambda _signum, _frame, value=index: value

    def fake_signal(sig, handler):
        if handler == shutdown._handle_signal:
            handlers[sig] = handler
            return original[sig]
        restored[sig] = handler
        return signal.SIG_DFL

    monkeypatch.setattr(signal, "signal", fake_signal)
    shutdown = ShutdownSignals(asyncio.get_running_loop(), requested.set, platform=platform)
    shutdown.install()
    assert set(handlers) == set(supported)
    handlers[signal.SIGTERM](signal.SIGTERM, None)
    await asyncio.wait_for(requested.wait(), 1)
    shutdown.restore()
    assert set(shutdown._previous) == set()
    assert restored == original


def test_partial_signal_installation_failure_restores_installed_handler(monkeypatch) -> None:
    def original_int(_signum, _frame):
        return None

    calls = []

    def fake_signal(sig, handler):
        calls.append((sig, handler))
        if sig == signal.SIGTERM and handler != original_int:
            raise OSError("cannot install handler")
        if sig == signal.SIGINT and handler == shutdown._handle_signal:
            return original_int
        return signal.SIG_DFL

    monkeypatch.setattr(signal, "signal", fake_signal)
    shutdown = ShutdownSignals(asyncio.new_event_loop(), lambda: None, platform="darwin")
    try:
        with pytest.raises(OSError, match="cannot install"):
            shutdown.install()
        assert calls[-1] == (signal.SIGINT, original_int)
        assert shutdown._previous == {}
    finally:
        shutdown._loop.close()


def test_signal_restore_attempts_remaining_handlers_after_failure(monkeypatch) -> None:
    old_handlers = {
        signal.SIGINT: lambda _signum, _frame: "old-int",
        signal.SIGTERM: lambda _signum, _frame: "old-term",
    }
    attempted_restores = []
    fail_int_restore = True

    def fake_signal(sig, handler):
        nonlocal fail_int_restore
        if handler == shutdown._handle_signal:
            return old_handlers[sig]
        attempted_restores.append(sig)
        if sig is signal.SIGINT and fail_int_restore:
            raise OSError("cannot restore SIGINT")
        return signal.SIG_DFL

    monkeypatch.setattr(signal, "signal", fake_signal)
    shutdown = ShutdownSignals(asyncio.new_event_loop(), lambda: None, platform="darwin")
    try:
        shutdown.install()
        with pytest.raises(OSError, match="cannot restore SIGINT"):
            shutdown.restore()
        assert attempted_restores == [signal.SIGINT, signal.SIGTERM]
        assert set(shutdown._previous) == {signal.SIGINT}
        fail_int_restore = False
        shutdown.restore()
        assert shutdown._previous == {}
    finally:
        shutdown._loop.close()


@pytest.mark.asyncio
async def test_repeated_signals_share_one_shutdown_cleanup(monkeypatch) -> None:
    import netpulse_agent.signals as signal_module

    handlers = {}
    cleanup_count = 0
    started = asyncio.Event()

    def fake_signal(sig, handler):
        handlers[sig] = handler
        return signal.SIG_DFL

    monkeypatch.setattr(signal, "signal", fake_signal)

    async def cycle(definitions, *, concurrency):
        nonlocal cleanup_count
        started.set()
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            cleanup_count += 1
            await asyncio.sleep(0)
            raise

    runtime = AgentRuntime([definition()], cycle_runner=cycle)
    shutdown = signal_module.ShutdownSignals(
        asyncio.get_running_loop(), runtime.request_stop, platform="darwin"
    )
    shutdown.install()
    run_task = asyncio.create_task(runtime.run())
    try:
        await started.wait()
        handlers[signal.SIGTERM](signal.SIGTERM, None)
        handlers[signal.SIGINT](signal.SIGINT, None)
        await run_task
        assert cleanup_count == 1
        assert runtime.state is RuntimeState.STOPPED
        assert runtime._shutdown_task is not None
        assert runtime._shutdown_task.done()
    finally:
        shutdown.restore()


def test_existing_one_shot_cli_keeps_json_array(monkeypatch, capsys, tmp_path: Path) -> None:
    import netpulse_agent.cli as cli

    config = tmp_path / "targets.toml"
    config.write_text("unused", encoding="utf-8")
    expected = success_result()

    async def one_cycle(definitions, *, concurrency):
        return [expected]

    monkeypatch.setattr(cli, "run_cycle", one_cycle)
    monkeypatch.setattr(cli, "load_targets", lambda path: ([definition()], 4))
    monkeypatch.setattr(sys, "argv", ["netpulse-agent", "run", "--config", str(config)])
    main()
    import json

    assert json.loads(capsys.readouterr().out) == [expected.to_dict()]


def test_monitor_cli_installs_signals_runs_and_restores_handlers(
    monkeypatch, tmp_path: Path
) -> None:
    import netpulse_agent.cli as cli

    config = tmp_path / "targets.toml"
    config.write_text("unused", encoding="utf-8")
    details = {"started": False, "installed": False, "restored": False}

    class FakeRuntime:
        def __init__(self, definitions, *, concurrency, logger):
            self.stop_event = asyncio.Event()

        def request_stop(self):
            self.stop_event.set()

        async def run(self):
            details["started"] = True
            await self.stop_event.wait()

    class FakeSignals:
        def __init__(self, loop, request_stop):
            self.loop = loop
            self.request_stop = request_stop

        def install(self):
            details["installed"] = True
            self.loop.call_soon(self.request_stop)

        def restore(self):
            details["restored"] = True

    monkeypatch.setattr(cli, "load_targets", lambda path: ([definition()], 2))
    monkeypatch.setattr(cli, "AgentRuntime", FakeRuntime)
    monkeypatch.setattr(cli, "ShutdownSignals", FakeSignals)
    monkeypatch.setattr(sys, "argv", ["netpulse-agent", "monitor", "--config", str(config)])
    main()
    assert details == {"started": True, "installed": True, "restored": True}


def test_shutdown_failure_returns_nonzero_and_restores_handlers(
    monkeypatch, tmp_path: Path
) -> None:
    import netpulse_agent.cli as cli

    config = tmp_path / "targets.toml"
    config.write_text("unused", encoding="utf-8")
    details = {"restored": False, "logger_handlers_after": None}
    runtime_loggers = []

    class FakeRuntime:
        def __init__(self, definitions, *, concurrency, logger):
            runtime_loggers.append(logger)

        async def run(self):
            raise RuntimeShutdownTimeout("cycle cleanup timed out")

        def request_stop(self):
            pass

    class FakeSignals:
        def __init__(self, loop, request_stop):
            pass

        def install(self):
            pass

        def restore(self):
            details["restored"] = True

    monkeypatch.setattr(cli, "load_targets", lambda path: ([definition()], 2))
    monkeypatch.setattr(cli, "AgentRuntime", FakeRuntime)
    monkeypatch.setattr(cli, "ShutdownSignals", FakeSignals)
    monkeypatch.setattr(sys, "argv", ["netpulse-agent", "monitor", "--config", str(config)])
    with pytest.raises(SystemExit) as exit_info:
        main()
    assert exit_info.value.code == 1
    assert details["restored"] is True
    assert runtime_loggers[0].handlers == []


def test_runtime_json_logging_ignores_root_handlers_and_emits_safe_traceback(
    monkeypatch, capsys
) -> None:
    import netpulse_agent.cli as cli

    root = logging.getLogger()
    preexisting = logging.StreamHandler(io.StringIO())
    root.addHandler(preexisting)
    runtime_logger, handler = cli._configure_runtime_logging()
    try:
        runtime_logger.info("runtime_cycle_started", extra={"cycle_number": 7})
        try:
            raise ValueError("sensitive configured target should not be logged")
        except ValueError as error:
            runtime_logger.error(
                "runtime_cycle_failed",
                extra={"error_type": type(error).__name__},
                exc_info=(type(error), error, error.__traceback__),
            )
        lines = capsys.readouterr().err.splitlines()
        assert len(lines) == 2
        entries = [json.loads(line) for line in lines]
        assert entries[0]["event"] == "runtime_cycle_started"
        assert entries[0]["cycle_number"] == 7
        assert entries[1]["error_type"] == "ValueError"
        assert entries[1]["traceback"]
        assert "sensitive configured target" not in lines[1]
        assert preexisting.stream.getvalue() == ""
    finally:
        runtime_logger.removeHandler(handler)
        handler.close()
        root.removeHandler(preexisting)


def test_monitor_logs_real_cycle_failure_once_as_safe_json_lines(monkeypatch, capsys) -> None:
    import netpulse_agent.cli as cli

    root = logging.getLogger()
    preexisting = logging.StreamHandler(io.StringIO())
    root.addHandler(preexisting)

    async def failing_cycle(definitions, *, concurrency):
        raise ValueError("private target credentials must not appear")

    async def stop_after_cycle(event, delay):
        event.set()

    def runtime_factory(definitions, *, concurrency, logger):
        return AgentRuntime(
            definitions,
            concurrency=concurrency,
            cycle_runner=failing_cycle,
            wait_for_stop=stop_after_cycle,
            logger=logger,
        )

    class FakeSignals:
        def __init__(self, loop, request_stop):
            pass

        def install(self):
            pass

        def restore(self):
            pass

    monkeypatch.setattr(cli, "AgentRuntime", runtime_factory)
    monkeypatch.setattr(cli, "ShutdownSignals", FakeSignals)
    try:
        asyncio.run(cli._run_monitor([definition()], 1))
        lines = capsys.readouterr().err.splitlines()
        entries = [json.loads(line) for line in lines]
        events = [entry["event"] for entry in entries]
        assert events.count("runtime_cycle_failed") == 1
        assert events.count("runtime_cycle_started") == 1
        assert events.count("runtime_cycle_completed") == 0
        failure = next(entry for entry in entries if entry["event"] == "runtime_cycle_failed")
        assert failure["error_type"] == "ValueError"
        assert failure["traceback"]
        assert "private target credentials" not in "\n".join(lines)
        assert "raise ValueError" not in "\n".join(lines)
        assert preexisting.stream.getvalue() == ""
    finally:
        root.removeHandler(preexisting)


def test_monitor_preserves_runtime_error_when_signal_restore_also_fails(monkeypatch) -> None:
    import netpulse_agent.cli as cli

    class FakeRuntime:
        def __init__(self, definitions, *, concurrency, logger):
            pass

        def request_stop(self):
            pass

        async def run(self):
            raise ValueError("original runtime failure")

    class FakeSignals:
        def __init__(self, loop, request_stop):
            pass

        def install(self):
            pass

        def restore(self):
            raise OSError("signal restoration failure")

    monkeypatch.setattr(cli, "AgentRuntime", FakeRuntime)
    monkeypatch.setattr(cli, "ShutdownSignals", FakeSignals)
    with pytest.raises(BaseExceptionGroup) as error_group:
        asyncio.run(cli._run_monitor([definition()], 1))
    assert len(error_group.value.exceptions) == 2
    assert isinstance(error_group.value.exceptions[0], ValueError)
    assert isinstance(error_group.value.exceptions[1], OSError)

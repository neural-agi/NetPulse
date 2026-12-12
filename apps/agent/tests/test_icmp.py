import asyncio
import ctypes

import pytest

from netpulse_agent.models import ProbeDefinition, ProbeStatus, ProbeType
from netpulse_agent.platform.icmp_adapter import (
    AdapterFailure,
    AdapterUnsupported,
    EchoReply,
    _unix_echo,
    _windows_echo,
    build_unix_ping_args,
    parse_ping_rtt,
)
from netpulse_agent.probes.icmp import IcmpProbe


@pytest.mark.parametrize(("system", "expected_wait"), [("darwin", "1200"), ("linux", "1")])
def test_unix_adapter_arguments_are_platform_specific(system, expected_wait) -> None:
    assert build_unix_ping_args(system, "/sbin/ping", "host.example", 1.2) == [
        "/sbin/ping",
        "-n",
        "-c",
        "1",
        "-W",
        expected_wait,
        "host.example",
    ]


def test_ping_output_parser_uses_numeric_rtt_without_localized_words() -> None:
    assert parse_ping_rtt(b"reply time=12.25 ms") == 12.25
    assert parse_ping_rtt(b"localized reply without numeric timing") is None


@pytest.mark.asyncio
async def test_unix_adapter_uses_exec_args_and_parses_numeric_output(monkeypatch) -> None:
    import netpulse_agent.platform.icmp_adapter as adapter

    class Process:
        returncode = 0

        async def communicate(self):
            return b"reply time=3.25 ms", b""

    invoked = {}

    async def create(*args, **kwargs):
        invoked.update(args=args, kwargs=kwargs)
        return Process()

    monkeypatch.setattr(adapter.sys, "platform", "darwin")
    monkeypatch.setattr(adapter.shutil, "which", lambda name: "/sbin/ping")
    monkeypatch.setattr(adapter.asyncio, "create_subprocess_exec", create)
    reply = await _unix_echo("configured;not-a-shell", 1)
    assert reply.rtt_ms == 3.25
    assert invoked["args"][-1] == "configured;not-a-shell"
    assert "shell" not in invoked["kwargs"]


@pytest.mark.asyncio
async def test_unix_adapter_reports_permission_as_unsupported(monkeypatch) -> None:
    import netpulse_agent.platform.icmp_adapter as adapter

    class Process:
        returncode = 2

        async def communicate(self):
            return b"", b"ping: Operation not permitted"

    async def create(*args, **kwargs):
        return Process()

    monkeypatch.setattr(adapter.sys, "platform", "linux")
    monkeypatch.setattr(adapter.shutil, "which", lambda name: "/usr/bin/ping")
    monkeypatch.setattr(adapter.asyncio, "create_subprocess_exec", create)
    with pytest.raises(AdapterUnsupported, match="permission"):
        await _unix_echo("127.0.0.1", 1)


@pytest.mark.asyncio
async def test_unix_adapter_kills_timed_out_process(monkeypatch) -> None:
    import netpulse_agent.platform.icmp_adapter as adapter

    class Process:
        returncode = None
        killed = False

        async def communicate(self):
            await asyncio.Event().wait()

        def kill(self):
            self.killed = True
            self.returncode = -9

        async def wait(self):
            return self.returncode

    process = Process()

    async def create(*args, **kwargs):
        return process

    monkeypatch.setattr(adapter.sys, "platform", "linux")
    monkeypatch.setattr(adapter.shutil, "which", lambda name: "/usr/bin/ping")
    monkeypatch.setattr(adapter.asyncio, "create_subprocess_exec", create)
    with pytest.raises(AdapterFailure, match="timeout"):
        await _unix_echo("127.0.0.1", 0.01)
    assert process.killed


@pytest.mark.asyncio
async def test_unix_adapter_kills_and_reaps_process_on_cancellation(monkeypatch) -> None:
    import netpulse_agent.platform.icmp_adapter as adapter

    communicating = asyncio.Event()

    class Process:
        returncode = None
        killed = False
        waited = False

        async def communicate(self):
            communicating.set()
            await asyncio.Event().wait()

        def kill(self):
            self.killed = True
            self.returncode = -9

        async def wait(self):
            self.waited = True
            return self.returncode

    process = Process()

    async def create(*args, **kwargs):
        return process

    monkeypatch.setattr(adapter.sys, "platform", "darwin")
    monkeypatch.setattr(adapter.shutil, "which", lambda name: "/sbin/ping")
    monkeypatch.setattr(adapter.asyncio, "create_subprocess_exec", create)
    task = asyncio.create_task(_unix_echo("127.0.0.1", 1))
    await communicating.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert process.killed and process.waited


@pytest.mark.asyncio
async def test_icmp_cancellation_stops_before_next_attempt() -> None:
    entered = asyncio.Event()
    active = 0

    async def echo(host, timeout):
        nonlocal active
        active += 1
        entered.set()
        try:
            await asyncio.Event().wait()
        finally:
            active -= 1

    task = asyncio.create_task(
        IcmpProbe(attempts=10, echo=echo).run(
            ProbeDefinition("cancel", ProbeType.ICMP, "127.0.0.1")
        )
    )
    await entered.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert active == 0


def test_windows_adapter_selection_is_isolated(monkeypatch) -> None:
    import netpulse_agent.platform.icmp_adapter as adapter

    def fake_windows(host, timeout):
        return EchoReply(3.0)

    monkeypatch.setattr(adapter.sys, "platform", "win32")
    monkeypatch.setattr(adapter, "_windows_echo", fake_windows)
    assert asyncio.run(adapter.echo_once("configured-host", 1)).rtt_ms == 3.0


@pytest.mark.asyncio
async def test_windows_icmp_cancellation_keeps_late_worker_bounded(monkeypatch) -> None:
    import threading

    import netpulse_agent.platform.icmp_adapter as adapter
    from netpulse_agent.platform.bounded_worker import BoundedWorker

    started = threading.Event()
    release = threading.Event()
    finished = threading.Event()

    def blocking_echo(host, timeout):
        started.set()
        release.wait()
        finished.set()
        return EchoReply(4.0)

    monkeypatch.setattr(adapter.sys, "platform", "win32")
    monkeypatch.setattr(adapter, "_windows_echo", blocking_echo)
    monkeypatch.setattr(
        adapter, "_WINDOWS_ICMP_WORKER", BoundedWorker(max_workers=1, thread_name_prefix="test")
    )
    task = asyncio.create_task(adapter.echo_once("configured-host", 1))
    try:
        assert await asyncio.to_thread(started.wait, 1)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        with pytest.raises(AdapterFailure, match="worker_busy"):
            await adapter.echo_once("configured-host", 1)
        release.set()
        assert await asyncio.to_thread(finished.wait, 1)
        assert (await adapter.echo_once("configured-host", 1)).rtt_ms == 4.0
    finally:
        release.set()


def test_windows_ip_helper_adapter_reads_reply_and_closes_handle(monkeypatch) -> None:
    class Function:
        def __init__(self, callback):
            self.callback = callback

        def __call__(self, *args):
            return self.callback(*args)

    class Options(ctypes.Structure):
        _fields_ = [
            ("ttl", ctypes.c_ubyte),
            ("tos", ctypes.c_ubyte),
            ("flags", ctypes.c_ubyte),
            ("options_size", ctypes.c_ubyte),
            ("options_data", ctypes.c_void_p),
        ]

    class Reply(ctypes.Structure):
        _fields_ = [
            ("address", ctypes.c_uint32),
            ("status", ctypes.c_uint32),
            ("round_trip_time", ctypes.c_uint32),
            ("data_size", ctypes.c_uint16),
            ("reserved", ctypes.c_uint16),
            ("data", ctypes.c_void_p),
            ("options", Options),
        ]

    closed = []
    reply = Reply(status=0, round_trip_time=7)

    def send_echo(*args):
        ctypes.memmove(args[5], ctypes.byref(reply), ctypes.sizeof(reply))
        return 1

    class Api:
        IcmpCreateFile = Function(lambda: 42)
        IcmpSendEcho = Function(send_echo)
        IcmpCloseHandle = Function(lambda handle: closed.append(handle))

    monkeypatch.setattr(ctypes, "WinDLL", lambda *args, **kwargs: Api(), raising=False)
    result = _windows_echo("127.0.0.1", 1)
    assert result.rtt_ms == 7
    assert closed == [42]


@pytest.mark.asyncio
async def test_icmp_order_loss_and_success_rule() -> None:
    outcomes = iter([EchoReply(3.0), AdapterFailure("no_reply"), EchoReply(8.0)])
    calls = []

    async def echo(host, timeout):
        calls.append(host)
        value = next(outcomes)
        if isinstance(value, Exception):
            raise value
        return value

    probe = IcmpProbe(attempts=3, deadline_seconds=2, echo=echo)
    result = await probe.run(ProbeDefinition("target", ProbeType.ICMP, "configured.example"))
    assert result.status is ProbeStatus.SUCCESS
    assert [attempt.sequence for attempt in result.attempts] == [1, 2, 3]
    assert [attempt.rtt_ms for attempt in result.attempts] == [3.0, None, 8.0]
    assert result.to_dict()["attempts_performed"] == 3
    assert result.packet_loss_fraction == pytest.approx(1 / 3)
    assert calls == ["configured.example"] * 3


@pytest.mark.asyncio
async def test_icmp_zero_replies_is_failure_and_attempts_do_not_overlap() -> None:
    active = 0
    maximum = 0

    async def echo(host, timeout):
        nonlocal active, maximum
        active += 1
        maximum = max(maximum, active)
        await asyncio.sleep(0)
        active -= 1
        raise AdapterFailure("no_reply")

    result = await IcmpProbe(attempts=4, deadline_seconds=2, echo=echo).run(
        ProbeDefinition("target", ProbeType.ICMP, "configured.example")
    )
    assert result.status is ProbeStatus.FAILURE
    assert result.packet_loss_fraction == 1
    assert maximum == 1


@pytest.mark.asyncio
async def test_icmp_deadline_marks_remaining_attempts_unperformed() -> None:
    now = 0.0

    def monotonic():
        return now

    async def echo(host, timeout):
        nonlocal now
        now += 1
        return EchoReply(2.0)

    result = await IcmpProbe(
        attempts=10, deadline_seconds=2.5, attempt_timeout_seconds=1, echo=echo, monotonic=monotonic
    ).run(ProbeDefinition("target", ProbeType.ICMP, "configured.example"))
    assert len(result.attempts) == 3
    assert result.attempts_planned == 10
    assert result.deadline_reached is True
    assert result.status is ProbeStatus.SUCCESS


@pytest.mark.asyncio
async def test_icmp_enforces_per_attempt_timeout_and_preserves_all_actual_attempts() -> None:
    calls = 0

    async def slow_echo(host, timeout):
        nonlocal calls
        calls += 1
        assert timeout == pytest.approx(0.01)
        await asyncio.Event().wait()

    result = await IcmpProbe(
        attempts=3,
        deadline_seconds=1,
        attempt_timeout_seconds=0.01,
        echo=slow_echo,
    ).run(ProbeDefinition("timeouts", ProbeType.ICMP, "127.0.0.1"))
    assert calls == 3
    assert result.status is ProbeStatus.FAILURE
    assert [attempt.sequence for attempt in result.attempts] == [1, 2, 3]
    assert [attempt.rtt_ms for attempt in result.attempts] == [None, None, None]
    assert result.packet_loss_fraction == 1


@pytest.mark.asyncio
async def test_icmp_unsupported_is_distinct() -> None:
    async def echo(host, timeout):
        raise AdapterUnsupported("permission denied")

    result = await IcmpProbe(echo=echo).run(
        ProbeDefinition("target", ProbeType.ICMP, "configured.example")
    )
    assert result.status is ProbeStatus.UNSUPPORTED


@pytest.mark.asyncio
async def test_icmp_preserves_worker_capacity_error_classification() -> None:
    async def echo(host, timeout):
        raise AdapterFailure("worker_busy")

    result = await IcmpProbe(attempts=1, echo=echo).run(
        ProbeDefinition("busy", ProbeType.ICMP, "127.0.0.1")
    )
    assert result.status is ProbeStatus.FAILURE
    assert result.attempts[0].error == "worker_busy"

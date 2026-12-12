import asyncio
import socket
import threading

import pytest

from netpulse_agent.models import ProbeDefinition, ProbeStatus, ProbeType
from netpulse_agent.platform.bounded_worker import WorkerCapacityError
from netpulse_agent.probes.dns import DnsProbe
from netpulse_agent.probes.http import HttpProbe
from netpulse_agent.probes.tcp import TcpProbe


@pytest.mark.asyncio
async def test_dns_success_uses_injected_resolver(monkeypatch) -> None:
    def getaddrinfo(*args, **kwargs):
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", 0))]

    monkeypatch.setattr(socket, "getaddrinfo", getaddrinfo)
    result = await DnsProbe().run(ProbeDefinition("dns-local", ProbeType.DNS, "example.test"))
    assert result.status is ProbeStatus.SUCCESS
    assert result.resolved_addresses == ("127.0.0.1",)


@pytest.mark.asyncio
async def test_dns_failure_classification(monkeypatch) -> None:
    def getaddrinfo(*args, **kwargs):
        raise socket.gaierror(socket.EAI_NONAME, "name lookup failed")

    monkeypatch.setattr(socket, "getaddrinfo", getaddrinfo)
    result = await DnsProbe().run(ProbeDefinition("dns-bad", ProbeType.DNS, "invalid.test"))
    assert result.status is ProbeStatus.FAILURE
    assert result.error_class == "resolution_error"


@pytest.mark.asyncio
async def test_dns_timeout_is_failure(monkeypatch) -> None:
    release = threading.Event()
    finished = threading.Event()

    def getaddrinfo(*args, **kwargs):
        release.wait()
        finished.set()

    monkeypatch.setattr(socket, "getaddrinfo", getaddrinfo)
    try:
        result = await DnsProbe().run(
            ProbeDefinition("dns-timeout", ProbeType.DNS, "slow.test", timeout_seconds=0.01)
        )
    finally:
        release.set()
        assert await asyncio.to_thread(finished.wait, 1)
    assert result.status is ProbeStatus.FAILURE
    assert result.error_class == "timeout"


@pytest.mark.asyncio
async def test_dns_timed_out_resolvers_remain_bounded_and_late_results_are_ignored(
    monkeypatch,
) -> None:
    import netpulse_agent.probes.dns as dns_probe

    started = threading.Event()
    release = threading.Event()
    finished = threading.Event()
    finished_count = 0
    lock = threading.Lock()
    calls = 0

    def getaddrinfo(*args, **kwargs):
        nonlocal calls, finished_count
        calls += 1
        started.set()
        release.wait()
        try:
            return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("192.0.2.1", 0))]
        finally:
            with lock:
                finished_count += 1
                if finished_count == 4:
                    finished.set()

    monkeypatch.setattr(dns_probe.socket, "getaddrinfo", getaddrinfo)
    definition = ProbeDefinition("slow-dns", ProbeType.DNS, "slow.example", timeout_seconds=0.02)
    try:
        timed_out = []
        for _ in range(4):
            timed_out.append(await DnsProbe().run(definition))
            assert started.is_set()
        assert all(result.error_class == "timeout" for result in timed_out)

        saturated = await DnsProbe().run(definition)
        assert saturated.status is ProbeStatus.FAILURE
        assert saturated.error_class == "resolver_busy"
        assert calls == 4

        release.set()
        assert await asyncio.to_thread(finished.wait, 1)
        recovered = await DnsProbe().run(
            ProbeDefinition("resolved", ProbeType.DNS, "fast.example", timeout_seconds=1)
        )
        assert recovered.status is ProbeStatus.SUCCESS
        assert recovered.resolved_addresses == ("192.0.2.1",)
    finally:
        release.set()


@pytest.mark.asyncio
async def test_dns_cancellation_does_not_publish_late_worker_result(monkeypatch) -> None:
    import netpulse_agent.probes.dns as dns_probe

    started = threading.Event()
    release = threading.Event()
    finished = threading.Event()
    calls = 0

    def getaddrinfo(*args, **kwargs):
        nonlocal calls
        calls += 1
        started.set()
        release.wait()
        try:
            return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("192.0.2.2", 0))]
        finally:
            finished.set()

    monkeypatch.setattr(dns_probe.socket, "getaddrinfo", getaddrinfo)
    task = asyncio.create_task(
        DnsProbe().run(
            ProbeDefinition("cancel-dns", ProbeType.DNS, "cancel.example", timeout_seconds=1)
        )
    )
    try:
        assert await asyncio.to_thread(started.wait, 1)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        release.set()
        assert await asyncio.to_thread(finished.wait, 1)
        assert calls == 1
    finally:
        release.set()


@pytest.mark.asyncio
async def test_tcp_success_and_closed_port_failure() -> None:
    server = await asyncio.start_server(lambda reader, writer: writer.close(), "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    try:
        success = await TcpProbe().run(
            ProbeDefinition("local", ProbeType.TCP, "127.0.0.1", port=port)
        )
        assert success.status is ProbeStatus.SUCCESS
    finally:
        server.close()
        await server.wait_closed()
    failed = await TcpProbe().run(ProbeDefinition("closed", ProbeType.TCP, "127.0.0.1", port=port))
    assert failed.status is ProbeStatus.FAILURE


@pytest.mark.asyncio
async def test_tcp_timeout_is_failure(monkeypatch) -> None:
    import netpulse_agent.probes.tcp as tcp_probe

    async def resolve(host, port):
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", port))]

    async def connect(*args, **kwargs):
        await asyncio.sleep(1)

    monkeypatch.setattr(tcp_probe, "getaddrinfo", resolve)
    monkeypatch.setattr(asyncio, "open_connection", connect)
    result = await TcpProbe().run(
        ProbeDefinition("tcp-timeout", ProbeType.TCP, "127.0.0.1", port=1234, timeout_seconds=0.01)
    )
    assert result.status is ProbeStatus.FAILURE
    assert result.error_class == "timeout"


@pytest.mark.parametrize("probe_type", [ProbeType.TCP, ProbeType.HTTP])
@pytest.mark.asyncio
async def test_tcp_and_http_surface_bounded_resolver_capacity(probe_type, monkeypatch) -> None:
    async def saturated(host, port):
        raise WorkerCapacityError("full")

    if probe_type is ProbeType.TCP:
        import netpulse_agent.probes.tcp as probe_module

        monkeypatch.setattr(probe_module, "getaddrinfo", saturated)
        definition = ProbeDefinition("busy", probe_type, "busy.example", port=443)
        result = await TcpProbe().run(definition)
    else:
        import netpulse_agent.probes.http as probe_module

        monkeypatch.setattr(probe_module, "getaddrinfo", saturated)
        definition = ProbeDefinition(
            "busy", probe_type, "busy.example", url="https://busy.example/"
        )
        result = await HttpProbe().run(definition)
    assert result.status is ProbeStatus.FAILURE
    assert result.error_class == "resolver_busy"


@pytest.mark.asyncio
async def test_http_local_server_does_not_follow_redirect_or_read_body() -> None:
    seen = []

    async def handler(reader, writer):
        request = await reader.readline()
        seen.append(request)
        while await reader.readline() != b"\r\n":
            pass
        writer.write(
            b"HTTP/1.1 302 Found\r\nLocation: http://127.0.0.1:9/\r\nContent-Length: 100\r\n\r\n"
        )
        await writer.drain()
        writer.close()
        await writer.wait_closed()

    server = await asyncio.start_server(handler, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    try:
        definition = ProbeDefinition(
            "local-http", ProbeType.HTTP, "127.0.0.1", url=f"http://127.0.0.1:{port}/health"
        )
        result = await HttpProbe().run(definition)
    finally:
        server.close()
        await server.wait_closed()
    assert seen == [b"HEAD /health HTTP/1.1\r\n"]
    assert result.status is ProbeStatus.SUCCESS
    assert result.http_status_code == 302
    assert result.redirect_not_followed is True
    assert result.error_class is None


@pytest.mark.asyncio
async def test_http_timeout_is_failure_and_cleans_up_connection() -> None:
    connected = asyncio.Event()

    async def handler(reader, writer):
        connected.set()
        try:
            await reader.read()
        finally:
            writer.close()

    server = await asyncio.start_server(handler, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    try:
        result = await HttpProbe().run(
            ProbeDefinition(
                "slow-http",
                ProbeType.HTTP,
                "127.0.0.1",
                url=f"http://127.0.0.1:{port}/",
                timeout_seconds=0.02,
            )
        )
        assert connected.is_set()
    finally:
        server.close()
        await server.wait_closed()
    assert result.status is ProbeStatus.FAILURE
    assert result.error_class == "timeout"


@pytest.mark.asyncio
async def test_http_500_is_failure() -> None:
    async def handler(reader, writer):
        await reader.readline()
        while await reader.readline() != b"\r\n":
            pass
        writer.write(b"HTTP/1.1 500 Internal Server Error\r\nContent-Length: 0\r\n\r\n")
        await writer.drain()
        writer.close()

    server = await asyncio.start_server(handler, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    try:
        result = await HttpProbe().run(
            ProbeDefinition(
                "http-500", ProbeType.HTTP, "127.0.0.1", url=f"http://127.0.0.1:{port}/"
            )
        )
    finally:
        server.close()
        await server.wait_closed()
    assert result.status is ProbeStatus.FAILURE
    assert result.http_status_code == 500


@pytest.mark.asyncio
async def test_http_tls_context_verifies_certificates(monkeypatch) -> None:
    import netpulse_agent.probes.http as http_probe

    captured = {}

    async def open_connection(host, port, **kwargs):
        captured.update(kwargs)
        raise OSError("stop before network")

    async def resolve(host, port):
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("192.0.2.10", port))]

    monkeypatch.setattr(http_probe, "getaddrinfo", resolve)
    monkeypatch.setattr(asyncio, "open_connection", open_connection)
    result = await HttpProbe().run(
        ProbeDefinition(
            "tls", ProbeType.HTTP, "example.test", url="https://example.test/", timeout_seconds=1
        )
    )
    assert result.status is ProbeStatus.FAILURE
    assert captured["ssl"].verify_mode == http_probe.ssl.CERT_REQUIRED


@pytest.mark.asyncio
async def test_http_cancellation_closes_open_connection(monkeypatch) -> None:
    opened = asyncio.Event()
    closed = asyncio.Event()

    class Writer:
        def write(self, data):
            pass

        async def drain(self):
            pass

        def close(self):
            closed.set()

        async def wait_closed(self):
            pass

    async def open_connection(*args, **kwargs):
        opened.set()
        return asyncio.StreamReader(), Writer()

    async def read_line(reader):
        await asyncio.Event().wait()

    import netpulse_agent.probes.http as http_probe

    async def resolve(host, port):
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", port))]

    monkeypatch.setattr(http_probe, "getaddrinfo", resolve)
    monkeypatch.setattr(http_probe.asyncio, "open_connection", open_connection)
    monkeypatch.setattr(http_probe, "_read_status", read_line)
    task = asyncio.create_task(
        HttpProbe().run(
            ProbeDefinition("cancel-http", ProbeType.HTTP, "local", url="http://local/")
        )
    )
    await opened.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert closed.is_set()


@pytest.mark.asyncio
async def test_repeated_dns_probes_recover_after_worker_completion(monkeypatch) -> None:
    import netpulse_agent.probes.dns as dns_probe

    calls = 0

    def getaddrinfo(*args, **kwargs):
        nonlocal calls
        calls += 1
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("192.0.2.3", 0))]

    monkeypatch.setattr(dns_probe.socket, "getaddrinfo", getaddrinfo)
    probe = DnsProbe()
    definition = ProbeDefinition("repeat-dns", ProbeType.DNS, "repeat.example")
    results = []
    for _ in range(20):
        results.append(await probe.run(definition))
    assert all(result.status is ProbeStatus.SUCCESS for result in results)
    assert calls == 20

import asyncio
import socket

import pytest

from netpulse_agent.models import ProbeDefinition, ProbeStatus, ProbeType
from netpulse_agent.probes.dns import DnsProbe
from netpulse_agent.probes.http import HttpProbe
from netpulse_agent.probes.tcp import TcpProbe


@pytest.mark.asyncio
async def test_dns_success_uses_injected_resolver(monkeypatch) -> None:
    async def getaddrinfo(*args, **kwargs):
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", 0))]

    monkeypatch.setattr(asyncio.BaseEventLoop, "getaddrinfo", getaddrinfo)
    result = await DnsProbe().run(ProbeDefinition("dns-local", ProbeType.DNS, "example.test"))
    assert result.status is ProbeStatus.SUCCESS
    assert result.resolved_addresses == ("127.0.0.1",)


@pytest.mark.asyncio
async def test_dns_failure_classification(monkeypatch) -> None:
    async def getaddrinfo(*args, **kwargs):
        raise socket.gaierror(socket.EAI_NONAME, "name lookup failed")

    monkeypatch.setattr(asyncio.BaseEventLoop, "getaddrinfo", getaddrinfo)
    result = await DnsProbe().run(ProbeDefinition("dns-bad", ProbeType.DNS, "invalid.test"))
    assert result.status is ProbeStatus.FAILURE
    assert result.error_class == "resolution_error"


@pytest.mark.asyncio
async def test_dns_timeout_is_failure(monkeypatch) -> None:
    async def getaddrinfo(*args, **kwargs):
        await asyncio.sleep(1)

    monkeypatch.setattr(asyncio.BaseEventLoop, "getaddrinfo", getaddrinfo)
    result = await DnsProbe().run(
        ProbeDefinition("dns-timeout", ProbeType.DNS, "slow.test", timeout_seconds=0.01)
    )
    assert result.status is ProbeStatus.FAILURE
    assert result.error_class == "timeout"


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
    async def connect(*args, **kwargs):
        await asyncio.sleep(1)

    monkeypatch.setattr(asyncio, "open_connection", connect)
    result = await TcpProbe().run(
        ProbeDefinition("tcp-timeout", ProbeType.TCP, "127.0.0.1", port=1234, timeout_seconds=0.01)
    )
    assert result.status is ProbeStatus.FAILURE
    assert result.error_class == "timeout"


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

    monkeypatch.setattr(asyncio, "open_connection", open_connection)
    result = await HttpProbe().run(
        ProbeDefinition(
            "tls", ProbeType.HTTP, "example.test", url="https://example.test/", timeout_seconds=1
        )
    )
    assert result.status is ProbeStatus.FAILURE
    assert captured["ssl"].verify_mode == http_probe.ssl.CERT_REQUIRED

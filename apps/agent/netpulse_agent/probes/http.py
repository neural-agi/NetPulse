from __future__ import annotations

import asyncio
import socket
import ssl
import time
from urllib.parse import urlsplit
from uuid import uuid4

from netpulse_agent.models import ProbeDefinition, ProbeResult, ProbeStatus, ProbeType, utc_now
from netpulse_agent.platform.bounded_worker import WorkerCapacityError
from netpulse_agent.platform.resolver import getaddrinfo


class HttpProbe:
    async def run(self, definition: ProbeDefinition) -> ProbeResult:
        observation_id = uuid4()
        measured_at = utc_now()
        started = time.monotonic()
        assert definition.url is not None
        parsed = urlsplit(definition.url)
        if (
            parsed.scheme not in {"http", "https"}
            or not parsed.hostname
            or parsed.username is not None
            or parsed.password is not None
            or parsed.fragment
        ):
            return _result(
                definition,
                observation_id,
                measured_at,
                ProbeStatus.FAILURE,
                "invalid_target",
                None,
                (time.monotonic() - started) * 1000,
            )
        writer: asyncio.StreamWriter | None = None
        try:
            port = parsed.port or (443 if parsed.scheme == "https" else 80)
            tls = ssl.create_default_context() if parsed.scheme == "https" else None
            async with asyncio.timeout(definition.timeout_seconds):
                addresses = await getaddrinfo(parsed.hostname, port)
                reader: asyncio.StreamReader | None = None
                last_error: OSError | None = None
                for family, _, _, _, address in addresses:
                    try:
                        reader, writer = await asyncio.open_connection(
                            address[0],
                            port,
                            family=family,
                            ssl=tls,
                            server_hostname=parsed.hostname if tls else None,
                            limit=64 * 1024,
                        )
                        break
                    except OSError as error:
                        last_error = error
                if reader is None:
                    if last_error is not None:
                        raise last_error
                    raise socket.gaierror(socket.EAI_NONAME, "no addresses returned")
                path = parsed.path or "/"
                if parsed.query:
                    path += f"?{parsed.query}"
                hostname = f"[{parsed.hostname}]" if ":" in parsed.hostname else parsed.hostname
                host_header = hostname if parsed.port is None else f"{hostname}:{parsed.port}"
                writer.write(
                    f"HEAD {path} HTTP/1.1\r\nHost: {host_header}\r\n"
                    "User-Agent: NetPulse-Agent/0.1\r\nConnection: close\r\n\r\n".encode("ascii")
                )
                await writer.drain()
                code = await _read_status(reader)
            # Redirects are deliberately not followed, preventing configured probes from
            # being redirected to an unapproved host.
            return ProbeResult(
                observation_id=observation_id,
                probe_type=ProbeType.HTTP,
                target_id=definition.target_id,
                measured_at=measured_at,
                status=ProbeStatus.SUCCESS if 200 <= code < 400 else ProbeStatus.FAILURE,
                duration_ms=(time.monotonic() - started) * 1000,
                http_status_code=code,
                redirect_not_followed=300 <= code < 400,
            )
        except asyncio.CancelledError:
            raise
        except TimeoutError:
            error_class = "timeout"
        except WorkerCapacityError:
            error_class = "resolver_busy"
        except ssl.SSLError:
            error_class = "tls_error"
        except (OSError, ValueError, asyncio.IncompleteReadError):
            error_class = "connection_error"
        finally:
            if writer is not None:
                writer.close()
                try:
                    await writer.wait_closed()
                except OSError:
                    pass
        return ProbeResult(
            observation_id=observation_id,
            probe_type=ProbeType.HTTP,
            target_id=definition.target_id,
            measured_at=measured_at,
            status=ProbeStatus.FAILURE,
            duration_ms=(time.monotonic() - started) * 1000,
            error_class=error_class,
        )


async def _read_status(reader: asyncio.StreamReader) -> int:
    # Read only the status line; no response headers or body are retained.
    line = await reader.readline()
    parts = line.split(b" ", 2)
    if len(parts) < 2 or not parts[0].startswith(b"HTTP/"):
        raise ValueError("malformed HTTP status line")
    code = int(parts[1])
    if not 100 <= code <= 599:
        raise ValueError("invalid HTTP status code")
    return code


def _result(
    definition: ProbeDefinition,
    observation_id,
    measured_at,
    status: ProbeStatus,
    error_class: str,
    code: int | None,
    duration: float,
) -> ProbeResult:
    return ProbeResult(
        observation_id=observation_id,
        probe_type=ProbeType.HTTP,
        target_id=definition.target_id,
        measured_at=measured_at,
        status=status,
        duration_ms=duration,
        error_class=error_class,
        http_status_code=code,
    )

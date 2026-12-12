from __future__ import annotations

import asyncio
import errno
import socket
import time
from uuid import uuid4

from netpulse_agent.models import ProbeDefinition, ProbeResult, ProbeStatus, ProbeType, utc_now
from netpulse_agent.platform.bounded_worker import WorkerCapacityError
from netpulse_agent.platform.resolver import getaddrinfo


class TcpProbe:
    async def run(self, definition: ProbeDefinition) -> ProbeResult:
        started = time.monotonic()
        observation_id = uuid4()
        measured_at = utc_now()
        writer: asyncio.StreamWriter | None = None
        try:
            async with asyncio.timeout(definition.timeout_seconds):
                addresses = await getaddrinfo(definition.host, definition.port or 0)
                last_error: OSError | None = None
                for family, _, _, _, address in addresses:
                    try:
                        _, writer = await asyncio.open_connection(
                            address[0], definition.port, family=family
                        )
                        break
                    except OSError as error:
                        last_error = error
                if writer is None:
                    if last_error is not None:
                        raise last_error
                    raise socket.gaierror(socket.EAI_NONAME, "no addresses returned")
            status, error_class = ProbeStatus.SUCCESS, None
        except asyncio.CancelledError:
            raise
        except TimeoutError:
            status, error_class = ProbeStatus.FAILURE, "timeout"
        except WorkerCapacityError:
            status, error_class = ProbeStatus.FAILURE, "resolver_busy"
        except OSError as error:
            status, error_class = ProbeStatus.FAILURE, _tcp_error(error)
        finally:
            if writer is not None:
                writer.close()
                try:
                    await writer.wait_closed()
                except OSError:
                    pass
        return ProbeResult(
            observation_id=observation_id,
            probe_type=ProbeType.TCP,
            target_id=definition.target_id,
            measured_at=measured_at,
            status=status,
            duration_ms=(time.monotonic() - started) * 1000,
            error_class=error_class,
        )


def _tcp_error(error: OSError) -> str:
    if error.errno in {errno.ECONNREFUSED, errno.EHOSTUNREACH, errno.ENETUNREACH}:
        return "connection_error"
    return "network_error"

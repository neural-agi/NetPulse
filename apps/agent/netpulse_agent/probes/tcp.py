from __future__ import annotations

import asyncio
import errno
import time
from uuid import uuid4

from netpulse_agent.models import ProbeDefinition, ProbeResult, ProbeStatus, ProbeType, utc_now


class TcpProbe:
    async def run(self, definition: ProbeDefinition) -> ProbeResult:
        started = time.monotonic()
        observation_id = uuid4()
        measured_at = utc_now()
        writer: asyncio.StreamWriter | None = None
        try:
            _, writer = await asyncio.wait_for(
                asyncio.open_connection(definition.host, definition.port),
                timeout=definition.timeout_seconds,
            )
            status, error_class = ProbeStatus.SUCCESS, None
        except asyncio.CancelledError:
            raise
        except TimeoutError:
            status, error_class = ProbeStatus.FAILURE, "timeout"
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

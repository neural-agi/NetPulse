from __future__ import annotations

import asyncio
import socket
import time
from uuid import uuid4

from netpulse_agent.models import ProbeDefinition, ProbeResult, ProbeStatus, ProbeType, utc_now
from netpulse_agent.platform.bounded_worker import WorkerCapacityError
from netpulse_agent.platform.resolver import getaddrinfo


class DnsProbe:
    async def run(self, definition: ProbeDefinition) -> ProbeResult:
        started = time.monotonic()
        observation_id = uuid4()
        measured_at = utc_now()
        try:
            records = await asyncio.wait_for(
                getaddrinfo(definition.host, 0),
                timeout=definition.timeout_seconds,
            )
            addresses = tuple(sorted({record[4][0] for record in records}))
            return ProbeResult(
                observation_id=observation_id,
                probe_type=ProbeType.DNS,
                target_id=definition.target_id,
                measured_at=measured_at,
                status=ProbeStatus.SUCCESS,
                duration_ms=(time.monotonic() - started) * 1000,
                resolved_addresses=addresses,
            )
        except asyncio.CancelledError:
            raise
        except TimeoutError:
            status, error_class = ProbeStatus.FAILURE, "timeout"
        except WorkerCapacityError:
            status, error_class = ProbeStatus.FAILURE, "resolver_busy"
        except socket.gaierror as error:
            status, error_class = ProbeStatus.FAILURE, _dns_error(error)
        except OSError as error:
            status, error_class = ProbeStatus.FAILURE, _dns_error(error)
        return ProbeResult(
            observation_id=observation_id,
            probe_type=ProbeType.DNS,
            target_id=definition.target_id,
            measured_at=measured_at,
            status=status,
            duration_ms=(time.monotonic() - started) * 1000,
            error_class=error_class,
        )


def _dns_error(error: OSError) -> str:
    if isinstance(error, socket.gaierror):
        return "resolution_error"
    return "resolver_error"

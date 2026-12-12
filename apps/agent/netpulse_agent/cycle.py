from __future__ import annotations

import asyncio
import time
from collections.abc import Mapping

from netpulse_agent.models import ProbeDefinition, ProbeResult, ProbeStatus, ProbeType
from netpulse_agent.probes.dns import DnsProbe
from netpulse_agent.probes.http import HttpProbe
from netpulse_agent.probes.icmp import IcmpProbe
from netpulse_agent.probes.tcp import TcpProbe

PROBES = {
    ProbeType.ICMP: IcmpProbe(),
    ProbeType.DNS: DnsProbe(),
    ProbeType.TCP: TcpProbe(),
    ProbeType.HTTP: HttpProbe(),
}


async def run_cycle(
    definitions: list[ProbeDefinition],
    *,
    concurrency: int = 4,
    probes: Mapping[ProbeType, object] = PROBES,
) -> list[ProbeResult]:
    if concurrency < 1:
        raise ValueError("concurrency must be positive")
    keys = [(definition.probe_type, definition.target_id) for definition in definitions]
    if len(keys) != len(set(keys)):
        raise ValueError("duplicate probe definition within cycle")
    semaphore = asyncio.Semaphore(concurrency)

    async def execute(definition: ProbeDefinition) -> ProbeResult:
        async with semaphore:
            probe = probes[definition.probe_type]
            started = time.monotonic()
            try:
                return await asyncio.wait_for(probe.run(definition), definition.timeout_seconds)
            except asyncio.CancelledError:
                raise
            except TimeoutError:
                return ProbeResult.create(
                    probe_type=definition.probe_type,
                    target_id=definition.target_id,
                    status=ProbeStatus.FAILURE,
                    duration_ms=(time.monotonic() - started) * 1000,
                    error_class="timeout",
                )
            except Exception:
                return ProbeResult.create(
                    probe_type=definition.probe_type,
                    target_id=definition.target_id,
                    status=ProbeStatus.FAILURE,
                    duration_ms=(time.monotonic() - started) * 1000,
                    error_class="probe_error",
                )

    tasks = [asyncio.create_task(execute(definition)) for definition in definitions]
    try:
        return await asyncio.gather(*tasks)
    except BaseException:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        raise

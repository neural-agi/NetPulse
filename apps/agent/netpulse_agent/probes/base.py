from __future__ import annotations

from typing import Protocol

from netpulse_agent.models import ProbeDefinition, ProbeResult


class Probe(Protocol):
    async def run(self, definition: ProbeDefinition) -> ProbeResult: ...

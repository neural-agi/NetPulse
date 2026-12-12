from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Callable
from uuid import uuid4

from netpulse_agent.models import (
    AttemptResult,
    ProbeDefinition,
    ProbeResult,
    ProbeStatus,
    ProbeType,
    utc_now,
)
from netpulse_agent.platform.detection import detect_capabilities
from netpulse_agent.platform.icmp_adapter import (
    AdapterFailure,
    AdapterUnsupported,
    EchoReply,
    echo_once,
)

Echo = Callable[[str, float], Awaitable[EchoReply]]


class IcmpProbe:
    def __init__(
        self,
        *,
        attempts: int = 10,
        deadline_seconds: float = 15.0,
        attempt_timeout_seconds: float = 1.2,
        echo: Echo = echo_once,
        monotonic: Callable[[], float] = time.monotonic,
    ) -> None:
        self.attempts = attempts
        self.deadline_seconds = deadline_seconds
        self.attempt_timeout_seconds = attempt_timeout_seconds
        self.echo = echo
        self.monotonic = monotonic

    async def run(self, definition: ProbeDefinition) -> ProbeResult:
        started = self.monotonic()
        deadline = started + self.deadline_seconds
        attempt_results: list[AttemptResult] = []
        observation_id = uuid4()
        measured_at = utc_now()
        for sequence in range(1, self.attempts + 1):
            remaining = deadline - self.monotonic()
            if remaining <= 0:
                break
            attempt_timeout = min(remaining, self.attempt_timeout_seconds)
            try:
                reply = await asyncio.wait_for(
                    self.echo(definition.host, attempt_timeout),
                    timeout=attempt_timeout,
                )
                attempt_results.append(AttemptResult(sequence, True, reply.rtt_ms))
            except AdapterUnsupported as error:
                return ProbeResult(
                    observation_id=observation_id,
                    probe_type=ProbeType.ICMP,
                    target_id=definition.target_id,
                    measured_at=measured_at,
                    status=ProbeStatus.UNSUPPORTED,
                    duration_ms=(self.monotonic() - started) * 1000,
                    error_class=type(error).__name__,
                    platform=detect_capabilities().system,
                    capability=str(error),
                    attempts=tuple(attempt_results),
                    attempts_planned=self.attempts,
                )
            except (AdapterFailure, TimeoutError, OSError) as error:
                attempt_results.append(AttemptResult(sequence, False, None, _error_class(error)))
            except asyncio.CancelledError:
                raise
        reached_deadline = len(attempt_results) < self.attempts
        received = sum(item.succeeded for item in attempt_results)
        return ProbeResult(
            observation_id=observation_id,
            probe_type=ProbeType.ICMP,
            target_id=definition.target_id,
            measured_at=measured_at,
            status=ProbeStatus.SUCCESS if received else ProbeStatus.FAILURE,
            duration_ms=(self.monotonic() - started) * 1000,
            error_class="no_reply" if not received else None,
            platform=detect_capabilities().system,
            capability="icmp",
            attempts=tuple(attempt_results),
            attempts_planned=self.attempts,
            deadline_reached=reached_deadline,
            packet_loss_fraction=(1 - received / len(attempt_results)) if attempt_results else None,
        )


def _error_class(error: Exception) -> str:
    if isinstance(error, TimeoutError):
        return "timeout"
    if isinstance(error, AdapterFailure):
        if str(error) in {"timeout", "resolution_error", "worker_busy"}:
            return str(error)
    return "no_reply"

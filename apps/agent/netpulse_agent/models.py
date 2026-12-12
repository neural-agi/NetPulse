from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any
from urllib.parse import urlsplit
from uuid import UUID, uuid4


class ProbeType(StrEnum):
    ICMP = "icmp"
    DNS = "dns"
    TCP = "tcp"
    HTTP = "http"


class ProbeStatus(StrEnum):
    SUCCESS = "success"
    FAILURE = "failure"
    UNSUPPORTED = "unsupported"
    NOT_OBSERVED = "not_observed"


def utc_now() -> datetime:
    return datetime.now(UTC)


@dataclass(frozen=True, slots=True)
class AttemptResult:
    sequence: int
    succeeded: bool
    rtt_ms: float | None
    error: str | None = None

    def __post_init__(self) -> None:
        if self.sequence < 1:
            raise ValueError("attempt sequence must be positive")
        if self.succeeded != (self.rtt_ms is not None):
            raise ValueError("successful attempts require RTT; lost attempts require null RTT")
        if self.rtt_ms is not None and self.rtt_ms < 0:
            raise ValueError("RTT cannot be negative")

    def to_dict(self) -> dict[str, object]:
        result: dict[str, object] = {
            "sequence": self.sequence,
            "succeeded": self.succeeded,
            "rtt_ms": self.rtt_ms,
        }
        if self.error is not None:
            result["error"] = self.error
        return result


@dataclass(frozen=True, slots=True)
class ProbeDefinition:
    target_id: str
    probe_type: ProbeType
    host: str
    port: int | None = None
    url: str | None = None
    timeout_seconds: float | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.probe_type, ProbeType):
            raise ValueError("probe_type must use the normalized enum")
        if not self.target_id or not self.host:
            raise ValueError("target_id and host are required")
        timeout = self.timeout_seconds
        if timeout is None:
            timeout = 16.0 if self.probe_type is ProbeType.ICMP else 5.0
            object.__setattr__(self, "timeout_seconds", timeout)
        if timeout <= 0:
            raise ValueError("timeout_seconds must be positive")
        if self.probe_type is ProbeType.ICMP and timeout < 15.1:
            raise ValueError("ICMP cycle timeout must allow the 15-second burst deadline")
        if self.probe_type is ProbeType.TCP and not (1 <= (self.port or 0) <= 65535):
            raise ValueError("TCP probes require a valid port")
        if self.probe_type is ProbeType.HTTP and not self.url:
            raise ValueError("HTTP probes require a configured URL")
        if self.probe_type is ProbeType.HTTP and self.url:
            parsed = urlsplit(self.url)
            if parsed.hostname is None or parsed.hostname.casefold() != self.host.casefold():
                raise ValueError("HTTP host must match the configured URL host")


@dataclass(frozen=True, slots=True)
class ProbeResult:
    observation_id: UUID
    probe_type: ProbeType
    target_id: str
    measured_at: datetime
    status: ProbeStatus
    duration_ms: float | None = None
    error_class: str | None = None
    platform: str | None = None
    capability: str | None = None
    resolved_addresses: tuple[str, ...] = ()
    http_status_code: int | None = None
    attempts: tuple[AttemptResult, ...] = ()
    attempts_planned: int | None = None
    deadline_reached: bool = False
    packet_loss_fraction: float | None = None
    redirect_not_followed: bool | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.probe_type, ProbeType) or not isinstance(self.status, ProbeStatus):
            raise ValueError("probe_type and status must use the normalized enums")
        if self.status == ProbeStatus.NOT_OBSERVED:
            raise ValueError("not_observed is server-derived and cannot be an agent result")
        if self.measured_at.tzinfo is None or self.measured_at.utcoffset() is None:
            raise ValueError("measured_at must be timezone-aware")
        object.__setattr__(self, "measured_at", self.measured_at.astimezone(UTC))
        if self.duration_ms is not None and self.duration_ms < 0:
            raise ValueError("duration_ms cannot be negative")
        if self.packet_loss_fraction is not None and not 0 <= self.packet_loss_fraction <= 1:
            raise ValueError("packet loss fraction must be between zero and one")
        if self.attempts_planned is not None:
            if self.attempts_planned < 0 or len(self.attempts) > self.attempts_planned:
                raise ValueError("actual attempts cannot exceed a nonnegative planned count")
        if self.attempts and tuple(item.sequence for item in self.attempts) != tuple(
            range(1, len(self.attempts) + 1)
        ):
            raise ValueError("attempt results must preserve contiguous send order")
        if self.probe_type is ProbeType.ICMP and self.status is ProbeStatus.SUCCESS:
            if not any(attempt.succeeded for attempt in self.attempts):
                raise ValueError("successful ICMP bursts require at least one reply")
        if self.probe_type is ProbeType.ICMP and self.status is ProbeStatus.FAILURE:
            if any(attempt.succeeded for attempt in self.attempts):
                raise ValueError("failed ICMP bursts cannot contain a successful reply")

    @classmethod
    def create(cls, **values: Any) -> ProbeResult:
        return cls(observation_id=uuid4(), measured_at=utc_now(), **values)

    def to_dict(self) -> dict[str, object]:
        value: dict[str, object] = {
            "observation_id": str(self.observation_id),
            "probe_type": self.probe_type.value,
            "target_id": self.target_id,
            "measured_at": self.measured_at.isoformat(),
            "status": self.status.value,
        }
        if self.duration_ms is not None:
            value["duration_ms"] = self.duration_ms
        if self.error_class is not None:
            value["error_class"] = self.error_class
        if self.probe_type is ProbeType.ICMP:
            value.update(
                {
                    "platform": self.platform,
                    "capability": self.capability,
                    "attempts_performed": len(self.attempts),
                    "attempts_planned": self.attempts_planned,
                    "attempts": [attempt.to_dict() for attempt in self.attempts],
                    "deadline_reached": self.deadline_reached,
                }
            )
            if self.packet_loss_fraction is not None:
                value["packet_loss_fraction"] = self.packet_loss_fraction
        elif self.probe_type is ProbeType.DNS:
            if self.resolved_addresses:
                value["resolved_addresses"] = list(self.resolved_addresses)
        elif self.probe_type is ProbeType.HTTP:
            if self.http_status_code is not None:
                value["http_status_code"] = self.http_status_code
            if self.redirect_not_followed is not None:
                value["redirect_not_followed"] = self.redirect_not_followed
        return value

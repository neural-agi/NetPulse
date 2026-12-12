from datetime import UTC, datetime
from uuid import uuid4

import pytest

from netpulse_agent.models import (
    AttemptResult,
    ProbeDefinition,
    ProbeResult,
    ProbeStatus,
    ProbeType,
)


def test_result_uses_aware_utc_timestamp_and_serializes() -> None:
    result = ProbeResult.create(
        probe_type=ProbeType.DNS, target_id="local", status=ProbeStatus.SUCCESS
    )
    rendered = result.to_dict()
    assert rendered["measured_at"].endswith("+00:00")
    assert rendered["observation_id"] == str(result.observation_id)
    assert "resolved_addresses" not in rendered
    assert "attempts" not in rendered
    assert "http_status_code" not in rendered


def test_not_observed_cannot_be_created_by_agent() -> None:
    with pytest.raises(ValueError, match="server-derived"):
        ProbeResult(uuid4(), ProbeType.DNS, "local", datetime.now(), ProbeStatus.NOT_OBSERVED)


def test_naive_timestamp_and_invalid_attempt_are_rejected() -> None:
    with pytest.raises(ValueError, match="timezone-aware"):
        ProbeResult(uuid4(), ProbeType.DNS, "local", datetime.now(), ProbeStatus.SUCCESS)
    with pytest.raises(ValueError, match="require RTT"):
        AttemptResult(1, True, None)


def test_http_definition_host_must_match_its_configured_url() -> None:
    with pytest.raises(ValueError, match="must match"):
        ProbeDefinition(
            "http", ProbeType.HTTP, "approved.example", url="https://other.example/health"
        )


def test_result_timestamp_is_utc() -> None:
    result = ProbeResult(
        uuid4(),
        ProbeType.TCP,
        "local",
        datetime(2026, 1, 1, tzinfo=UTC),
        ProbeStatus.FAILURE,
    )
    assert result.measured_at.tzinfo is UTC

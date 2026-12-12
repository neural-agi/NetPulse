import asyncio
from pathlib import Path

import pytest

from netpulse_agent.config import load_targets
from netpulse_agent.cycle import run_cycle
from netpulse_agent.models import ProbeDefinition, ProbeResult, ProbeStatus, ProbeType


class FakeProbe:
    def __init__(self, active):
        self.active = active

    async def run(self, definition):
        self.active[0] += 1
        self.active[1] = max(self.active[0], self.active[1])
        await asyncio.sleep(0.01)
        self.active[0] -= 1
        return ProbeResult.create(
            probe_type=definition.probe_type,
            target_id=definition.target_id,
            status=ProbeStatus.SUCCESS,
        )


@pytest.mark.asyncio
async def test_cycle_limits_concurrency_and_keeps_definition_order() -> None:
    active = [0, 0]
    definitions = [ProbeDefinition(str(i), ProbeType.DNS, "host") for i in range(6)]
    results = await run_cycle(definitions, concurrency=2, probes={ProbeType.DNS: FakeProbe(active)})
    assert active[1] == 2
    assert [result.target_id for result in results] == [str(i) for i in range(6)]


@pytest.mark.asyncio
async def test_cycle_rejects_duplicate_probe_and_cancels_children() -> None:
    definition = ProbeDefinition("same", ProbeType.DNS, "host")
    with pytest.raises(ValueError, match="duplicate"):
        await run_cycle([definition, definition])

    started = asyncio.Event()
    cancelled = asyncio.Event()

    class WaitProbe:
        async def run(self, definition):
            started.set()
            try:
                await asyncio.Event().wait()
            finally:
                cancelled.set()

    task = asyncio.create_task(run_cycle([definition], probes={ProbeType.DNS: WaitProbe()}))
    await started.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert cancelled.is_set()


@pytest.mark.asyncio
async def test_cycle_timeout_and_unexpected_error_become_per_probe_failures() -> None:
    class BadProbe:
        async def run(self, definition):
            if definition.target_id == "slow":
                await asyncio.sleep(1)
            raise RuntimeError("private exception detail must not be emitted")

    definitions = [
        ProbeDefinition("slow", ProbeType.DNS, "localhost", timeout_seconds=0.01),
        ProbeDefinition("broken", ProbeType.DNS, "localhost"),
    ]
    results = await run_cycle(definitions, probes={ProbeType.DNS: BadProbe()})
    assert [result.error_class for result in results] == ["timeout", "probe_error"]
    assert all(result.status is ProbeStatus.FAILURE for result in results)
    assert all(result.duration_ms is not None for result in results)


def test_config_only_loads_operator_defined_targets(tmp_path: Path) -> None:
    config = tmp_path / "targets.toml"
    config.write_text(
        'concurrency = 2\n[[target]]\ntarget_id="dns-local"\nprobe_type="dns"\nhost="localhost"\n',
        encoding="utf-8",
    )
    targets, concurrency = load_targets(config)
    assert concurrency == 2
    assert targets[0].target_id == "dns-local"


def test_config_rejects_duplicate_and_arbitrary_http_credential(tmp_path: Path) -> None:
    config = tmp_path / "bad.toml"
    config.write_text(
        '[[target]]\ntarget_id="a"\nprobe_type="http"\nhost="x"\nurl="https://u:p@example.test"\n',
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="invalid HTTP target"):
        load_targets(config)

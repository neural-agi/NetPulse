from __future__ import annotations

import argparse
import asyncio
import json
import logging
import sys
import traceback
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from netpulse_agent import __version__
from netpulse_agent.config import load_targets
from netpulse_agent.cycle import run_cycle
from netpulse_agent.models import ProbeType
from netpulse_agent.platform.detection import detect_capabilities
from netpulse_agent.runtime import AgentRuntime, RuntimeShutdownTimeout
from netpulse_agent.signals import ShutdownSignals


class _JsonLogFormatter(logging.Formatter):
    _fields = (
        "state",
        "cycle_number",
        "duration_ms",
        "result_count",
        "failed_count",
        "unsupported_count",
        "missed_cycles",
        "error_type",
        "timeout_seconds",
    )

    def format(self, record: logging.LogRecord) -> str:
        entry: dict[str, object] = {
            "timestamp": datetime.now(UTC).isoformat(),
            "level": record.levelname.lower(),
            "event": record.getMessage(),
        }
        entry.update({key: getattr(record, key) for key in self._fields if hasattr(record, key)})
        if record.exc_info and record.exc_info[2] is not None:
            entry["traceback"] = [
                {
                    "file": Path(frame.filename).name,
                    "line": frame.lineno,
                    "function": frame.name,
                }
                for frame in traceback.extract_tb(record.exc_info[2])
            ]
        return json.dumps(entry, separators=(",", ":"))


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="netpulse-agent")
    parser.add_argument("--version", action="version", version=__version__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("list-probes", help="list supported probe types")
    commands.add_parser("capabilities", help="show host platform capabilities")
    run = commands.add_parser("run", help="run one configured probe cycle")
    run.add_argument(
        "--config", type=Path, required=True, help="operator-owned TOML target configuration"
    )
    monitor = commands.add_parser("monitor", help="run configured probes every 30 seconds")
    monitor.add_argument(
        "--config", type=Path, required=True, help="operator-owned TOML target configuration"
    )
    return parser


def main() -> None:
    args = build_parser().parse_args()
    if args.command == "list-probes":
        print(json.dumps([item.value for item in ProbeType]))
    elif args.command == "capabilities":
        print(json.dumps(asdict(detect_capabilities()), indent=2))
    elif args.command == "run":
        definitions, concurrency = load_targets(args.config)
        results = asyncio.run(run_cycle(definitions, concurrency=concurrency))
        print(json.dumps([result.to_dict() for result in results], indent=2))
    else:
        definitions, concurrency = load_targets(args.config)
        try:
            asyncio.run(_run_monitor(definitions, concurrency))
        except RuntimeShutdownTimeout:
            raise SystemExit(1) from None


def _configure_runtime_logging() -> tuple[logging.Logger, logging.Handler]:
    runtime_logger = logging.getLogger(f"netpulse_agent.monitor.{uuid4().hex}")
    runtime_logger.setLevel(logging.INFO)
    runtime_logger.propagate = False
    handler = logging.StreamHandler(sys.stderr)
    handler.setFormatter(_JsonLogFormatter())
    runtime_logger.addHandler(handler)
    return runtime_logger, handler


async def _run_monitor(definitions, concurrency: int) -> None:
    runtime_logger, handler = _configure_runtime_logging()
    signals = None
    primary_error = None
    try:
        runtime = AgentRuntime(definitions, concurrency=concurrency, logger=runtime_logger)
        signals = ShutdownSignals(asyncio.get_running_loop(), runtime.request_stop)
        signals.install()
        await runtime.run()
    except BaseException as error:
        primary_error = error
        raise
    finally:
        try:
            if signals is not None:
                try:
                    signals.restore()
                except BaseException as restore_error:
                    if primary_error is None:
                        raise
                    raise BaseExceptionGroup(
                        "monitor failed and signal restoration failed",
                        [primary_error, restore_error],
                    ) from None
        finally:
            runtime_logger.removeHandler(handler)
            handler.close()


if __name__ == "__main__":
    main()

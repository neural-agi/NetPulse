from __future__ import annotations

import argparse
import asyncio
import json
from dataclasses import asdict
from pathlib import Path

from netpulse_agent import __version__
from netpulse_agent.config import load_targets
from netpulse_agent.cycle import run_cycle
from netpulse_agent.models import ProbeType
from netpulse_agent.platform.detection import detect_capabilities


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
    return parser


def main() -> None:
    args = build_parser().parse_args()
    if args.command == "list-probes":
        print(json.dumps([item.value for item in ProbeType]))
    elif args.command == "capabilities":
        print(json.dumps(asdict(detect_capabilities()), indent=2))
    else:
        definitions, concurrency = load_targets(args.config)
        results = asyncio.run(run_cycle(definitions, concurrency=concurrency))
        print(json.dumps([result.to_dict() for result in results], indent=2))


if __name__ == "__main__":
    main()

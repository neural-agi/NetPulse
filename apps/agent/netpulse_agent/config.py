from __future__ import annotations

import tomllib
from pathlib import Path

from netpulse_agent.models import ProbeDefinition, ProbeType


def load_targets(path: Path) -> tuple[list[ProbeDefinition], int]:
    with path.open("rb") as file:
        raw = tomllib.load(file)
    concurrency = int(raw.get("concurrency", 4))
    if concurrency < 1:
        raise ValueError("concurrency must be positive")
    definitions = []
    seen: set[tuple[ProbeType, str]] = set()
    for item in raw.get("target", []):
        probe_type = ProbeType(item["probe_type"])
        url = item.get("url")
        if probe_type is ProbeType.HTTP and not _valid_http_url(url or ""):
            raise ValueError(f"invalid HTTP target URL: {item['target_id']}")
        definition = ProbeDefinition(
            target_id=item["target_id"],
            probe_type=probe_type,
            host=item["host"],
            port=item.get("port"),
            url=url,
            timeout_seconds=(float(item["timeout_seconds"]) if "timeout_seconds" in item else None),
        )
        key = (probe_type, definition.target_id)
        if key in seen:
            raise ValueError(f"duplicate configured probe target: {definition.target_id}")
        seen.add(key)
        definitions.append(definition)
    if not definitions:
        raise ValueError("configuration must define at least one [[target]]")
    return definitions, concurrency


def _valid_http_url(url: str) -> bool:
    from urllib.parse import urlsplit

    try:
        parsed = urlsplit(url)
        _ = parsed.port
        return (
            parsed.scheme in {"http", "https"}
            and bool(parsed.hostname)
            and parsed.username is None
            and parsed.password is None
            and not parsed.fragment
        )
    except ValueError:
        return False

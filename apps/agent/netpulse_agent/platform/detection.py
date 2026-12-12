from __future__ import annotations

import ctypes
import platform
import shutil
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class PlatformCapabilities:
    system: str
    release: str
    machine: str
    supported_probe_types: tuple[str, ...]
    icmp_adapter_available: bool
    icmp_detail: str


def detect_capabilities() -> PlatformCapabilities:
    system = platform.system().lower()
    if system == "windows":
        available = hasattr(ctypes, "WinDLL")
        detail = "Windows IP Helper ICMP API" if available else "Windows ICMP API unavailable"
    elif system in {"darwin", "linux"}:
        executable = shutil.which("ping")
        available = executable is not None
        detail = f"ping executable: {executable}" if executable else "ping executable not found"
    else:
        available = False
        detail = "no ICMP adapter for this operating system"
    supported = ["dns", "tcp", "http"]
    if available:
        supported.insert(0, "icmp")
    return PlatformCapabilities(
        system, platform.release(), platform.machine(), tuple(supported), available, detail
    )

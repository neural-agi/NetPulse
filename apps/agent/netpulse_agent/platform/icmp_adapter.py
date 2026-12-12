from __future__ import annotations

import asyncio
import ctypes
import os
import re
import shutil
import socket
import sys
from dataclasses import dataclass

from netpulse_agent.platform.bounded_worker import BoundedWorker, WorkerCapacityError

_WINDOWS_ICMP_WORKER = BoundedWorker(max_workers=4, thread_name_prefix="netpulse-icmp")


class AdapterUnsupported(RuntimeError):
    """Raised when the host cannot perform this measurement."""


class AdapterFailure(RuntimeError):
    """Raised when the ICMP operation ran but did not receive a reply."""


@dataclass(frozen=True, slots=True)
class EchoReply:
    rtt_ms: float


async def echo_once(host: str, timeout_seconds: float) -> EchoReply:
    if sys.platform == "win32":
        try:
            return await _WINDOWS_ICMP_WORKER.run(_windows_echo, host, timeout_seconds)
        except WorkerCapacityError as error:
            raise AdapterFailure("worker_busy") from error
    if sys.platform == "darwin" or sys.platform.startswith("linux"):
        return await _unix_echo(host, timeout_seconds)
    raise AdapterUnsupported("ICMP is unsupported on this operating system")


async def _unix_echo(host: str, timeout_seconds: float) -> EchoReply:
    executable = shutil.which("ping")
    if executable is None:
        raise AdapterUnsupported("ping executable not found")
    args = build_unix_ping_args(sys.platform, executable, host, timeout_seconds)
    env = dict(os.environ, LC_ALL="C")
    try:
        process = await asyncio.create_subprocess_exec(
            *args, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE, env=env
        )
        stdout, stderr = await asyncio.wait_for(process.communicate(), timeout=timeout_seconds)
    except FileNotFoundError as error:
        raise AdapterUnsupported("ping executable not found") from error
    except TimeoutError as error:
        if "process" in locals() and process.returncode is None:
            process.kill()
            await process.wait()
        raise AdapterFailure("timeout") from error
    except asyncio.CancelledError:
        if "process" in locals() and process.returncode is None:
            process.kill()
            await process.wait()
        raise
    rtt = parse_ping_rtt(stdout)
    if any(
        marker in stderr.lower()
        for marker in (b"permission denied", b"operation not permitted", b"access is denied")
    ):
        raise AdapterUnsupported("ICMP permission denied")
    if process.returncode != 0 or rtt is None:
        raise AdapterFailure("no_reply")
    return EchoReply(rtt)


def build_unix_ping_args(
    system: str, executable: str, host: str, timeout_seconds: float
) -> list[str]:
    if system == "darwin":
        wait = str(max(1, int(timeout_seconds * 1000)))
    elif system.startswith("linux"):
        wait = str(max(1, int(timeout_seconds)))
    else:
        raise AdapterUnsupported(f"no Unix ping arguments for {system}")
    return [executable, "-n", "-c", "1", "-W", wait, host]


def parse_ping_rtt(output: bytes) -> float | None:
    match = re.search(rb"time=([0-9]+(?:\.[0-9]+)?)\s*ms", output, re.IGNORECASE)
    return float(match.group(1)) if match else None


def _windows_echo(host: str, timeout_seconds: float) -> EchoReply:
    try:
        address = socket.gethostbyname(host)
        iphlpapi = ctypes.WinDLL("iphlpapi.dll", use_last_error=True)
    except socket.gaierror as error:
        raise AdapterFailure("resolution_error") from error
    except (OSError, AttributeError) as error:
        raise AdapterUnsupported("Windows ICMP API unavailable") from error

    class IpOptionInformation(ctypes.Structure):
        _fields_ = [
            ("ttl", ctypes.c_ubyte),
            ("tos", ctypes.c_ubyte),
            ("flags", ctypes.c_ubyte),
            ("options_size", ctypes.c_ubyte),
            ("options_data", ctypes.c_void_p),
        ]

    class IcmpEchoReply(ctypes.Structure):
        _fields_ = [
            ("address", ctypes.c_uint32),
            ("status", ctypes.c_uint32),
            ("round_trip_time", ctypes.c_uint32),
            ("data_size", ctypes.c_uint16),
            ("reserved", ctypes.c_uint16),
            ("data", ctypes.c_void_p),
            ("options", IpOptionInformation),
        ]

    iphlpapi.IcmpCreateFile.restype = ctypes.c_void_p
    handle = iphlpapi.IcmpCreateFile()
    if handle in (None, ctypes.c_void_p(-1).value):
        raise AdapterUnsupported("Windows ICMP handle could not be created")
    reply_buffer = ctypes.create_string_buffer(ctypes.sizeof(IcmpEchoReply) + 64)
    address_int = int.from_bytes(socket.inet_aton(address), sys.byteorder)
    iphlpapi.IcmpSendEcho.argtypes = [
        ctypes.c_void_p,
        ctypes.c_uint32,
        ctypes.c_void_p,
        ctypes.c_uint16,
        ctypes.c_void_p,
        ctypes.c_void_p,
        ctypes.c_uint32,
        ctypes.c_uint32,
    ]
    iphlpapi.IcmpSendEcho.restype = ctypes.c_uint32
    try:
        count = iphlpapi.IcmpSendEcho(
            handle,
            address_int,
            None,
            0,
            None,
            reply_buffer,
            len(reply_buffer),
            max(1, int(timeout_seconds * 1000)),
        )
        if count < 1:
            if ctypes.get_last_error() == 5:
                raise AdapterUnsupported("Windows ICMP permission denied")
            raise AdapterFailure("no_reply")
        reply = ctypes.cast(reply_buffer, ctypes.POINTER(IcmpEchoReply)).contents
        if reply.status != 0:
            raise AdapterFailure("no_reply")
        return EchoReply(float(reply.round_trip_time))
    finally:
        iphlpapi.IcmpCloseHandle.argtypes = [ctypes.c_void_p]
        iphlpapi.IcmpCloseHandle(handle)

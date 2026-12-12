from __future__ import annotations

import functools
import socket

from netpulse_agent.platform.bounded_worker import BoundedWorker

_RESOLVER_WORKER = BoundedWorker(max_workers=4, thread_name_prefix="netpulse-resolver")


async def getaddrinfo(host: str, port: int, *, socktype: int = socket.SOCK_STREAM):
    """Resolve using a bounded pool so cancellation cannot grow executor work unboundedly."""
    return await _RESOLVER_WORKER.run(
        functools.partial(socket.getaddrinfo, host, port, type=socktype)
    )

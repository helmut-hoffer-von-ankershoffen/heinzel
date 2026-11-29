"""Loopback ports a test may hand to a server it starts later, outside every port the kernel allocates by itself."""

import itertools
import os
import random
import socket
import sys
from pathlib import Path

LOWEST = 20_000
"""Above the registered services most hosts run, below both kernels' default ephemeral ranges."""
BLOCK = 400
"""Ports per xdist worker: disjoint blocks, so two workers of one session never pick the same port."""
_RANGE = Path("/proc/sys/net/ipv4/ip_local_port_range")
_MACOS_EPHEMERAL = 49_152


def ephemeral_range() -> tuple[int, int]:
    """The ports `bind(("127.0.0.1", 0))` and an outgoing connection draw from on this host."""
    if sys.platform == "linux":
        low, high = (int(value) for value in _RANGE.read_text().split())
        return low, high
    return _MACOS_EPHEMERAL, 65_535


def _worker() -> int:
    name = os.environ.get("PYTEST_XDIST_WORKER", "gw0")
    return int(name.removeprefix("gw")) if name.removeprefix("gw").isdecimal() else 0


_offsets = itertools.count(random.SystemRandom().randrange(BLOCK))  # another session on this host starts elsewhere


def unallocated_port() -> int:
    """A free loopback port the kernel never hands out on its own, from this worker's block.

    A port from `bind(0)` is ephemeral: once released, another worker's `bind(0)` or any outgoing connection can take
    it before the server binds it, and the server then waits for the port past every readiness deadline.

    Raises:
        RuntimeError: If this worker's block lies in the ephemeral range or holds no free port.
    """
    low = LOWEST + _worker() * BLOCK
    if low + BLOCK > ephemeral_range()[0]:
        msg = f"Worker block {low}-{low + BLOCK - 1} overlaps the ephemeral ports {ephemeral_range()}."
        raise RuntimeError(msg)
    for _ in range(BLOCK):
        port = low + next(_offsets) % BLOCK
        with socket.socket() as probe:
            try:
                probe.bind(("127.0.0.1", port))
            except OSError:
                continue
        return port
    msg = f"No free loopback port in {low}-{low + BLOCK - 1}."
    raise RuntimeError(msg)

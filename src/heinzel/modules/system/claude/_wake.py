"""The servers a Heinzel used last run before it is asked something, not after (ADR 0197).

To start one takes half a second and more, and the first question of a chat waited for it. Only a server is started
that could be used at once: it is switched on, its program or address is the one that told hz its tools, no sign-in is
missing and nothing went wrong there the last time. One that does not start is forgotten, so that the question itself
tries it again without a pause. A server nobody asks stops after a while, as always.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.system.claude._sign_in_notes",
]

import threading
from typing import Final

from heinzel import HeinzelError
from heinzel.modules.system.claude._connections import FoundConnections
from heinzel.modules.system.claude._models import FoundServer
from heinzel.modules.system.claude._sign_in_notes import place_of
from heinzel.modules.system.claude._sources import Everything, spaces_of

NAME: Final = "mcp-found-wake"
"""How the threads are called that start a server ahead."""


def _is_fit(servers: FoundConnections, found: Everything, server: FoundServer, space: str) -> bool:
    captured = found.scanner.captured.get(server.id)
    if server.status != "found" or captured is None or servers.known(server, captured) is None:
        return False
    if servers.problem(space) is not None or servers.diary.of(place_of(server.id)).fault:
        return False
    try:
        spec = servers.launched(server, found.scanner)
    except HeinzelError:
        return False
    return servers.sign_ins is None or not servers.sign_ins.waits(spec)


def wake(servers: FoundConnections, names: frozenset[str]) -> list[threading.Thread]:
    """Start those of the servers called `names` that could be used at once, each on a thread; nobody waits for them."""
    found = servers.everything()
    on = [server for server in found.servers if server.enabled]
    spaces, _ = spaces_of(on)

    def start(ident: str) -> None:
        try:
            servers.start(ident)
        except HeinzelError:
            servers.stop(ident)  # it is noted what went wrong; only the pause after it is over

    threads: list[threading.Thread] = []
    for server in on:
        space = spaces.get(server.id)
        if space in names and _is_fit(servers, found, server, space):
            thread = threading.Thread(target=start, args=(server.id,), name=NAME, daemon=True)
            thread.start()
            threads.append(thread)
    return threads


__all__ = ["NAME", "wake"]

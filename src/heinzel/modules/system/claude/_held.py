"""What hz holds of one MCP server: the client, the tools, and who said that these are the tools (ADR 0162).

hz remembers what a server offers, so that an answer needs no server for it. What hz remembers is not what the server
says now: a program may have been renewed since. So each connection knows whether its list came from the very client
that runs. A chat goes by the list either way; a run nobody watches calls only by one that did (ADR 0197).

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.system.claude._entry_keys",
    "heinzel.modules.system.claude._offers",
]

import hashlib
import hmac
import threading
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from heinzel.modules.system.claude._entry_keys import without_keys
from heinzel.modules.system.claude._offers import tools_of

if TYPE_CHECKING:
    from heinzel.kernel import FoundMcpTool
    from heinzel.modules.system.claude._client import Client
    from heinzel.modules.system.claude._known_lists import Known
    from heinzel.modules.system.claude._launch import Launch
    from heinzel.modules.system.claude._models import FoundServer
    from heinzel.spec._run_changes import Seal


def stamped(shape: str, key: bytes) -> str:
    """The digest of how a server is started or reached, under `key`."""
    return hmac.new(key, shape.encode(), hashlib.sha256).hexdigest()


def is_same(spec: "Launch", same: "Seal | None") -> bool:
    """Whether `spec` is what the stamp in `same` stands for; without one, any is."""
    return same is None or hmac.compare_digest(stamped(spec.shape, same.key), same.stamp)


def last_words(client: "Client", keys: tuple[str, ...]) -> str:
    """The last a program wrote about itself, without its keys; empty from a client that knows none."""
    said = getattr(client, "last_words", None)
    return without_keys(said(), keys) if said is not None else ""


@dataclass(slots=True)
class Connection:
    """What hz holds for one server: its client while it runs, and what it offers while its entry is unchanged."""

    digest: str
    shape: str = field(default="", repr=False)
    keys: tuple[str, ...] = field(default=(), repr=False)
    connector: str = ""
    """What Claude Code calls it, for a connector of the person's Claude account."""
    client: "Client | None" = None
    known: "Known | None" = None
    heard: "Client | None" = None
    """The client that said `known`; None while hz only remembers it, or asks for it."""
    offered: "tuple[Known, list[FoundMcpTool]] | None" = None
    """The tools made from `known`, so that a turn does not make hundreds anew."""
    stale: bool = False
    """The server said that it offers other tools now, or refused a call."""
    used: float = 0.0
    calls: int = 0
    """How many calls are under way: such a server is not idle."""
    lock: threading.Lock = field(default_factory=threading.Lock)
    """Held while the server is started, asked for its tools or stopped, not while it works."""

    def says(self) -> bool:
        """Whether `known` is what the running server itself said, and it has said nothing else since."""
        return self.client is not None and self.heard is self.client and not self.stale

    def tools(self, server: "FoundServer", space: str) -> "list[FoundMcpTool]":
        """The tools of `server`, made once from what it said."""
        known, made = self.known, self.offered
        if known is None:
            return []
        if made is None or made[0] is not known or (made[1] and made[1][0].namespace != space):
            made = self.offered = (known, tools_of(server, space, known.listing, self.keys))
        return list(made[1])

    def still_offers(self, server: "FoundServer", tool: str, mark: str) -> bool:
        """Whether the running server itself offers `tool` as `mark` stands for it, as one that only looks.

        It waits while the server is asked for its tools, so that no other list slips in between.
        """
        with self.lock:
            rows = [row for row in self.known.listing if row["name"] == tool] if self.known and self.says() else []
            return any(each.mark == mark and each.only_looks for each in tools_of(server, "", rows, self.keys))


__all__ = ["Connection", "is_same", "last_words", "stamped"]

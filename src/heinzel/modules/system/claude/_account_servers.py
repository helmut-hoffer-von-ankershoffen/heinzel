"""The connectors of the Claude account among hz's other MCP servers: which there are, and what is known of each.

Their names and tools come from what hz remembers of the account, so that switching one on asks nobody. What a tool is
for is written down when a Heinzel finds it, and stays until its maker marks it differently (ADR 0216).

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.system.claude._catalogue",
    "heinzel.modules.system.claude._known_lists",
    "heinzel.modules.system.claude._launch",
    "heinzel.modules.system.claude._offers",
]

import threading
from collections.abc import Callable, Sequence
from typing import Any, Final

from heinzel.modules.system.claude._account import AccountHouse, rows_of
from heinzel.modules.system.claude._account_list import SAYS, Account, Connector
from heinzel.modules.system.claude._known_lists import Known, KnownLists
from heinzel.modules.system.claude._launch import NotUsableError
from heinzel.modules.system.claude._models import FoundServer
from heinzel.modules.system.claude._offers import kept_of

KIND: Final = "claude-account"
"""What stands as the type in the entry hz makes for a connector."""
_TOLD: Final = ("description", "inputSchema")


def entry_of(connector: Connector) -> dict[str, Any]:
    """A connector in the form the entries of other servers have; it holds only what makes it this one."""
    return {"type": KIND, "connector": connector.server, "host": connector.host, "place": connector.place}


class AccountServers:
    """What hz's MCP client asks about the connectors."""

    def __init__(self, house: AccountHouse, lists: KnownLists) -> None:
        """`house` runs Claude Code, `lists` remembers what tools are for."""
        self.house, self._lists = house, lists
        self._made: dict[str, tuple[tuple[object, ...], Known]] = {}
        self._lock = threading.Lock()

    def account(self) -> Account:
        """What hz remembers of the account."""
        return self.house.account()

    def look(self, *, opened: bool, then: Callable[[], None]) -> None:
        """Ask the account again beside the answers: once a day, and when the person opens their list."""
        if self.house.is_due(opened=opened):
            self.house.read_beside(then)

    def require(self, name: str, connector: str) -> None:
        """Hold on to one that works in the account.

        Raises:
            NotUsableError: If it does not, in one plain line.
        """
        account = self.account()
        found = account.of(connector)
        if found is not None and found.state == "connected":
            return
        if account.standing != "ok" and (found is None or not found.tools):
            raise NotUsableError(SAYS[account.standing].rstrip("."))
        msg = f"{name} needs a new sign-in in Claude" if found is not None else f"{name} is not in your Claude account"
        if found is not None and found.state == "unreachable":
            msg = f"Claude could not reach {name}. Try again"
        raise NotUsableError(msg)

    def known(self, server: FoundServer, name: str, shape: str) -> Known | None:
        """What the connector `name` offers, as hz remembers it; None if the account has none that works."""
        account = self.account()
        connector = account.of(name)
        if connector is None or not connector.tools:
            return None
        told = self._lists.get(shape)
        stands = (account.taken, told, shape)
        with self._lock:
            made = self._made.get(server.id)
            if made is not None and made[0] == stands:
                return made[1]
            known = Known(_with(rows_of(connector), told), account.taken)
            self._made[server.id] = (stands, known)
            return known

    def heard(self, shape: str, listing: list[dict[str, Any]], now: float) -> Known:
        """What a running session said of a connector, with what is known of its tools already."""
        return Known(_with(listing, self._lists.get(shape)), now)

    def learn(self, name: str, shape: str, tools: Sequence[str], now: float) -> None:
        """Have it written down what these tools are for, and remember it."""
        connector = self.account().of(name)
        if connector is None:
            return
        rows = _with(rows_of(connector), self._lists.get(shape))
        missing = [row["name"] for row in rows if row["name"] in tools and "inputSchema" not in row]
        said = self.house.described(name, missing) if missing else {}
        if said:
            for row in rows:
                row.update(said.get(row["name"], {}))
            self._lists.put(shape, "", kept_of([row for row in rows if "inputSchema" in row], ()), now)


def _with(rows: list[dict[str, Any]], told: Known | None) -> list[dict[str, Any]]:
    """The tools with what is known of those whose marks are the same as when it was written down."""
    before = {row["name"]: row for row in told.listing} if told is not None else {}
    found: list[dict[str, Any]] = []
    for row in rows:
        old = before.get(row["name"], {})
        same = old.get("annotations") == row["annotations"]
        found.append({**row, **({key: old[key] for key in _TOLD if key in old} if same else {})})
    return found


__all__ = ["KIND", "AccountServers", "entry_of"]

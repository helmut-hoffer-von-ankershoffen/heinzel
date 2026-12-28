"""Which MCP servers there are for one person, the connectors of their Claude account among them (ADR 0162, 0216).

`FoundConnections` starts and asks them. Here stands what comes before: the files they are read from, the names they
have among a Heinzel's tools, and what hz learns of a connector's tool.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.system.claude._account",
    "heinzel.modules.system.claude._account_servers",
    "heinzel.modules.system.claude._known_lists",
    "heinzel.modules.system.claude._launch",
    "heinzel.modules.system.claude._left",
    "heinzel.modules.system.claude._models",
    "heinzel.modules.system.claude._offers",
    "heinzel.modules.system.claude._own_list",
    "heinzel.modules.system.claude._scan",
    "heinzel.modules.system.claude._sources",
]

import time
from collections.abc import Callable, Sequence
from contextlib import AbstractContextManager
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING, Any

from heinzel.kernel import FoundMcpServers, FoundMcpTool
from heinzel.modules.system.claude._account import AccountHouse
from heinzel.modules.system.claude._account_servers import AccountServers
from heinzel.modules.system.claude._known_lists import KnownLists
from heinzel.modules.system.claude._launch import shape_of
from heinzel.modules.system.claude._left import note_running, running_beside
from heinzel.modules.system.claude._models import FoundServer
from heinzel.modules.system.claude._offers import tools_of
from heinzel.modules.system.claude._own_list import OwnList
from heinzel.modules.system.claude._scan import Captured, Scanner
from heinzel.modules.system.claude._sources import Everything, OneLook, everything, spaces_of
from heinzel.modules.system.claude._switch import SwitchStore

if TYPE_CHECKING:
    from heinzel.modules.system.claude._remote_sign_ins import SignInBook


class FoundHere(FoundMcpServers):
    """Every MCP server that is set up in one home directory, on or off."""

    def __init__(self, home: Path, store: SwitchStore | None) -> None:
        """Read the servers found in `home`, switched by `store` (none: every server is off)."""
        self.sign_ins: SignInBook | None = None
        self.account: AccountServers | None = None
        """The connectors of the person's Claude account; None where hz may not use them."""
        self._home = home
        self.store = store
        self._note = partial(note_running, running_beside(store.path)) if store is not None else None
        self.now: Callable[[], float] = time.time
        """Tells how old a list of tools is; `clock` measures pauses and idle time."""
        self._folder = store.path.parent if store is not None else None
        self.own = OwnList(self._folder)
        self._lists = KnownLists(self._folder / "lists" if self._folder is not None else None)
        self._problems: dict[str, str] = {}
        self._look = OneLook()

    def use_account(self, **how: Any) -> None:  # noqa: ANN401 - what `AccountHouse` takes, for a test's own program
        """Use the connectors of the person's Claude account from now on."""
        house = AccountHouse(self._home, self._folder, note=self._note, now=self._time, **how)
        house.on = self._connectors_on
        self.account = AccountServers(house, self._lists)

    def _time(self) -> float:
        return self.now()

    def _connectors_on(self) -> list[str]:
        """The connectors that are switched on, as Claude Code calls them."""
        servers, scanner = self._servers()
        return [str(scanner.captured[each.id].entry["connector"]) for each in servers if each.source == "account"]

    # --- what is switched on

    def everything(self) -> Everything:
        """Every server there is, on or off; without a readable switch file every one is off."""
        store, account, signs = self.store, self.account, self.sign_ins

        def waits(address: str) -> bool:
            entry = signs.entry(address) if signs is not None else None
            return entry is not None and (entry.over or (entry.wants and not entry.since))

        def read() -> Everything:
            state = store.read() if store is not None else None
            return everything(self._home, self.own, state, account.account() if account is not None else None, waits)

        return self._look.take(read)

    def one_look(self) -> AbstractContextManager[None]:
        """What is asked inside is answered from one reading of the files."""
        return self._look.on(self.everything)

    def _servers(self) -> tuple[list[FoundServer], Scanner]:
        """The switched-on servers that are not hz itself, and the scanner with their raw entries."""
        found = self.everything()
        return [s for s in found.servers if s.enabled and s.status == "found"], found.scanner

    def _namespaces(self, servers: list[FoundServer]) -> dict[str, str]:
        """Each server's id to its name among the tools; why one has none stands with its problems."""
        names, refused = spaces_of(servers)
        self._problems.update(refused)
        return names

    def _entry(self, namespace: str) -> tuple[FoundServer | None, Captured | None]:
        """The switched-on server of that name in tools, with its raw entry."""
        servers, scanner = self._servers()
        spaces = self._namespaces(servers)
        server = next((server for server in servers if spaces.get(server.id) == namespace), None)
        return server, scanner.captured.get(server.id) if server is not None else None

    # --- what a connector's tool is for (ADR 0216)

    def learn(self, tools: Sequence[FoundMcpTool]) -> None:
        """Have it written down what these tools are for, where hz knows only their names; it may take a while."""
        if self.account is None:
            return
        servers, scanner = self._servers()
        for server in servers:
            wanted = [tool.name for tool in tools if tool.server == server.id and tool.untold]
            captured = scanner.captured.get(server.id)
            if wanted and captured is not None:
                self.account.learn(str(captured.entry["connector"]), shape_of(server, captured), wanted, self.now())

    def told(self, tool: FoundMcpTool) -> FoundMcpTool:
        """The same tool with what hz has learned of it since it was handed out."""
        if not tool.untold:
            return tool
        server, captured = self._entry(tool.namespace)
        if self.account is None or server is None or captured is None or server.source != "account":
            return tool
        known = self.account.known(server, str(captured.entry["connector"]), shape_of(server, captured))
        if known is None:
            return tool
        rows = [row for row in known.listing if row["name"] == tool.name]
        return next(iter(tools_of(server, tool.namespace, rows)), tool)


__all__ = ["FoundHere"]

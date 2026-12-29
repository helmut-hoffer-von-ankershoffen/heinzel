"""Every MCP server a Heinzel may use here: Claude's, Codex's, the account's, the person's own (ADR 0216).

Claude's are found by `_scan`. Codex's settings are read here in the same careful way and stay off until the person
switches one on, for nobody told them yet that hz reads those. What stands on the person's own list was connected or
added by them in hz. A server that is set up twice, in two apps, is one place: the first is used, the others are left
out. A connector of the person's Claude account stays off until they switch it on, too. It is left out where hz reaches
the same place itself: one that is open to everybody, or one the person signed in at with hz.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.system.claude._account_servers",
    "heinzel.modules.system.claude._catalogue",
    "heinzel.modules.system.claude._offers",
    "heinzel.modules.system.claude._own_list",
    "heinzel.modules.system.claude._sign_in_notes",
]

import json
import threading
import tomllib
from collections import Counter
from collections.abc import Callable, Generator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, cast

from heinzel import Check, Status
from heinzel.modules.system.claude._account_list import Account, Connector
from heinzel.modules.system.claude._account_servers import entry_of
from heinzel.modules.system.claude._catalogue import canonical, offer_of
from heinzel.modules.system.claude._models import FoundServer
from heinzel.modules.system.claude._offers import NAME_LIMIT, namespace
from heinzel.modules.system.claude._own_list import OwnList, Places, codex_entry
from heinzel.modules.system.claude._scan import MAX_ENTRIES, OWN, Refused, Scanner, read_inside, shown_name
from heinzel.modules.system.claude._sign_in_notes import place_of
from heinzel.modules.system.claude._switch import SwitchState, apply

LIMIT = 4 * 1024 * 1024
_CODEX_OWN = frozenset({"node_repl"})
"""What Codex sets up for itself and nobody connected."""


@dataclass(frozen=True, slots=True)
class Everything:
    """What was found, with each server's place."""

    scanner: Scanner
    servers: list[FoundServer]
    """Every one but the twins, each switched on or off."""
    places: dict[str, str]
    """The place of each of `servers`, by its id."""
    own: Places
    account: Account = field(default_factory=Account)
    """What hz remembers of the Claude account; an empty one where hz may not ask it."""

    def at(self, place: str) -> FoundServer | None:
        """The server of one place."""
        return next((server for server in self.servers if self.places[server.id] == place), None)


@dataclass(frozen=True, slots=True)
class ServerState:
    """One switched-on server as `status` shows it: no id, so nothing here names a project."""

    name: str
    scope: str
    running: bool
    tools: int
    problem: str | None


def checks_of(rows: list[ServerState]) -> list[Check]:
    """Counts only, so doctor names no server: how many run, and how many can't be used."""
    broken = sum(row.problem is not None for row in rows)
    running = sum(row.running for row in rows)
    if broken:
        return [
            Check(
                name="claude servers",
                status=Status.DEGRADED,
                detail=f"{running} running; {broken} switched-on MCP server(s) can't be used by Heinzels",
                fix="hz system claude list",
                cause="Some of Claude's tools can't be used by Heinzels",
            )
        ]
    return [Check(name="claude servers", status=Status.UP, detail=f"{running} running")]


class OneLook(threading.local):
    """Lets several questions of one thread share one reading of the files, as a turn asks them right after another."""

    held: Everything | None = None

    def take(self, read: Callable[[], Everything]) -> Everything:
        """What was read already in this look, or what `read` finds now."""
        return self.held if self.held is not None else read()

    @contextmanager
    def on(self, read: Callable[[], Everything]) -> Generator[None]:
        """Read once for all that is asked inside.

        Yields:
            Nothing.
        """
        before, self.held = self.held, self.take(read)
        try:
            yield
        finally:
            self.held = before


def everything(
    home: Path,
    own: OwnList,
    state: SwitchState | None,
    account: Account | None = None,
    waits: Callable[[str], bool] = lambda _address: False,
) -> Everything:
    """Read every source; the raw entries stay in the scanner, which the caller lets go.

    `account` is what hz remembers of the Claude account, `waits` says whether a server at an address
    is known to want a sign-in the person has not made with hz.
    """
    scanner = Scanner(home, want=None)
    scanner.scan()
    mine = own.read()
    _codex(scanner)
    for each in mine.mine:
        scanner.add(each.name, {"type": "http", "url": each.address}, home, "hz")
    _connectors(scanner, account, waits)
    on = set(mine.switched_on)
    servers: list[FoundServer] = []
    places: dict[str, str] = {}
    twins: set[str] = set()

    def first(server: FoundServer) -> tuple[bool, bool, bool]:
        """The twin that is used: one that is on, that Claude Code approved, and that the person set up themselves."""
        captured = scanner.captured.get(server.id)
        return not server.enabled, captured is None or not captured.approved, server.scope != "user"

    for server in sorted(apply(scanner.servers, state), key=first):
        twin, place = _same(scanner, server), _place(scanner, server)
        if twin in twins:
            continue
        twins.add(twin)
        # Another entry for the same address, with a name or headers of its own, is a place of its own as well.
        places[server.id] = place if place not in places.values() else place_of(server.id)
        off = (server.source in {"codex", "account"} and places[server.id] not in on) or places[
            server.id
        ] in mine.hidden
        servers.append(server.model_copy(update={"enabled": False}) if off else server)
    order = [server.id for server in scanner.servers]
    named = _told_apart(sorted(servers, key=lambda each: order.index(each.id)))
    return Everything(scanner, named, places, mine, account or Account())


def _connectors(scanner: Scanner, account: Account | None, waits: Callable[[str], bool]) -> None:
    """Add the connectors of the Claude account, except those hz reaches by itself as well.

    Another app's entry for the same address stays what is used, unless it waits for a sign-in the account has.
    """
    for connector in account.connectors if account is not None else []:
        offer = offer_of(connector.place, connector.host)
        works = connector.state == "connected"
        # hz's own sign-in is offered where Claude has none either: one press, and no way round by Claude.
        if offer is not None and not offer.claude and (not offer.signs_in or not works):
            continue
        rivals = {server.id: address for server in scanner.servers if (address := _reaches(scanner, server, connector))}
        if rivals and not (works and all(map(waits, rivals.values()))):
            continue
        scanner.servers = [server for server in scanner.servers if server.id not in rivals]
        scanner.add(connector.name, entry_of(connector), scanner.home, "account")


def _reaches(scanner: Scanner, server: FoundServer, connector: Connector) -> str:
    """The address of a server that is this very connector's; empty for any other."""
    address = _entry(scanner, server).get("url")
    return address if isinstance(address, str) and place_of(canonical(address)) == connector.place else ""


def _entry(scanner: Scanner, server: FoundServer) -> dict[str, Any]:
    captured = scanner.captured.get(server.id)
    return captured.entry if captured is not None else {}


def _place(scanner: Scanner, server: FoundServer) -> str:
    """The place of a server: its address, as it is written, or the entry of a program."""
    if server.source == "account":
        return str(_entry(scanner, server).get("place"))
    address = _entry(scanner, server).get("url")
    return (
        place_of(canonical(address)) if server.transport == "http" and isinstance(address, str) else place_of(server.id)
    )


def _same(scanner: Scanner, server: FoundServer) -> str:
    """What makes two entries the same server for the person: the same name, and all that starts or reaches it."""
    if server.transport != "http" and server.source not in {"code-user", "desktop", "codex", "hz", "account"}:
        return server.id  # each runs in a folder of its own
    entry = _entry(scanner, server)
    said = [canonical(url) if isinstance(url := entry.get("url"), str) else None, entry.get("command")]
    said += [entry.get("args") or [], entry.get("env") or {}, entry.get("headers") or {}]
    return json.dumps([server.name, *said], sort_keys=True, default=str)


_NAMED_HERE = frozenset({"codex", "hz", "account"})
"""The sources whose servers hz may call by another name."""


def _told_apart(servers: list[FoundServer]) -> list[FoundServer]:
    """A server of Codex, of the account or of the own list whose name another one has gets one of its own.

    Two of Claude's with one name stay as they are: hz offers neither, for a tool's name must mean one server.
    """
    taken = {namespace(server.name).lower() for server in servers if server.source not in _NAMED_HERE} | OWN
    named: list[FoundServer] = []
    for server in servers:
        name, count = server.name, 2
        if server.source in _NAMED_HERE:
            while namespace(name).lower() in taken:
                name, count = f"{server.name}-{count}", count + 1
            taken.add(namespace(name).lower())
        named.append(server if name == server.name else server.model_copy(update={"name": name}))
    return named


def _codex(scanner: Scanner) -> None:
    """Add the servers of Codex's own settings, `~/.codex/config.toml`."""
    path = scanner.home / ".codex" / "config.toml"
    if not path.exists():
        return
    try:
        said = tomllib.loads(read_inside(path, scanner.home, LIMIT).decode())
    except (Refused, ValueError, RecursionError) as exc:  # a TOML error is a ValueError; its words repeat the file
        scanner.skip(path, str(exc) if isinstance(exc, Refused) else "not valid TOML")
        return
    named = said.get("mcp_servers")
    for name, given in list(cast("dict[str, object]", named if isinstance(named, dict) else {}).items())[:MAX_ENTRIES]:
        entry = codex_entry(cast("dict[str, Any]", given)) if isinstance(given, dict) else None
        if entry is not None and name not in _CODEX_OWN:
            scanner.add(shown_name(name), entry, path, "codex")


def spaces_of(servers: list[FoundServer]) -> tuple[dict[str, str], dict[str, str]]:
    """Each server's id to its name among the tools, and why another one has none.

    A name two servers share, or hz's own, is refused for all of them: a tool's name must mean one server.
    """
    counts = Counter(namespace(server.name).lower() for server in servers)
    names: dict[str, str] = {}
    refused: dict[str, str] = {}
    for server in servers:
        space = namespace(server.name)
        if not space or len(space) > NAME_LIMIT - 8 or space.lower() in OWN or counts[space.lower()] > 1:
            refused[server.id] = (
                f"{server.name} is not offered: its name is too long, another server's, or hz's own in tool names"
            )
        else:
            names[server.id] = space
    return names, refused


__all__ = ["Everything", "OneLook", "ServerState", "checks_of", "everything", "spaces_of"]

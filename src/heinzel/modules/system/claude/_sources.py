"""Every MCP server a Heinzel may use here: Claude's, Codex's, and those on the person's own list (ADR 0216).

Claude's are found by `_scan`. Codex's settings are read here in the same careful way and stay off until the person
switches one on, for nobody told them yet that hz reads those. What stands on the person's own list was connected or
added by them in hz. A server that is set up twice, in two apps, is one place: the first is used, the others are left
out.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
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
from dataclasses import dataclass
from pathlib import Path
from typing import Any, cast

from heinzel.modules.system.claude._catalogue import canonical
from heinzel.modules.system.claude._models import FoundServer
from heinzel.modules.system.claude._offers import NAME_LIMIT, namespace
from heinzel.modules.system.claude._own_list import OwnList, Places, codex_entry
from heinzel.modules.system.claude._scan import MAX_ENTRIES, OWN, Refused, Scanner, read_inside, shown_name
from heinzel.modules.system.claude._sign_in_notes import place_of
from heinzel.modules.system.claude._switch import SwitchState, apply

LIMIT = 4 * 1024 * 1024


@dataclass(frozen=True, slots=True)
class Everything:
    """What was found, with each server's place."""

    scanner: Scanner
    servers: list[FoundServer]
    """Every one but the twins, each switched on or off."""
    places: dict[str, str]
    """The place of each of `servers`, by its id."""
    own: Places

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


def everything(home: Path, own: OwnList, state: SwitchState | None) -> Everything:
    """Read every source; the raw entries stay in the scanner, which the caller lets go."""
    scanner = Scanner(home, want=None)
    scanner.scan()
    mine = own.read()
    _codex(scanner)
    for each in mine.mine:
        scanner.add(each.name, {"type": "http", "url": each.address}, home, "hz")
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
        off = (server.source == "codex" and places[server.id] not in on) or places[server.id] in mine.hidden
        servers.append(server.model_copy(update={"enabled": False}) if off else server)
    order = [server.id for server in scanner.servers]
    return Everything(scanner, _told_apart(sorted(servers, key=lambda each: order.index(each.id))), places, mine)


def _entry(scanner: Scanner, server: FoundServer) -> dict[str, Any]:
    captured = scanner.captured.get(server.id)
    return captured.entry if captured is not None else {}


def _place(scanner: Scanner, server: FoundServer) -> str:
    """The place of a server: its address, as it is written, or the entry of a program."""
    address = _entry(scanner, server).get("url")
    return (
        place_of(canonical(address)) if server.transport == "http" and isinstance(address, str) else place_of(server.id)
    )


def _same(scanner: Scanner, server: FoundServer) -> str:
    """What makes two entries the same server for the person: the same name, and all that starts or reaches it."""
    if server.transport != "http" and server.source not in {"code-user", "desktop", "codex", "hz"}:
        return server.id  # each runs in a folder of its own
    entry = _entry(scanner, server)
    said = [canonical(url) if isinstance(url := entry.get("url"), str) else None, entry.get("command")]
    said += [entry.get("args") or [], entry.get("env") or {}, entry.get("headers") or {}]
    return json.dumps([server.name, *said], sort_keys=True, default=str)


def _told_apart(servers: list[FoundServer]) -> list[FoundServer]:
    """A server of Codex or of the own list whose name another one has gets one of its own.

    Two of Claude's with one name stay as they are: hz offers neither, for a tool's name must mean one server.
    """
    taken = {namespace(server.name).lower() for server in servers if server.source not in {"codex", "hz"}} | OWN
    named: list[FoundServer] = []
    for server in servers:
        name, count = server.name, 2
        if server.source in {"codex", "hz"}:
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
        if entry is not None:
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


__all__ = ["Everything", "everything", "spaces_of"]

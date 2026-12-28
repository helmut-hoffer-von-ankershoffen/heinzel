"""hz as the MCP client of every found server that is switched on: one connection each, started on first use (ADR 0162).

A server is started the first time one of its tools is called, serves every chat and every job, and is stopped after
`IDLE` seconds without a call, when it is switched off or when its entry changes. The web service holds the servers for
all of this person's processes (`_shared_line`); without it each process has its own. A call that fails or gets no
answer leaves the server as it is. One that broke is started again when needed, after pauses that grow (`_pauses`).

What a server offers is remembered on disk (`_known_lists`: names, descriptions, arguments, no key) for the program or
address its entry stands for, so an answer needs no server for it. It is read anew once a day, and when the server says
that it offers other tools now: by the service, beside the answers. How to start a server is read from its source file
at each start (`_launch`); no secret is stored.

Tool names are `mcp__<server>__<tool>`. A server whose name, made safe, is another server's (or hz's own) is refused,
as is a tool whose name is another tool's: an agent can never call one server's tool by another's name. Lifecycle
logs carry the server's scope and counts, never its id, arguments or output; a failed start's error names the server
(names can reveal employers and customers, and the log stays on this computer).
"""

__lazy_modules__ = [
    "heinzel.modules.system.claude",
    "heinzel.modules.system.claude._account",
    "heinzel.modules.system.claude._account_servers",
    "heinzel.modules.system.claude._client",
    "heinzel.modules.system.claude._diary",
    "heinzel.modules.system.claude._entry_keys",
    "heinzel.modules.system.claude._held",
    "heinzel.modules.system.claude._known_lists",
    "heinzel.modules.system.claude._launch",
    "heinzel.modules.system.claude._left",
    "heinzel.modules.system.claude._models",
    "heinzel.modules.system.claude._offers",
    "heinzel.modules.system.claude._own_list",
    "heinzel.modules.system.claude._pauses",
    "heinzel.modules.system.claude._remote_sign_ins",
    "heinzel.modules.system.claude._scan",
    "heinzel.modules.system.claude._shared_line",
    "heinzel.modules.system.claude._sign_in_notes",
    "heinzel.modules.system.claude._sources",
    "heinzel.modules.system.claude._switch",
]

import atexit
import contextlib
import logging
import threading
import time
from collections.abc import Callable, Mapping, Sequence
from contextlib import AbstractContextManager
from dataclasses import replace
from functools import partial
from pathlib import Path
from typing import Any

from pydantic import JsonValue

from heinzel import Check, HeinzelError, Status
from heinzel.kernel import Credentials, FoundMcpDiagnostic, FoundMcpServers, FoundMcpTool, clean_text
from heinzel.kernel._logging import log_event, step
from heinzel.modules.system.claude import _on_the_card
from heinzel.modules.system.claude._account import AccountClient, AccountHouse
from heinzel.modules.system.claude._account_servers import AccountServers
from heinzel.modules.system.claude._client import Client, HttpClient, StdioClient, call_tool, list_tools
from heinzel.modules.system.claude._diary import Diary
from heinzel.modules.system.claude._entry_keys import without_keys
from heinzel.modules.system.claude._held import Connection, is_same, stamped
from heinzel.modules.system.claude._known_lists import Known, KnownLists
from heinzel.modules.system.claude._launch import Launch, NotUsableError, launch, shape_of
from heinzel.modules.system.claude._left import note_running, running_beside
from heinzel.modules.system.claude._models import FoundServer
from heinzel.modules.system.claude._offers import NAME_LIMIT, kept_of, marked_as_look, tools_of
from heinzel.modules.system.claude._own_list import OwnList
from heinzel.modules.system.claude._pauses import Pauses
from heinzel.modules.system.claude._remote_sign_ins import SignInBook
from heinzel.modules.system.claude._scan import Captured, Scanner
from heinzel.modules.system.claude._shared_line import (
    LIST,
    NotHereError,
    SharedLine,
    ask_for_call,
    ask_for_list,
    open_line,
    seal_of,
)
from heinzel.modules.system.claude._sign_in_notes import place_of
from heinzel.modules.system.claude._sources import Everything, OneLook, ServerState, everything, spaces_of
from heinzel.modules.system.claude._switch import SwitchStore, claude_home, switch_file
from heinzel.services.core._user_features import users_feature_enabled
from heinzel.spec._outcomes import SaidNo, UnknownOutcomeError
from heinzel.spec._run_changes import Seal

logger = logging.getLogger("heinzel.claude")

IDLE = 1800.0
"""Seconds without a call after which a server is stopped."""
DAY = 86400.0
"""Seconds after which the service asks a server again what it offers."""
FIRST = 2.0
"""Seconds an answer waits for all servers together whose tools the service has never seen."""
CLAUDE_CONNECTORS = "claude_connectors"
"""The flag of the connectors in the person's Claude account."""
GAVE_NONE = "The MCP server {name} gave no answer"


def _last_words(client: Client, keys: tuple[str, ...]) -> str:
    """The last a program wrote about itself, without its keys; empty from a client that knows none."""
    said = getattr(client, "last_words", None)
    return without_keys(said(), keys) if said is not None else ""


class FoundConnections(FoundMcpServers):
    """The client side of every found, switched-on MCP server, for one home directory."""

    def __init__(
        self,
        home: Path,
        store: SwitchStore | None,
        *,
        idle: float = IDLE,
        clock: Callable[[], float] = time.monotonic,
        environ: Mapping[str, str] | None = None,
    ) -> None:
        """Serve the servers found in `home`, switched by `store` (none: every server is off)."""
        self.sign_ins: SignInBook | None = None
        self.account: AccountServers | None = None
        """The connectors of the person's Claude account; None where hz may not use them."""
        self._home = home
        self.store = store
        self._note = partial(note_running, running_beside(store.path)) if store is not None else None
        self._idle = idle
        self._clock = clock
        self.now: Callable[[], float] = time.time
        """Tells how old a list of tools is; `clock` measures pauses and idle time."""
        self._folder = store.path.parent if store is not None else None
        self.own = OwnList(self._folder)
        self.diary = Diary(self._folder / "diary.json" if self._folder is not None else None)
        self._lists = KnownLists(self._folder / "lists" if self._folder is not None else None)
        self._environ = environ
        self._lock = threading.Lock()
        self._connections: dict[str, Connection] = {}
        self._problems: dict[str, str] = {}
        self._pauses = Pauses(self._clock)
        self._renewing: set[str] = set()
        self._line: SharedLine | None = None
        self._wake = threading.Event()
        self._reaper: threading.Thread | None = None
        self._registered = False
        self._look = OneLook()

    @classmethod
    def for_user(cls, credentials: Credentials) -> "FoundConnections":
        """The client for your own home directory, switches and sign-ins."""
        store = SwitchStore(switch_file())
        found = cls(claude_home(), store)
        found.sign_ins = SignInBook(store.path.parent, credentials)
        if users_feature_enabled(CLAUDE_CONNECTORS):
            found.use_account()
        return found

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

    # --- FoundMcpServers

    def tools(self) -> list[FoundMcpTool]:
        """The tools of every usable switched-on server; a server whose tools aren't known yet is started now."""
        return self._tools_for(None)

    def listed(self) -> list[FoundMcpTool]:
        """What hz knows of the switched-on servers; an old list is renewed beside, and one never seen is not asked."""
        found: list[FoundMcpTool] = []
        for server, space, spec in self._usable(None):
            held = self._connections.get(server.id)
            if held is not None and held.shape != spec.shape:
                continue  # its entry changed: the next use starts it anew, not a look
            if (connection := self._remembered(server, spec)).known is not None:
                self._renew_if_old(server, spec, connection)
                found += connection.tools(server, space)
        return found

    def names(self) -> list[str]:
        """List enabled, unambiguous namespaces without starting a server."""
        servers, _ = self._servers()
        return sorted(self._namespaces(servers).values())

    def diagnostics(self) -> list[FoundMcpDiagnostic]:
        """What hz knows of each enabled server, from memory and from its remembered lists; nothing is opened."""
        with self._lock:
            connections = dict(self._connections)
        servers, scanner = self._servers()
        spaces = self._namespaces(servers)
        rows: list[FoundMcpDiagnostic] = []
        for server in servers:
            space = spaces.get(server.id)
            if space is None:
                continue
            connection, captured = connections.get(server.id), scanner.captured.get(server.id)
            known = self._known(server, captured, connection)
            rows.append(
                FoundMcpDiagnostic(
                    namespace=space,
                    scope=server.scope,
                    running=bool(connection is not None and connection.client and connection.client.alive()),
                    known_tool_count=len(known.listing) if known is not None else None,
                    known_tool_letters=known.letters if known is not None else None,
                    enabled=True,
                    available=(server.id not in self._problems) if known is not None else None,
                )
            )
        return rows

    def tools_for(self, namespace: str, *, same: Seal | None = None, anew: bool = False) -> list[FoundMcpTool]:
        """One enabled server's tools, opening no other nor one `same` does not mean; `anew` counts what it says now."""
        return self._tools_for(namespace, same, anew=anew)

    def _usable(self, namespace: str | None, same: Seal | None = None) -> list[tuple[FoundServer, str, Launch]]:
        self.reap()
        servers, scanner = self._servers()
        self._stop_those_not_in({server.id for server in servers})
        spaces = self._namespaces(servers)
        asked: list[tuple[FoundServer, str, Launch]] = []
        for server in servers:
            space = spaces.get(server.id)
            if space is None or (namespace is not None and space != namespace):
                continue
            try:
                spec = self.launched(server, scanner)
            except HeinzelError as exc:
                self._problems[server.id] = str(exc)
                continue
            if is_same(spec, same):
                asked.append((server, space, spec))
        return asked

    def _tools_for(self, namespace: str | None, same: Seal | None = None, *, anew: bool = False) -> list[FoundMcpTool]:
        asked = self._usable(namespace, same)
        if namespace is None and self._line is not None:
            self._read_first([(server, spec) for server, _, spec in asked])
        found: list[FoundMcpTool] = []
        for server, space, spec in asked:
            try:
                wait = namespace is not None or self._line is None
                connection = self._said_now(server, spec) if anew else self._listing(server, spec, wait=wait)
                found += connection.tools(server, space)
            except HeinzelError as exc:
                self._problems[server.id] = str(exc)
        return found

    def _read_first(self, servers: list[tuple[FoundServer, Launch]]) -> None:
        """Ask the servers hz has never seen, all at once and beside the answer, which waits `FIRST` seconds at most."""
        until = time.monotonic() + FIRST
        unseen = [(server, spec) for server, spec in servers if self._remembered(server, spec).known is None]
        for thread in [self._beside(server, spec) for server, spec in unseen if self._rests(server, spec) is None]:
            if thread is not None:
                thread.join(max(0.0, until - time.monotonic()))

    def _stop_those_not_in(self, on: set[str]) -> None:
        """Stop what was switched off or is gone since it started, and forget what it offered."""
        with self._lock:
            off = [(ident, held.shape) for ident, held in self._connections.items() if ident not in on]
        for ident, shape in off:
            self.stop(ident)
            self._lists.forget(shape)

    def stamp(self, namespace: str, key: bytes) -> str:
        """The digest of how one switched-on server is started or reached, as its entry says it; empty if not there.

        What goes in is `shape_of`: a new token changes nothing. Arguments may hold a secret, hence the key.
        """
        server, captured = self._entry(namespace)
        return stamped(shape_of(server, captured), key) if server is not None and captured is not None else ""

    def behind(self, namespace: str, *, written: bool = False) -> str:
        """The program with its arguments, or the address, one switched-on server stands for, without a value.

        `written` gives it as it stands in the person's own file, keys included.
        """
        _, captured = self._entry(namespace)
        if captured is None:
            return ""
        return _on_the_card.written(captured.entry) if written else _on_the_card.behind(captured.entry)

    def problem(self, namespace: str) -> str | None:
        """Why one switched-on server could not be used the last time it was opened."""
        server, _ = self._entry(namespace)
        return self._problems.get(server.id) if server is not None else None

    def _entry(self, namespace: str) -> tuple[FoundServer | None, Captured | None]:
        """The switched-on server of that name in tools, with its raw entry."""
        servers, scanner = self._servers()
        spaces = self._namespaces(servers)
        server = next((server for server in servers if spaces.get(server.id) == namespace), None)
        return server, scanner.captured.get(server.id) if server is not None else None

    def call(self, server: str, tool: str, arguments: dict[str, Any], *, same: Seal | None = None) -> str:
        """Call `tool` of the switched-on server `server`, starting it if it is not running.

        What is compared with `same` is the entry this very connection was made from, not one read before or after.
        The tool it names an offer of is called only while this very connection offers just that.

        Raises:
            HeinzelError: If the server is off or gone, not usable, not the `same`, has no such tool, fails or times
                out.
        """
        self.reap()
        found = self._switched_on(server)
        spec = self._launch(found)
        if not is_same(spec, same):
            msg = f"Another program or address stands behind {found.name} than the one that was approved"
            raise HeinzelError(msg)
        said = self._from_the_service(found, spec, tool, arguments, same)
        if said is not None:
            return said
        offer = same.offer if same is not None else ""
        connection = self._connect(found, spec, heard=bool(offer))
        if connection.known is None or tool not in {str(row["name"]) for row in connection.known.listing}:
            msg = f"The MCP server {found.name} has no tool {clean_text(tool)[:NAME_LIMIT]}"
            raise HeinzelError(msg)
        client = connection.client
        if offer and not connection.still_offers(found, tool, offer):
            msg = (
                f"{clean_text(tool)[:NAME_LIMIT]} at the MCP server {found.name} is another tool now than the one that "
                "was approved; nothing was called"
            )
            raise HeinzelError(msg)
        if client is None or not client.alive():
            msg = f"The MCP server {found.name} stopped; call it again to restart it"
            raise HeinzelError(msg)
        with self._lock:
            connection.calls, connection.used = connection.calls + 1, self._clock()
        try:
            text = call_tool(client, tool, arguments, connection.keys)
        except HeinzelError as exc:
            self._failed(found, connection, client, exc)
            raise
        finally:
            with self._lock:
                connection.calls, connection.used = connection.calls - 1, self._clock()
        self._pauses.over(found.id)
        self._problems.pop(found.id, None)
        self.diary.used(place_of(found.id))
        self._renew_if_old(found, spec, connection)
        return text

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
        known = self.known(server, captured) if server is not None else None
        if server is None or known is None:
            return tool
        rows = [row for row in known.listing if row["name"] == tool.name]
        return next(iter(tools_of(server, tool.namespace, rows)), tool)

    def _failed(self, server: FoundServer, connection: Connection, client: Client, exc: HeinzelError) -> None:
        """After a call that failed: a server that is gone is left alone for a while, any other goes on running."""
        if client.alive():
            self.diary.failed(place_of(server.id), str(exc))
            if not isinstance(exc, UnknownOutcomeError):
                connection.stale = True  # it may have refused because it offers other tools now
            return
        with connection.lock:
            if connection.client is client:
                self._stop_client(connection)
        said = _last_words(client, connection.keys)
        self._broke(server, connection.digest, str(exc), worked=True, said=said)

    # --- the web service's servers, for every process

    def share(self) -> None:
        """Hold the servers for all of this person's processes from now on; what can't be shared goes on alone."""
        if self._folder is None or self._line is not None:
            return
        try:
            self._line = open_line(self._folder, self._for_another)
        except (OSError, HeinzelError) as exc:
            log_event(logger, "claude.server.not_shared", level=logging.WARNING, error=type(exc).__name__)

    def _for_another(self, kind: str, server: str, tool: str, given: dict[str, JsonValue]) -> dict[str, JsonValue]:
        """What another process of this person asks for: a list, or a call of a tool that only looks."""
        try:
            found = self._switched_on(server)
            if kind == LIST and given.get("anew") is True:
                self._connect(found, self._launch(found), anew=True)
                return {"done": True}
            if kind == LIST:
                self._listing(found, self._launch(found))
                return {"done": True}
            same, arguments = seal_of(given), given.get("arguments")
            if not isinstance(arguments, dict) or not self._only_looks(found, tool):
                return {"failed": "A change at an MCP server runs only where its card is pressed; nothing was called"}
            text = self.call(server, tool, dict(arguments), same=same)
            return {"done": True, "text": str(text), "no": isinstance(text, SaidNo)}
        except NotUsableError as exc:
            return {"not_here": str(exc)}
        except HeinzelError as exc:
            return {"failed": str(exc)}

    def _only_looks(self, server: FoundServer, tool: str) -> bool:
        listing = self._listing(server, self._launch(server))
        return any(
            marked_as_look(row) for row in (listing.known.listing if listing.known else []) if row["name"] == tool
        )

    def _from_the_service(
        self, server: FoundServer, spec: Launch, tool: str, arguments: dict[str, Any], same: Seal | None
    ) -> str | None:
        """What the service's server answers to a look; None when this process has to ask its own.

        Raises:
            HeinzelError: If the service's server fails.
        """
        with self._lock:
            held = self._connections.get(server.id)
        if self._folder is None or self._line is not None or (held is not None and held.client is not None):
            return None
        known = self._remembered(server, spec).known
        rows = known.listing if known is not None else []
        if not any(marked_as_look(row) for row in rows if row["name"] == tool):
            return None
        try:
            return ask_for_call(self._folder, server.id, tool, arguments, same)
        except NotHereError:
            return None

    # --- the person's presses

    def look_beside(self) -> None:
        """In the service: ask the servers hz has never seen what they offer; nobody waits for it."""
        if self._line is None:
            return
        if self.account is not None:
            self.account.look(opened=False, then=self._stop_what_is_gone)
        servers, scanner = self._servers()
        spaces = self._namespaces(servers)
        for server in servers:
            with contextlib.suppress(HeinzelError):
                spec = self.launched(server, scanner) if server.id in spaces else None
                if spec and self._remembered(server, spec).known is None and self._rests(server, spec) is None:
                    self._beside(server, spec)

    def look_at_account(self) -> None:
        """In the service: ask the Claude account which connectors it has, as the person looks at them now."""
        if self.account is not None and self._line is not None:
            self.account.look(opened=True, then=self._stop_what_is_gone)

    def _stop_what_is_gone(self) -> None:
        self._stop_those_not_in({server.id for server in self._servers()[0]})

    def known(self, server: FoundServer, captured: Captured | None) -> Known | None:
        """What a server offers as far as hz knows; nobody is asked."""
        with self._lock:
            held = self._connections.get(server.id)
        return self._known(server, captured, held)

    def asked_anew(self, server: str) -> Known:
        """Ask a server what it offers now, because the person wants it: no pause holds it up.

        Raises:
            HeinzelError: If it is off, or does not say it.
        """
        found = self._switched_on(server)
        spec = self._launch(found)
        self._pauses.over(server)
        if self.sign_ins is not None and spec.transport == "http":
            self.sign_ins.try_again(spec.url)
        known = self._connect(found, spec, anew=True).known
        if known is None:  # pragma: no cover - `_connect` says so itself
            raise HeinzelError(GAVE_NONE.format(name=found.name))
        return known

    def start_over(self, server: FoundServer, captured: Captured | None) -> None:
        """Forget what hz knew of a server: another person is signed in there now, or nobody."""
        self.stop(server.id)
        self._problems.pop(server.id, None)
        if captured is not None:
            self._lists.forget(shape_of(server, captured))

    # --- lifecycle

    def start(self, server: str) -> None:
        """Start the switched-on server `server` now, if it isn't running.

        Raises:
            HeinzelError: If it is off, gone or not usable, or does not start.
        """
        found = self._switched_on(server)
        self._pauses.over(server)
        self._connect(found)

    def stop(self, server: str) -> bool:
        """Stop the server `server` if hz runs it; whether it ran."""
        with self._lock:
            connection = self._connections.pop(server, None)
        self._pauses.over(server)
        if connection is None:
            return False
        running = connection.client is not None
        self._stop_client(connection)
        return running

    def restart(self, server: str) -> None:
        """Stop the server `server`, then start it again from its entry as it is now.

        Raises:
            HeinzelError: If it is off, gone or not usable, or does not start.
        """
        self.stop(server)
        self.start(server)

    def stop_all(self) -> None:
        """Stop every server hz runs, and share none any more; the reaper ends too."""
        line, self._line = self._line, None
        if line is not None:
            line.close()
        with self._lock:
            connections, self._connections = self._connections, {}
        self._pauses.over()
        for connection in connections.values():
            self._stop_client(connection)
        if self.account is not None:
            self.account.house.stop()
        self._wake.set()

    def reap(self) -> int:
        """Stop every server idle for longer than `idle` seconds; how many stopped. Its listing stays known."""
        now = self._clock()
        with self._lock:
            idle = [
                (server, c)
                for server, c in self._connections.items()
                if c.client is not None and not c.calls and now - c.used > self._idle and not c.lock.locked()
            ]
        for _, connection in idle:
            with connection.lock:
                if not connection.calls:
                    self._stop_client(connection)
        return len(idle)

    def status(self) -> list[ServerState]:
        """Every switched-on server: whether hz runs it, how many tools it offers, and why it can't be used."""
        servers, _ = self._servers()
        with self._lock:
            connections = dict(self._connections)
        rows: list[ServerState] = []
        for server in servers:
            connection = connections.get(server.id)
            running = connection is not None and connection.client is not None and connection.client.alive()
            tools = len(connection.known.listing) if connection is not None and connection.known is not None else 0
            rows.append(ServerState(server.name, server.scope, running, tools, self._problems.get(server.id)))
        return rows

    def checks(self) -> list[Check]:
        """Counts only, so doctor names no server: how many run, and how many can't be used."""
        rows = self.status()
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

    # --- internals

    def _switched_on(self, server_id: str) -> FoundServer:
        servers, _ = self._servers()
        found = next((s for s in servers if s.id == server_id), None)
        if found is None:
            self.stop(server_id)
            msg = "That MCP server is switched off or no longer found; nothing was called"
            raise HeinzelError(msg)
        return found

    def _launch(self, server: FoundServer) -> Launch:
        return self.launched(server, self._servers()[1])

    def launched(self, server: FoundServer, scanner: Scanner) -> Launch:
        """How a server is started or reached, from its entry.

        Raises:
            NotUsableError: If hz can't do it, and why.
        """
        captured = scanner.captured.get(server.id)
        if captured is None:
            msg = "That MCP server is no longer found"
            raise NotUsableError(msg)
        if server.source == "account" and self.account is not None:
            self.account.require(server.name, str(captured.entry["connector"]))
        return replace(launch(self._home, server, captured, self._environ), shape=shape_of(server, captured))

    # --- what a server offers

    def _known(self, server: FoundServer, captured: Captured | None, held: Connection | None) -> Known | None:
        """What a server offers as far as hz knows, without asking anybody."""
        if captured is None:
            return None
        shape = shape_of(server, captured)
        if server.source == "account":
            return self.account.known(server, str(captured.entry["connector"]), shape) if self.account else None
        return held.known if held is not None and held.shape == shape and held.known else self._lists.get(shape)

    def _remembered(self, server: FoundServer, spec: Launch) -> Connection:
        """What hz holds for `server`, with what it offered the last time if that is known."""
        connection = self._held(server, spec)
        if self.account is not None and spec.transport == "account":
            connection.known = self.account.known(server, spec.connector, spec.shape)
            return connection
        if connection.known is None or self._line is None:  # the service may have renewed it meanwhile
            connection.known = self._lists.get(spec.shape) or connection.known
        return connection

    def _listing(self, server: FoundServer, spec: Launch, *, wait: bool = True) -> Connection:
        """What the server offers: from memory or disk while its entry is unchanged, else from the server.

        Raises:
            HeinzelError: If nobody knows it, and the server can't be asked now, or not without waiting.
        """
        connection = self._remembered(server, spec)
        if connection.known is not None:
            if self._line is None and self._is_due(connection):
                return self._renewed(server, spec, connection)
            self._renew_if_old(server, spec, connection)
            return connection
        if (why := self._rests(server, spec)) is not None:
            raise HeinzelError(why)
        if not wait:
            msg = f"hz still asks the MCP server {server.name} what it offers; look again in a moment"
            raise HeinzelError(msg)
        if self._folder is not None and self._line is None:
            with contextlib.suppress(NotHereError):
                if ask_for_list(self._folder, server.id) and self._remembered(server, spec).known is not None:
                    return self._remembered(server, spec)
        return self._connect(server, spec)

    def _said_now(self, server: FoundServer, spec: Launch) -> Connection:
        """What the server says at this moment that it offers, to this process or to the service.

        Raises:
            HeinzelError: If it does not say it.
        """
        if self._folder is not None and self._line is None:
            with contextlib.suppress(NotHereError):
                if ask_for_list(self._folder, server.id, anew=True):
                    return self._remembered(server, spec)
        return self._connect(server, spec, anew=True)

    def _is_due(self, connection: Connection) -> bool:
        """Whether a server is to be asked again: once a day, for another entry, and when it says that it changed."""
        known = connection.known
        if known is not None and connection.connector:
            return False  # the account as a whole is asked once a day
        if known is None or connection.stale or self.now() - known.taken > DAY:
            return True
        return not self._lists.is_of(known, connection.digest)

    def _renew_if_old(self, server: FoundServer, spec: Launch, connection: Connection) -> None:
        """In the service: ask the server again beside the answers."""
        if self._line is not None and self._is_due(connection) and self._rests(server, spec) is None:
            self._beside(server, spec)

    def _renewed(self, server: FoundServer, spec: Launch, connection: Connection) -> Connection:
        """In any other process: let the service ask again, which goes on beside, or else ask here."""
        with contextlib.suppress(HeinzelError):
            if self._folder is not None:
                with contextlib.suppress(NotHereError):
                    if ask_for_list(self._folder, server.id):
                        return self._remembered(server, spec)
            return self._connect(server, spec, anew=True)
        return connection  # what hz knew of it stays

    def _beside(self, server: FoundServer, spec: Launch) -> threading.Thread | None:
        """Ask `server` what it offers on a thread of its own, one at a time; None when that is under way."""
        with self._lock:
            if server.id in self._renewing:
                return None
            self._renewing.add(server.id)

        def ask() -> None:
            try:
                self._connect(server, spec, anew=True)
            except HeinzelError:
                pass  # `_connect` has noted why; what hz knew of the server stays
            finally:
                with self._lock:
                    self._renewing.discard(server.id)

        thread = threading.Thread(target=ask, name="mcp-found-list", daemon=True)
        thread.start()
        return thread

    # --- starting

    def _held(self, server: FoundServer, spec: Launch) -> Connection:
        """What hz holds for `server`, made anew when its entry changed."""
        with self._lock:
            connection = self._connections.get(server.id)
            stale = connection if connection is not None and connection.digest != spec.digest else None
            if connection is None or stale is not None:
                connection = Connection(spec.digest, spec.shape, spec.keys, connector=spec.connector)
                self._connections[server.id] = connection
        if stale is not None:
            self._stop_client(stale)
        return connection

    def _rests(self, server: FoundServer, spec: Launch) -> str | None:
        """Why hz leaves a server alone that waits for a sign-in, or broke and until when; None if it may be started."""
        if self.sign_ins is not None and self.sign_ins.waits(spec):
            return f"The MCP server {server.name} needs your sign-in: press Connect next to its name"
        return self._pauses.left(server.id, spec.digest)

    def _broke(self, server: FoundServer, digest: str, why: str, *, worked: bool, said: str = "") -> None:
        """Note that a server broke, and leave it alone for longer each time; the first time it `worked` before, not.

        `said`: the last its program wrote before it ended; only the person's list has it, no log and no AI.
        """
        self._problems[server.id] = why
        self.diary.failed(place_of(server.id), why, said)
        self._pauses.broke(server.id, digest, why, worked=worked)

    def _connect(
        self, server: FoundServer, spec: Launch | None = None, *, anew: bool = False, heard: bool = False
    ) -> Connection:
        """The running connection to `server`, started now if needed: one per server, also across threads.

        What it offers is asked for when nobody knows it, when that is a day old, and with `anew`; with `heard` also
        when hz only remembers it.

        Raises:
            HeinzelError: If it is not usable, does not start, or broke and has to wait; and if it does not say what it
                offers where that was asked for.
        """
        spec = spec or self._launch(server)
        connection = self._held(server, spec)
        with connection.lock:
            if connection.known is None:
                self._remembered(server, spec)
            running = connection.client is not None and connection.client.alive()
            if running and not anew and (connection.says() or not heard):
                return connection
            due = anew or heard or self._is_due(connection)
            if not running:
                if (died := connection.client) is not None:  # on its own, while nobody asked it anything
                    self._stop_client(connection)
                    said = _last_words(died, spec.keys)
                    self._broke(server, spec.digest, f"The MCP server {server.name} stopped", worked=True, said=said)
                if (why := self._rests(server, spec)) is not None:
                    raise HeinzelError(why)
                self._start(server, spec, connection)
                connection.stale = (
                    True  # a program may have been renewed since: it is asked again beside its first call
                )
            if connection.client is not None and due:
                self._ask(server, spec, connection, connection.client)
                if (anew or heard) and connection.heard is None:
                    raise HeinzelError(self._problems.get(server.id) or GAVE_NONE.format(name=server.name))
        self._start_reaper()
        if not self._registered:  # hz's exit (the daemon's, the web server's, a CLI run's) stops what it started
            self._registered = True
            atexit.register(self.stop_all)
        return connection

    def _client(self, server: FoundServer, spec: Launch) -> Client:
        if spec.transport == "account" and self.account is not None:
            return AccountClient(server.name, spec.connector, self.account.house)
        if spec.transport == "stdio":
            return StdioClient(server.name, spec, self._note)
        return HttpClient(server.name, spec, self.sign_ins)

    def _start(self, server: FoundServer, spec: Launch, connection: Connection) -> None:
        """Start the server of `connection`, whose lock is held.

        Raises:
            HeinzelError: If it does not start.
        """
        client = self._client(server, spec)
        with step(logger, "claude.server.start", scope=server.scope, transport=spec.transport):
            try:
                client.start()
            except HeinzelError as exc:
                client.stop()
                said = _last_words(client, spec.keys)
                self._broke(server, spec.digest, str(exc), worked=False, said=said)
                raise

        def changed() -> None:
            connection.stale = True
            self._renew_if_old(server, spec, connection)

        client.on_change = changed
        connection.client, connection.used = client, self._clock()
        self._problems.pop(server.id, None)

    def _ask(self, server: FoundServer, spec: Launch, connection: Connection, client: Client) -> None:
        """Read what a running server offers, and remember it without the keys of its entry.

        Raises:
            HeinzelError: If it does not say it and nobody knew it before.
        """
        connection.stale, connection.heard = False, None
        try:
            listing = list_tools(client)
        except HeinzelError as exc:
            self._broke(server, spec.digest, str(exc), worked=False)
            if connection.known is not None and client.alive():
                return  # it is asked again after the pause; its tools can be called meanwhile
            self._stop_client(connection)
            raise
        if self.account is not None and spec.transport == "account":
            connection.known = self.account.heard(spec.shape, listing, self.now())
        else:
            connection.known = self._lists.put(spec.shape, spec.digest, kept_of(listing, spec.keys), self.now())
        connection.heard = client
        self.diary.fine(place_of(server.id))
        log_event(logger, "claude.server.listed", scope=server.scope, tools=len(listing))

    def _stop_client(self, connection: Connection) -> None:
        client, connection.client = connection.client, None
        if client is not None:
            client.stop()
            log_event(logger, "claude.server.stop", servers=1)

    def _start_reaper(self) -> None:
        with self._lock:
            if self._reaper is not None and self._reaper.is_alive():
                return
            self._wake.clear()
            self._reaper = threading.Thread(target=self._reap_loop, name="mcp-found-reaper", daemon=True)
            self._reaper.start()

    def _reap_loop(self) -> None:
        while not self._wake.wait(min(self._idle / 4, 60.0)):
            self.reap()
            self._stop_those_not_in({server.id for server in self._servers()[0]})
            with self._lock:
                if not any(c.client is not None for c in self._connections.values()):
                    return

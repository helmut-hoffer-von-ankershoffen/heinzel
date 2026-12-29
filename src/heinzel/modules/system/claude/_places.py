"""The person's list of places: what stands on it, in which state, and what a press on a row does (ADR 0216).

The rows come from three sides: the servers set up here (`_sources`), the places hz knows by itself (`_catalogue`), and
the notes about sign-ins, tools and trouble. Reading the list waits for no server; those that are on and never answered
are asked beside it, by the service. A press changes hz's own files only: a server from another app's settings is
switched or hidden here, and stays there as it is.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.system.claude._account_list",
    "heinzel.modules.system.claude._catalogue",
    "heinzel.modules.system.claude._diary",
    "heinzel.modules.system.claude._launch",
    "heinzel.modules.system.claude._offers",
    "heinzel.modules.system.claude._own_list",
    "heinzel.modules.system.claude._remote_sign_ins",
    "heinzel.modules.system.claude._sources",
    "heinzel.modules.system.claude._wake",
]

import contextlib
import re
import subprocess
import sys
import threading
from typing import TYPE_CHECKING, override

from heinzel import HeinzelError
from heinzel.kernel import FoundMcpServers, SignInLet
from heinzel.modules.system.claude._account_list import SAYS, Connector
from heinzel.modules.system.claude._catalogue import CONNECT, OFFERS, Offer, canonical, closed, offer_at, offer_of
from heinzel.modules.system.claude._connections import FoundConnections
from heinzel.modules.system.claude._diary import NO_FILES, NO_MESSAGES
from heinzel.modules.system.claude._launch import NOT_USABLE, NotUsableError
from heinzel.modules.system.claude._models import FoundServer
from heinzel.modules.system.claude._offers import marked_as_look
from heinzel.modules.system.claude._own_list import MOST, Mine, usable_address, usable_name
from heinzel.modules.system.claude._remote_sign_ins import RemoteSignIn
from heinzel.modules.system.claude._sign_in_notes import Entry, place_of
from heinzel.modules.system.claude._sources import Everything, spaces_of
from heinzel.modules.system.claude._wake import wake
from heinzel.services.session._tool_places import (
    GONE,
    NO_PAGE,
    AccountHere,
    McpPlace,
    McpPlaces,
    Renewed,
    Source,
    State,
)

if TYPE_CHECKING:
    from collections.abc import Callable

FIRST_LOOK = 8.0
"""Seconds a new place gets to say what it needs, before the list is shown with it."""
_ORDER: tuple[State, ...] = ("ready", "signed-in", "unknown", "expired", "sign-in", "in-claude", "off", "not-possible")
FILES_PAGE = "x-apple.systempreferences:com.apple.settings.PrivacySecurity.extension?Privacy_AllFiles"
"""Full Disk Access in System Settings."""
_WORD = re.compile(r"[^\W_]+")


def _letter(name: str) -> str:
    """One letter for the round mark, two for a name of two words."""
    words = _WORD.findall(name)
    return "".join(word[0] for word in words[:2]).upper() or "?"


def _offer_place(offer: Offer) -> str:
    return place_of(offer.address or f"offer:{offer.name}")


def _address(found: Everything, server: FoundServer) -> str:
    """The address of a remote server as its entry has it; empty for a program."""
    captured = found.scanner.captured.get(server.id)
    url = captured.entry.get("url") if captured is not None else None
    return canonical(url) if server.transport == "http" and isinstance(url, str) else ""


class PlacesHere(McpPlaces):
    """The list of this person on this computer."""

    def __init__(self, connections: FoundConnections) -> None:
        """Work with hz's own MCP client."""
        self._servers = connections
        self.opener: Callable[[str], None] = _open

    # --- reading

    @override
    def places(self) -> list[McpPlace]:
        """Every place that is not hidden, the usable ones first, then by name."""
        if self._servers.account is not None:
            self._servers.look_at_account()
        self._servers.look_beside()
        found = self._servers.everything()
        spaces, refused = spaces_of([server for server in found.servers if server.enabled])
        rows = [
            self._row(found, server, spaces.get(server.id, ""), refused.get(server.id))
            for server in found.servers
            if server.status == "found" and found.places[server.id] not in found.own.hidden
        ]
        there = {row.place for row in rows} | set(found.own.hidden)
        by_claude = [_connector(found, server) for server in found.servers if server.source == "account"]
        there |= {_offer_place(offer) for each in by_claude if each and (offer := offer_of(each.place, each.host))}
        rows += [self._offered(found, offer) for offer in OFFERS if _offer_place(offer) not in there]
        return sorted(rows, key=lambda row: (_ORDER.index(row.state), row.name.lower()))

    @override
    def hidden(self) -> list[tuple[str, str]]:
        """What the person removed and is still set up elsewhere, or known to hz."""
        return sorted(self._servers.own.read().hidden.items(), key=lambda row: row[1].lower())

    @override
    def servers(self, places: frozenset[str]) -> frozenset[str]:
        """What the servers of these places are called among a Heinzel's tools."""
        found = self._servers.everything()
        spaces, _ = spaces_of([server for server in found.servers if server.enabled])
        return frozenset(space for ident, space in spaces.items() if found.places[ident] in places)

    @override
    def wake(self, names: frozenset[str]) -> None:
        """Start those of them that could be used at once; nobody waits for it."""
        wake(self._servers, names)

    def _signed(self, address: str) -> Entry:
        book = self._servers.sign_ins
        return book.entry(address) if book is not None and address else Entry()

    def _row(self, found: Everything, server: FoundServer, space: str, refused: str | None) -> McpPlace:
        address, connector = self._at(found, server), _connector(found, server)
        offer, signed = offer_at(address) if address else None, self._signed(address)
        if connector is not None:
            offer = offer_of(connector.place, connector.host)
        known = self._servers.known(server, found.scanner.captured.get(server.id))
        state, why = self._state(found, server, offer, signed)
        if refused and state not in {"off", "not-possible"}:
            state, why = "not-possible", "Another place has the same name. Give one of them another name there."
        if state == "ready" and known is None:
            state = "unknown"
        note = self._servers.diary.of(place_of(server.id))
        # What the person called it in Claude; two there may be of one maker, such as two accounts.
        name = offer.name if offer is not None and connector is None else server.name
        source = _SOURCES.get(server.source, "claude")
        return McpPlace(
            place=found.places[server.id],
            name=name,
            source="known" if source == "added" and offer is not None else source,
            state=state,
            about=offer.about if offer is not None else "",
            letter=(offer.letter if offer is not None else "") or _letter(name),
            tools=len(known.listing) if known is not None else None,
            why=why,
            account=signed.account,
            since=signed.since or None,
            namespace=space if state in {"ready", "signed-in", "unknown"} else "",
            last_used=note.used or None,
            last_fault=(note.fault, note.at) if note.fault and state not in _SAYS_ITSELF else None,
            # One that Claude could not reach is connected there already: there is nothing to do on its page.
            link=CONNECT if state == "in-claude" and (connector is None or connector.state != "unreachable") else "",
            needs_files=note.fault in {NO_FILES, NO_MESSAGES},
        )

    def _state(self, found: Everything, server: FoundServer, offer: Offer | None, signed: Entry) -> tuple[State, str]:
        """What a server that is set up needs, and why."""
        connector = _connector(found, server)
        if connector is not None:
            return _in_account(connector, server)
        if not server.enabled:
            return "off", ""
        if (why := self._unusable(found, server)) is not None:
            return "not-possible", why
        if server.auth not in {"none", "none-or-oauth"}:  # its entry has what it needs
            return "ready", ""
        return self._signs_in(found, offer, signed)

    def _unusable(self, found: Everything, server: FoundServer) -> str | None:
        """Why hz can't start a server as its entry stands; None if it can."""
        if server.id not in found.scanner.captured:  # pragma: no cover - the scan captured every entry
            return GONE
        try:
            self._servers.launched(server, found.scanner)
        except NotUsableError as exc:
            return _plain_reason(str(exc), server.name)
        except HeinzelError as exc:
            return f"{exc}."
        return None

    def _signs_in(self, found: Everything, offer: Offer | None, signed: Entry) -> tuple[State, str]:
        if signed.over:
            return "expired", "The sign-in there has ended."
        if signed.since:
            return "signed-in", ""
        if signed.closed:
            return "not-possible", f"{signed.closed.rstrip('.')}."
        if offer is not None and offer.claude:
            return self._through_claude(found, offer)
        return ("sign-in", "") if signed.wants or (offer is not None and offer.signs_in) else ("ready", "")

    def _through_claude(self, found: Everything, offer: Offer) -> tuple[State, str]:
        """What a place needs that lets in Claude and not hz, while the account has no connector for it."""
        why = closed(offer, account=self._servers.account is not None)
        if self._servers.account is None:
            return "not-possible", why
        if found.account.standing in {"ok", "never"}:
            return "in-claude", why
        head, _, rest = why.partition(". ")
        return "not-possible", " ".join(filter(None, [f"{head.rstrip('.')}.", SAYS[found.account.standing], rest]))

    def _offered(self, found: Everything, offer: Offer) -> McpPlace:
        """A place hz knows and the person has not chosen yet."""
        state, why = self._signs_in(found, offer, self._signed(offer.address))
        return McpPlace(
            place=_offer_place(offer),
            name=offer.name,
            source="known",
            state="off" if state == "ready" else state,
            about=offer.about,
            letter=offer.letter or _letter(offer.name),
            why=why,
            link=CONNECT if state == "in-claude" else "",
        )

    @override
    def account(self) -> AccountHere | None:
        """How the person's Claude account stands, and how many of its places are off here."""
        account = self._servers.account
        if account is None:
            return None
        return AccountHere(
            asking=account.house.reads(),
            could=sum(map(len, self._could(self._servers.everything()))),
            says=SAYS[account.account().standing],
        )

    @staticmethod
    def _could(found: Everything) -> tuple[list[str], list[str]]:
        """What works in the account and is off here: through Claude, and those open to all, which hz asks itself.

        One the person removed is not among them.
        """
        rows = [(server, _connector(found, server)) for server in found.servers if not server.enabled]
        off = [found.places[server.id] for server, each in rows if each is not None and each.state == "connected"]
        works = [each for each in found.account.connectors if each.state == "connected"]
        offers = [(each.place, offer_of(each.place, each.host)) for each in works]
        itself = [place for place, offer in offers if offer is not None and not offer.claude and not offer.signs_in]
        there = {place: server.enabled for server in found.servers if (place := found.places[server.id])}
        off = [place for place in off if place not in found.own.hidden]
        return off, [place for place in itself if place not in found.own.hidden and not there.get(place, False)]

    # --- presses

    @staticmethod
    def _offer(place: str) -> Offer | None:
        return next((offer for offer in OFFERS if _offer_place(offer) == place), None)

    @override
    def refresh(self, place: str) -> Renewed:
        """Ask a place anew; what it says takes the place of what hz remembered.

        Raises:
            HeinzelError: If it is off or can't be asked.
        """
        found = self._servers.everything()
        server = found.at(place)
        offer = self._offer(place)
        account = self._servers.account
        in_claude = (server is not None and server.source == "account") or (offer is not None and offer.claude)
        if account is not None and in_claude:
            before = self._servers.known(server, found.scanner.captured.get(server.id)) if server else None
            standing = account.house.read_now().standing
            if standing != "ok":
                raise HeinzelError(SAYS[standing].rstrip("."))
            found = self._servers.everything()
            server = found.at(place)
            if server is None or not server.enabled:
                return Renewed(came=[], went=[], changing=[])
        elif server is None or not server.enabled:
            msg = "That place is off. Switch it on or connect it first"
            raise HeinzelError(msg)
        else:
            before = self._servers.known(server, found.scanner.captured.get(server.id))
        now = self._servers.asked_anew(server.id)
        old = {str(row["name"]) for row in before.listing} if before is not None else set[str]()
        new = {str(row["name"]): marked_as_look(row) for row in now.listing}
        came = sorted(set(new) - old) if before is not None else []
        return Renewed(came=came, went=sorted(old - set(new)), changing=[name for name in came if not new[name]])

    @override
    def switch(self, place: str, *, on: bool) -> None:
        """Switch a place for every Heinzel here; one hz only knew is put on the person's list.

        Raises:
            HeinzelError: If there is no such place, or it can't be kept.
        """
        found = self._servers.everything()
        server = found.at(place)
        if server is not None and server.status == "found":
            self._switched(found, server, on=on)
            return
        offer = self._offer(place)
        if offer is None or (on and offer.claude):
            why = self._through_claude(found, offer)[1] if offer is not None else GONE
            raise HeinzelError(why.rstrip("."))
        if on:
            self._keep(found, offer.address, offer.name)

    def _switched(self, found: Everything, server: FoundServer, *, on: bool) -> None:
        """Switch one server that is set up here.

        Raises:
            HeinzelError: If it can't be kept.
        """
        if server.source in {"codex", "account"}:
            place = found.places[server.id]
            with self._servers.own.change() as mine:
                mine.switched_on = [each for each in mine.switched_on if each != place] + ([place] if on else [])
        else:
            others = [each for each in found.scanner.servers if each.id != server.id and each.status != "self"]
            if self._servers.store is None:
                msg = "hz has no folder to keep your switches in"
                raise HeinzelError(msg)
            with self._servers.store.change() as state:
                state.switch(server.id, server, others, on=on)
        if not on:
            self._servers.stop(server.id)
            connector = _connector(found, server)
            if connector is not None and self._servers.account is not None:
                self._servers.account.house.leave(connector.server)  # also where another one keeps Claude Code running

    @override
    def use_account(self) -> None:
        """Switch on every place that works in the person's Claude account.

        Raises:
            HeinzelError: If they can't be kept.
        """
        could, itself = self._could(self._servers.everything())
        with self._servers.own.change() as mine:
            mine.switched_on = [*(each for each in mine.switched_on if each not in could), *could]
        for place in itself:
            self.switch(place, on=True)

    @override
    def open_files(self) -> None:
        """Open the page of System Settings where the person allows Full Disk Access.

        Raises:
            HeinzelError: If this computer has none.
        """
        if str(sys.platform) != "darwin":
            raise HeinzelError(NO_PAGE)
        self.opener(FILES_PAGE)

    def _keep(self, found: Everything, address: str, name: str | None) -> None:
        """Put a remote place on the person's list.

        Raises:
            HeinzelError: If the list is full.
        """
        with self._servers.own.change() as mine:
            mine.hidden.pop(place_of(address), None)
            if any(canonical(each.address) == canonical(address) for each in mine.mine):
                return
            if len(mine.mine) >= MOST:
                msg = "Your list of places is full. Remove one you no longer need"
                raise HeinzelError(msg)
            taken = {server.name.lower() for server in found.servers}
            mine.mine.append(Mine(name=usable_name(name, address, taken), address=address))

    @override
    def add(self, address: str, name: str | None) -> None:
        """Put a place on the list by its address, and give it a moment to say whether it wants a sign-in.

        Raises:
            HeinzelError: If that is no address hz can use.
        """
        address = usable_address(address)
        offer = offer_at(address)
        found = self._servers.everything()
        there = found.at(place_of(address))
        if offer is not None and offer.claude and there is None:
            raise HeinzelError(self._through_claude(found, offer)[1].rstrip("."))
        if there is not None and there.status == "found":
            self.show(place_of(address))
            if not there.enabled:
                self._switched(found, there, on=True)
        else:
            self._keep(found, address, name)
        self._look(place_of(address))

    def _look(self, place: str) -> None:
        """Ask a new place what it offers, for `FIRST_LOOK` seconds at most; its row then says what it needs."""
        server = self._servers.everything().at(place)
        if server is None or not server.enabled:
            return

        def ask() -> None:
            with contextlib.suppress(HeinzelError):  # the row says it: it wants a sign-in, or hz could not reach it
                self._servers.asked_anew(server.id)

        look = threading.Thread(target=ask, name="mcp-first-look", daemon=True)
        look.start()
        look.join(FIRST_LOOK)

    @override
    def remove(self, place: str) -> None:
        """Take a place off the list; the person's own ones are gone, any other is hidden.

        Raises:
            HeinzelError: If there is no such place, or it can't be kept.
        """
        found = self._servers.everything()
        server, offer = found.at(place), self._offer(place)
        if server is None and offer is None:
            raise HeinzelError(GONE)
        address = self._at(found, server) if server is not None else offer.address if offer is not None else ""
        if address and self._signed(address).since and self._servers.sign_ins is not None:
            self._servers.sign_ins.forget(address)
        if server is not None:
            self._servers.start_over(server, found.scanner.captured.get(server.id))
            self._servers.diary.forget(place_of(server.id))
        with self._servers.own.change() as mine:
            mine.mine = [each for each in mine.mine if place_of(each.address) != place]
            mine.switched_on = [each for each in mine.switched_on if each != place]
            if offer is not None or (server is not None and server.source != "hz"):
                mine.hidden[place] = offer.name if offer is not None else server.name if server is not None else ""

    @override
    def show(self, place: str) -> None:
        """Bring a removed place back, as it was."""
        with self._servers.own.change() as mine:
            mine.hidden.pop(place, None)

    # --- the sign-in

    @override
    def sign_in(self, place: str) -> tuple[str, SignInLet] | None:
        """The sign-in at a remote place that is set up here, or that hz knows."""
        book = self._servers.sign_ins
        if book is None:
            return None
        found = self._servers.everything()
        server, offer = found.at(place), self._offer(place)
        address = self._reached_at(found, server) if server is not None else offer.address if offer is not None else ""
        if not address or (offer is not None and offer.claude):
            return None
        name = offer.name if offer is not None else server.name if server is not None else ""

        def changed() -> None:
            here, signed = self._servers.everything(), bool(self._signed(address).since)
            if signed and here.at(place) is None:
                self._keep(here, address, name)
                here = self._servers.everything()
            if (there := here.at(place)) is None:
                return
            if signed:
                self.show(place)
                if not there.enabled:
                    self._switched(here, there, on=True)
            self._servers.start_over(there, here.scanner.captured.get(there.id))
            self._servers.look_beside()

        return name, RemoteSignIn(book, name, address, done=changed).let(place)

    def _at(self, found: Everything, server: FoundServer) -> str:
        """Where a sign-in at a server is kept: the address it is reached at, else the one its entry has."""
        return canonical(self._reached_at(found, server)) or _address(found, server)

    def _reached_at(self, found: Everything, server: FoundServer) -> str:
        """The address a remote server is reached at, with what stands in the environment; empty for any other."""
        if server.transport != "http" or server.auth not in {"none", "none-or-oauth"}:
            return ""
        try:
            return self._servers.launched(server, found.scanner).url
        except HeinzelError:
            return ""


_SOURCES: dict[str, Source] = {"codex": "codex", "hz": "added", "account": "account"}
_SAYS_ITSELF: frozenset[State] = frozenset({"sign-in", "expired", "in-claude"})
"""The states that say what is wrong, so that what went wrong before needs no second line."""


def _connector(found: Everything, server: FoundServer) -> Connector | None:
    """What the Claude account has behind a server; None for one of any other source."""
    captured = found.scanner.captured.get(server.id) if server.source == "account" else None
    return found.account.of(str(captured.entry.get("connector"))) if captured is not None else None


def _in_account(connector: Connector, server: FoundServer) -> tuple[State, str]:
    """What a connector of the Claude account needs, and why."""
    if connector.state == "needs-sign-in":
        return "in-claude", f"{server.name} needs a new sign-in in Claude."
    if not server.enabled:
        return "off", ""
    if connector.state == "unreachable":
        return "in-claude", f"Claude could not reach {server.name}. Try again."
    return "signed-in", ""


def _open(page: str) -> None:
    """Open a page of System Settings on this Mac."""
    subprocess.run(["/usr/bin/open", page], check=False, timeout=10)  # noqa: S603 - a fixed address of this module


def _plain_reason(problem: str, name: str) -> str:
    """Why an entry can't be used, without what stands beside it anyway."""
    said = problem.removeprefix(name).removeprefix(f" is {NOT_USABLE}: ").strip()
    return f"{said[:1].upper()}{said[1:]}."


def places_of(servers: FoundMcpServers) -> McpPlaces:
    """The list for hz's own MCP client; another provider of servers has none."""
    return PlacesHere(servers) if isinstance(servers, FoundConnections) else McpPlaces()


__all__ = ["PlacesHere", "places_of"]

"""The person's list of places: what stands on it, in which state, and what a press on a row does (ADR 0216).

The rows come from three sides: the servers set up here (`_sources`), the places hz knows by itself (`_catalogue`), and
the notes about sign-ins, tools and trouble. Reading the list waits for no server; those that are on and never answered
are asked beside it, by the service. A press changes hz's own files only: a server from another app's settings is
switched or hidden here, and stays there as it is.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.system.claude._catalogue",
    "heinzel.modules.system.claude._launch",
    "heinzel.modules.system.claude._offers",
    "heinzel.modules.system.claude._own_list",
    "heinzel.modules.system.claude._remote_sign_ins",
    "heinzel.modules.system.claude._sources",
    "heinzel.modules.system.claude._wake",
]

import contextlib
import re
import threading
from typing import override

from heinzel import HeinzelError
from heinzel.kernel import FoundMcpServers, SignInLet
from heinzel.modules.system.claude._catalogue import OFFERS, Offer, canonical, offer_at
from heinzel.modules.system.claude._connections import FoundConnections
from heinzel.modules.system.claude._launch import NOT_USABLE, NotUsableError
from heinzel.modules.system.claude._models import FoundServer
from heinzel.modules.system.claude._offers import marked_as_look
from heinzel.modules.system.claude._own_list import MOST, Mine, usable_address, usable_name
from heinzel.modules.system.claude._remote_sign_ins import RemoteSignIn
from heinzel.modules.system.claude._sign_in_notes import Entry, place_of
from heinzel.modules.system.claude._sources import Everything, spaces_of
from heinzel.modules.system.claude._wake import wake
from heinzel.services.session._tool_places import GONE, McpPlace, McpPlaces, Renewed, Source, State

FIRST_LOOK = 8.0
"""Seconds a new place gets to say what it needs, before the list is shown with it."""
_ORDER: tuple[State, ...] = ("ready", "signed-in", "unknown", "expired", "sign-in", "off", "not-possible")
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

    # --- reading

    @override
    def places(self) -> list[McpPlace]:
        """Every place that is not hidden, the usable ones first, then by name."""
        self._servers.look_beside()
        found = self._servers.everything()
        spaces, refused = spaces_of([server for server in found.servers if server.enabled])
        rows = [
            self._row(found, server, spaces.get(server.id, ""), refused.get(server.id))
            for server in found.servers
            if server.status == "found" and found.places[server.id] not in found.own.hidden
        ]
        there = {row.place for row in rows} | set(found.own.hidden)
        rows += [self._offered(offer) for offer in OFFERS if _offer_place(offer) not in there]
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
        address = self._at(found, server)
        offer, signed = offer_at(address) if address else None, self._signed(address)
        known = self._servers.known(server, found.scanner.captured.get(server.id))
        state, why = self._state(found, server, offer, signed)
        if refused and state not in {"off", "not-possible"}:
            state, why = "not-possible", "Another place has the same name. Give one of them another name there."
        if state == "ready" and known is None:
            state = "unknown"
        note = self._servers.diary.of(place_of(server.id))
        name = offer.name if offer is not None else server.name
        source: Source = "codex" if server.source == "codex" else "added" if server.source == "hz" else "claude"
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
            last_fault=(note.fault, note.at) if note.fault and state not in {"sign-in", "expired"} else None,
        )

    def _state(self, found: Everything, server: FoundServer, offer: Offer | None, signed: Entry) -> tuple[State, str]:
        """What a server that is set up needs, and why."""
        if not server.enabled:
            return "off", ""
        captured = found.scanner.captured.get(server.id)
        if captured is None:  # pragma: no cover - the scan captured every entry
            return "not-possible", GONE
        try:
            self._servers.launched(server, found.scanner)
        except NotUsableError as exc:
            return "not-possible", _plain_reason(str(exc), server.name)
        except HeinzelError as exc:
            return "not-possible", f"{exc}."
        if server.auth not in {"none", "none-or-oauth"}:  # its entry has what it needs
            return "ready", ""
        return self._signs_in(offer, signed)

    @staticmethod
    def _signs_in(offer: Offer | None, signed: Entry) -> tuple[State, str]:
        if signed.over:
            return "expired", "The sign-in there has ended."
        if signed.since:
            return "signed-in", ""
        if signed.closed:
            return "not-possible", f"{signed.closed.rstrip('.')}."
        if offer is not None and offer.why:
            return "not-possible", offer.why
        return ("sign-in", "") if signed.wants or (offer is not None and offer.signs_in) else ("ready", "")

    def _offered(self, offer: Offer) -> McpPlace:
        """A place hz knows and the person has not chosen yet."""
        state, why = self._signs_in(offer, self._signed(offer.address))
        return McpPlace(
            place=_offer_place(offer),
            name=offer.name,
            source="known",
            state="off" if state == "ready" else state,
            about=offer.about,
            letter=offer.letter or _letter(offer.name),
            why=why,
        )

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
        if server is None or not server.enabled:
            msg = "That place is off. Switch it on or connect it first"
            raise HeinzelError(msg)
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
        if offer is None or not offer.address or (on and offer.why):
            raise HeinzelError(offer.why.rstrip(".") if offer is not None and offer.why else GONE)
        if on:
            self._keep(found, offer.address, offer.name)

    def _switched(self, found: Everything, server: FoundServer, *, on: bool) -> None:
        """Switch one server that is set up here.

        Raises:
            HeinzelError: If it can't be kept.
        """
        if server.source == "codex":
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
        if offer is not None and offer.why:
            raise HeinzelError(offer.why.rstrip("."))
        found = self._servers.everything()
        there = found.at(place_of(address))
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
        if not address or (offer is not None and offer.why):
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


def _plain_reason(problem: str, name: str) -> str:
    """Why an entry can't be used, without what stands beside it anyway."""
    said = problem.removeprefix(name).removeprefix(f" is {NOT_USABLE}: ").strip()
    return f"{said[:1].upper()}{said[1:]}."


def places_of(servers: FoundMcpServers) -> McpPlaces:
    """The list for hz's own MCP client; another provider of servers has none."""
    return PlacesHere(servers) if isinstance(servers, FoundConnections) else McpPlaces()


__all__ = ["PlacesHere", "places_of"]

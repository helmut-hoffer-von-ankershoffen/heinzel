"""What one turn of a Heinzel may open in the web: any public address, and what stands there (ADR 0241).

Before the turn has read anything private every address goes out at once. After that an address could carry it away, and
so could the choice among many links of one page. So then only these are free: a link the person typed in this talk,
letter for letter; a result of a search made before; and, on a site whose link the person typed, the links to the same
site that stand on a page opened there. Any other waits on a card with the whole address. One press opens one address.
A run and a helper have nobody to ask: after they have read something private, they open nothing.

Whatever came is a stranger's words, and the turn is marked before it hears one of them. Nothing about the person goes
along: no cookie, no sign-in, no name.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._page_address",
    "heinzel.modules.heinzel._page_text",
    "heinzel.modules.heinzel._web_save",
]

import re
import secrets
import threading
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from ipaddress import ip_address
from typing import TYPE_CHECKING, Final, Protocol
from urllib.parse import urlsplit

from heinzel import HeinzelError
from heinzel.modules.heinzel._page_address import named_in
from heinzel.modules.heinzel._page_fetch import Brought, Net, Room, bring
from heinzel.modules.heinzel._page_text import MOST_FETCHED, host_of, plain_address
from heinzel.modules.heinzel._search_models import PageRead, Searched
from heinzel.modules.heinzel._web_count import WebCount
from heinzel.modules.heinzel._web_document import Document, document
from heinzel.modules.heinzel._web_save import file_name, save
from heinzel.services.core._outside import is_public, never_public
from heinzel.services.session._stays_private import NOT_SENT

if TYPE_CHECKING:
    from pathlib import Path

MOST: Final = 20
"""How many addresses one turn asks; another part of what it has already costs none."""
_AT_ONCE: Final = 6
_ACCEPT: Final = "text/html, application/xhtml+xml, application/xml;q=0.9, */*;q=0.8"
READS: Final = Room(20 * 1024 * 1024, 30.0, cut=False, accept=_ACCEPT)
SAVES: Final = Room(50 * 1024 * 1024, 120.0, cut=False, accept=_ACCEPT)
_SIGN_IN: Final = re.compile(r"/(?:log-?in|sign-?in|sso|anmelden|oauth2?)(?:[/.]|$)", re.IGNORECASE)
"""Where a site sends whoever has to sign in first."""
_GIVEN: Final = 5
"""How many addresses a run opens that its person gave it, while something private may stand in its words."""
_TRIES: Final = 2
"""So often a host may fail in one answer."""
_CLOSED: Final = "it is no address on the public internet, and hz opens only those"


def fetch_address(text: str) -> str:
    """The address in its one form, for anything on the public internet.

    Raises:
        ValueError: If it is none, or holds a name and a password; the text ends a sentence about the address.
    """
    text = text.strip()
    if any(each.isspace() or not each.isprintable() for each in text):
        msg = "it is no web address, for it has a blank in it"
        raise ValueError(msg)
    text = text if "://" in text else f"https://{text}"
    try:
        parts = urlsplit(text)
        host, port = parts.hostname or "", parts.port
    except ValueError as exc:
        msg = "it is no web address"
        raise ValueError(msg) from exc
    if parts.scheme.lower() not in {"http", "https"}:
        msg = "it is no address of the web: those begin with https:// or http://"
        raise ValueError(msg)
    if parts.username is not None or parts.password is not None:
        msg = "it has a name or a password in it, and hz signs in nowhere"
        raise ValueError(msg)
    if (number := _number(host)) is not None:
        if not is_public(number):
            raise ValueError(_CLOSED)
        written = f"[{number}]" if ":" in number else number
        text = plain_address(text.replace(parts.netloc, f"n.net{f':{port}' if port else ''}", 1), MOST_FETCHED)
        return text.replace("n.net", written, 1)
    if never_public(host) or "." not in host.rstrip("."):
        raise ValueError(_CLOSED)
    try:
        plain = plain_address(text, MOST_FETCHED)
    except ValueError as exc:
        msg = f"it is no web address hz can open, or longer than {MOST_FETCHED:,} characters"
        raise ValueError(msg) from exc
    if never_public(urlsplit(plain).hostname or ""):  # it may have been written in other letters
        raise ValueError(_CLOSED)
    return plain


def _number(host: str) -> str | None:
    """A host that is a number, in its one form; the odd ways to write one are no names either."""
    try:
        return str(ip_address(host)) if "%" not in host else None
    except ValueError:
        return None


def said_short(address: str) -> str:
    """The address as a line in the chat names it: its site alone."""
    return host_of(address)


def reading_line(wanted: object) -> str:
    """What the chat says while the address `wanted` is opened."""
    try:
        return f"Reading {said_short(fetch_address(str(wanted)))}"
    except ValueError:
        return "Reading a page"


class FetchNotes(Protocol):
    """Where a turn writes down what it opened, and asks for what it may not."""

    def ask(self, address: str) -> bool:
        """Put a card with exactly this address before the person; False when one waits already."""
        ...

    def ask_for_pages(self, words: str, goes_to: str) -> bool:
        """Put a card before the person for all pages a search for exactly these words finds; False as above."""
        ...

    def read(self, page: PageRead) -> None:
        """Write one address down."""
        ...


@dataclass(slots=True)
class TurnFetch:
    """The addresses of one turn; several may be on their way at the same time."""

    private: Callable[[], bool]
    """Whether the turn has read or heard something private by now; asked anew before anything goes out."""
    hears_a_stranger: Callable[[], None]
    """Marks the turn, before it hears a word of what came."""
    notes: FetchNotes
    typed: Callable[[], Iterable[str]] = tuple
    """What the person wrote themselves: in the talk, or, for a run, of what it was told; nothing for a helper."""
    result: Callable[[int], str] | None = None
    """The address of a result by its number."""
    found: "Callable[[], Iterable[tuple[str, Searched | None]]]" = tuple
    """The addresses of all results of this turn, as the search itself gave them; each with its search, if the pages
    of that one need a press."""
    in_their_words: Callable[[str], str] = lambda _: ""
    """How a search for these words becomes one whose pages open without a press."""
    asks: bool = True
    """Whether somebody is there for a card; not in a run, and not in a helper."""
    keeps: bool = False
    """Whether it may put a file into `Files`: only while the person watches the turn."""
    approved: str = ""
    """The one address the person's press lets out in this turn."""
    files: "Callable[[], Path] | None" = None
    """The shared folder `Files`."""
    net: Net = field(default_factory=lambda: Net(closed=never_public))
    _had: dict[str, tuple[str, Document]] = field(default_factory=dict[str, tuple[str, Document]], init=False)
    """What it has already, by the address that was asked for, each with where that led."""
    _next: dict[str, set[str]] = field(default_factory=dict[str, set[str]], init=False)
    """The links on the pages of a site, by that site."""
    _asked: int = field(default=0, init=False)
    repeats: Callable[[str], bool] = lambda _: False
    """Whether an address repeats the private profile of the person (`_profile_out`)."""
    helps: bool = False
    """Whether it is a helper of a chat: it asks nobody, and may open what that chat could open without asking."""
    count: WebCount = field(default_factory=WebCount)
    """What went out since something private was read; the turn and its helpers have one count together."""
    _hinted: set[str] = field(default_factory=set[str], init=False)
    """The searches it was told to make in the person's own words before anybody is asked."""
    _failed: dict[str, int] = field(default_factory=dict[str, int], init=False)
    """How often a host did not answer with a page."""
    _given: set[str] = field(default_factory=set[str], init=False)
    """What was opened with nobody there, although something private was known: each once, so no number tells it."""
    _lock: threading.RLock = field(default_factory=threading.RLock, init=False)
    _room: threading.BoundedSemaphore = field(default_factory=lambda: threading.BoundedSemaphore(_AT_ONCE), init=False)
    _mark: str = field(default_factory=lambda: f"web-{secrets.token_hex(6)}", init=False)
    _of_this_call: threading.local = field(default_factory=threading.local, init=False)

    def read(self, wanted: str, part: int = 1, save_as: str = "") -> str:
        """Open an address, or the result of a search by its number; what the model hears of it.

        Raises:
            HeinzelError: If this turn may not, or nothing came; the text is for the model.
        """
        self._of_this_call.typed = None
        address = self._address(wanted)
        if save_as:  # all of it before anything is asked for
            if not self.keeps:
                msg = "Nobody is there, so no file is kept. Read it, and give your person the link"
                raise HeinzelError(msg)
            file_name(save_as)
            self.count.file()
        had = None if save_as else self._had.get(address)
        if had is None:
            self._not_again(address)
            self._refuse(address)
            if address != self.approved and self.repeats(address):
                raise HeinzelError(NOT_SENT)
            brought = self._bring(address, SAVES if save_as else READS)
            if brought.why:
                with self._lock:
                    self._failed[host_of(address)] = self._failed.get(host_of(address), 0) + 1
            return self._told(address, brought, part, save_as)
        self._of_this_call.where = said_short(had[0])
        return self._part(address, had[0], had[1], part)

    def lets(self, wanted: str) -> tuple[str, bool]:
        """The whole address of `wanted`, and whether this turn may open it now without a press (ADR 0257).

        Raises:
            HeinzelError: If it is none; the text is for the model.
        """
        self._of_this_call.typed = None
        address = self._address(wanted)
        if self.private() is False or self._free(address):
            return address, True
        try:
            return address, self._is_result(address) is True
        except HeinzelError:  # it was let out in this answer before
            return address, True

    def take(self) -> list[tuple[str, bytes]]:
        """The pictures of the call that has just ended on this thread, once."""
        pictures = getattr(self._of_this_call, "pictures", [])
        self._of_this_call.pictures = []
        return pictures

    def where(self) -> str:
        """The site this thread's last call read, once; for the line in the chat."""
        where = getattr(self._of_this_call, "where", "")
        self._of_this_call.where = ""
        return where

    def ahead(self, wanted: object) -> str:
        """The site of what is about to be opened, by its address or a result's number; empty when hz opens no such."""
        try:
            return said_short(self._address(str(wanted)))
        except HeinzelError:
            return ""

    # What may go out --------------------------------------------------------------------------------------------------

    def _address(self, wanted: str) -> str:
        wanted = wanted.strip()
        if wanted.isascii() and wanted.isdigit():
            if self.result is None:
                msg = "There is no such result: give the whole address"
                raise HeinzelError(msg)
            wanted = self.result(int(wanted))
        try:
            return fetch_address(wanted)
        except ValueError as exc:
            msg = f"“{wanted[:200]}” was not opened: {exc}"
            raise HeinzelError(msg) from exc

    def _not_again(self, address: str) -> None:
        """Leave alone what did not open twice, so that a dead site doesn't use up the whole answer.

        Raises:
            HeinzelError: If its host failed twice and the person did not type this very address.
        """
        with self._lock:
            failed = self._failed.get(host_of(address), 0) >= _TRIES
        if failed and address not in self._typed():
            msg = (
                f"{address} was not opened: {host_of(address)} failed twice in this answer, so hz leaves it alone. "
                "Take another source: search the web, or open another site. If there is none, answer with what you "
                "have and say in one sentence what you could not look at"
            )
            raise HeinzelError(msg)

    def _free(self, address: str) -> bool:
        """Whether the person typed this very address, pressed for it, or it stands on a page of a site they typed."""
        if address == self.approved:
            return True
        typed = self._typed()
        if address in typed:
            self.count.typed(address)  # a helper needs not open it once more
            return True
        host = urlsplit(address).netloc
        with self._lock:
            return host in {urlsplit(each).netloc for each in typed} and address in self._next.get(host, ())

    def _is_result(self, address: str) -> "bool | Searched":
        """Whether a search of this turn found the very address, and it may be opened; or the search that needs a press.

        A few of them, one of each site, whether it came or not: how many and which ones would tell its owner something.

        Raises:
            HeinzelError: If it was asked for before.
        """
        needs = [search for found, search in self.found() if address in _plain_ones([found])]
        if not needs:
            return False
        if None not in needs:
            return next(each for each in needs if each is not None)
        return self.count.result(address)

    def _typed(self) -> set[str]:
        """Every address the person typed, looked up once for each call: a talk can be long."""
        found: set[str] | None = getattr(self._of_this_call, "typed", None)
        if found is None:
            found = self._of_this_call.typed = {each for words in self.typed() for each in addresses_in(words)}
        return found

    def _for_a_helper(self, address: str) -> bool:
        """Whether a helper of a chat may open it: what the person typed, once for all, or a result as in the chat.

        Raises:
            HeinzelError: If somebody asked for it in this answer before, or another search would find it openly.
        """
        if address not in self._typed():
            if not isinstance(result := self._is_result(address), bool) and (
                better := self.in_their_words(result.words)
            ):
                msg = f"Not opened. {better}"
                raise HeinzelError(msg)
            return result is True
        if not self.count.typed(address):
            msg = f"{address} was opened in this answer already. Your Heinzel has what it says; go on without it"
            raise HeinzelError(msg)
        return True

    def _is_given(self, address: str) -> bool:
        """Whether the person gave this run the very address, and it was not opened yet; no link of a page counts.

        A page chooses its links, and nobody sees which of them a run opens.
        """
        given = self._typed()
        with self._lock:
            if address not in given or address in self._given or len(self._given) >= _GIVEN:
                return False
            self._given.add(address)
            return True

    def _refuse(self, address: str) -> None:
        """Let the address out, or say why not.

        Raises:
            HeinzelError: If it would have to wait for the person; with a card, where there is somebody.
        """
        if self.private() is False:
            return
        if not self.asks:
            if self._for_a_helper(address) if self.helps else self._is_given(address):
                return
            msg = (
                "Not opened: something private was read in this chat, and nobody is there to ask. So a helper opens "
                "only what your person typed and what a search in their own words found. Search the web for it now, "
                "in the words of your task: then open the best result by its number. Only if that finds nothing, tell "
                "your Heinzel which page you need"
                if self.helps
                else "Not opened: something private was read here, and nobody is there to ask. Open what you need from "
                "the web before you read your person's data. Say in one sentence what you did not look at"
            )
            raise HeinzelError(msg)
        if self._free(address) or (result := self._is_result(address)) is True:
            return
        if result and (better := self.in_their_words(result.words)) and result.words not in self._hinted:
            self._hinted.add(result.words)
            msg = f"Not opened yet. {better} If that finds nothing, open this one again: then a card asks your person"
            raise HeinzelError(msg)
        asked = self.notes.ask_for_pages(result.words, result.goes_to) if result else self.notes.ask(address)
        if not asked:
            msg = "Not opened: something waits for your person's press already, and there is one card at a time"
            raise HeinzelError(msg)
        if result:
            msg = (
                "Not opened yet: you have read your person's data, so a card in your chat in the app asks them once "
                f"whether you may open the pages of your search for “{result.words}”. hz tells you with their "
                "next message when they pressed. Answer with what the search itself says, if that is enough. Else say "
                "in one short sentence that you need their answer there, and stop. Don't guess what stands on a page"
            )
            raise HeinzelError(msg)
        msg = (
            "Not opened yet: you have read your person's data, so a card in your chat in the app asks them whether "
            f"exactly this address may be opened: {address}. hz tells you with their next message when they pressed. "
            "Say in one short sentence that you need their answer there, and stop. Don't guess what stands on the page"
        )
        raise HeinzelError(msg)

    def _bring(self, address: str, room: Room) -> Brought:
        with self._lock:
            if self._asked >= MOST:
                msg = f"You opened {MOST} addresses already, and that is all for this answer"
                raise HeinzelError(msg)
            self._asked += 1
        with self._room:
            return bring(address, room, fetch_address, stays=self.private, net=self.net)

    # What the model hears: a stranger's words stand between marks nobody can know -------------------------------------

    def _told(self, address: str, brought: Brought, part: int, save_as: str) -> str:
        site = self._of_this_call.where = said_short(brought.address)
        if brought.why:
            self._note(address, why=brought.why)
            if not brought.elsewhere:
                msg = f"{address} was not read: {brought.why}. Say so if it matters, and guess nothing"
                raise HeinzelError(msg)
            self.hears_a_stranger()  # the address is the site's own word
            needs = (
                "You have read your person's data, so that one needs their press: open it by its whole address, and a "
                "card asks them"
                if self.asks
                else "Nobody is there to ask whether it may be opened. Say so in one sentence"
            )
            msg = f"{address} was not read: it leads to another site, {brought.elsewhere}. {needs}"
            raise HeinzelError(msg)
        self.hears_a_stranger()
        if _SIGN_IN.search(urlsplit(brought.address).path) and not _SIGN_IN.search(urlsplit(address).path):
            self._note(address, why="it wants a sign-in")
            msg = f"{address} was not read: it wants a sign-in, and hz signs in nowhere. Say so, and guess nothing"
            raise HeinzelError(msg)
        kept = ""
        if save_as:
            self.count.file(len(brought.body))
            kept = self._save(address, brought, save_as)
        try:
            if len(brought.body) > READS.most:
                msg = f"it is larger than the {READS.most // 1024**2} MB hz reads"
                raise HeinzelError(msg)  # noqa: TRY301 - said in the same words as what can't be read
            made = document(brought)
        except HeinzelError as exc:
            self._note(address, why="" if kept else str(exc), saved=kept)
            if kept:
                return f"{self._kept(kept, brought)} What is in it stays unread: {exc}."
            more = " With save_as it can be put into Files." if self.keeps and "JavaScript" not in str(exc) else ""
            msg = f"{address} came, but {exc}.{more} Say so, and guess nothing"
            raise HeinzelError(msg) from None
        with self._lock:
            self._had[address] = brought.address, made
            host = urlsplit(brought.address).netloc
            self._next.setdefault(host, set()).update(each for each in made.links if urlsplit(each).netloc == host)
        self._note(address, saved=kept)
        said = self._part(address, brought.address, made, part)
        self._of_this_call.where = site
        return f"{self._kept(kept, brought)}\n\n{said}" if kept else said

    def _part(self, address: str, there: str, made: Document, part: int) -> str:
        count = len(made.parts)
        if not 1 <= part <= count:
            msg = f"It has {count} part{'' if count == 1 else 's'}; there is no part {part}"
            raise HeinzelError(msg)
        self._of_this_call.pictures = made.pictures(part)
        which = f", part {part} of {count}" if count > 1 else ""
        more = f" For more call web_fetch again with part {part + 1}." if part < count else ""
        head = [f"{made.kind[:1].upper()}{made.kind[1:]}{which}.{more} {made.says}".strip(), f"{self._mark} begins"]
        head += [f"Address: {there}"] if there == address else [f"Address: {there} (it led there from {address})"]
        head += [f"Title: {made.title}"] if made.title else []
        head += [f"From: {made.day}"] if made.day else []
        return "\n".join([*head, "", made.parts[part - 1].text, f"{self._mark} ends"])

    def _save(self, address: str, brought: Brought, save_as: str) -> str:
        if self.files is None:
            msg = "There is no shared folder here to save it in"
            raise HeinzelError(msg)
        try:
            return save(self.files(), save_as, brought.body)
        except HeinzelError as exc:
            self._note(address, why=str(exc))
            msg = f"{address} came, but {exc}"
            raise HeinzelError(msg) from None

    @staticmethod
    def _kept(name: str, brought: Brought) -> str:
        size = len(brought.body)
        said = f"{size / 1024**2:.1f} MB" if size >= 1024**2 else f"{max(1, round(size / 1024))} KB"
        return f"Saved as “{name}” in Files, {said}. It is only stored: nothing of it was started or unpacked."

    def _note(self, address: str, *, why: str = "", saved: str = "") -> None:
        self.notes.read(PageRead(address=address, why=why, saved=saved, at=datetime.now(UTC)))


def _plain_ones(found: Iterable[str]) -> Iterable[str]:
    """The addresses hz could open.

    Yields:
        Each in its one form.
    """
    for each in found:
        try:
            yield fetch_address(each)
        except ValueError:
            continue


def addresses_in(words: str) -> Iterable[str]:
    """Every address in what the person wrote.

    Yields:
        Each in its one form.
    """
    yield from _plain_ones([*_written(words), *named_in(words)])


def _written(words: str) -> Iterable[str]:
    """Each address that was written out with its scheme.

    Yields:
        It whole, up to the next blank, and without what a sentence puts behind it.
    """
    for word in words.split():
        at = min((at for start in ("https://", "http://") if (at := word.lower().find(start)) >= 0), default=-1)
        if at >= 0:
            whole = word[at:].rstrip("<>\"'“”„«»")
            yield whole
            yield whole.rstrip(".,;:!?)]}'\"“”»>")


__all__ = [
    "MOST",
    "READS",
    "SAVES",
    "FetchNotes",
    "TurnFetch",
    "addresses_in",
    "fetch_address",
    "reading_line",
    "said_short",
]

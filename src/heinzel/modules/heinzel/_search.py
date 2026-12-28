"""What one turn of a Heinzel may look up in the web: a few searches, and pages by their number (ADR 0213, 0226).

The words of a search leave this computer. Before the turn has read anything private they go out at once. After that
the exact words wait on a card for the person's press; while the person reads along only those that tell a number, an
address or a key (`_search_words`), unless they want to be asked about all. What a press allows, hz searches
for itself in the turn that answers it, word for word. Results and pages are a stranger's words. Which result it opens
could tell a little once the turn has read something private, so then hz opens the first pages itself where the results
bring no words of theirs; `web_fetch` opens what was found before that (ADR 0241).

The first of the `ways` that can search does it, and each search says who it was. What was found stays in this object
and goes with the turn: the services forbid to keep it, so nothing of it is handed to `notes`.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._page_text",
    "heinzel.modules.heinzel._search_words",
]

import re
import secrets
import threading
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import UTC, datetime
from functools import partial
from typing import TYPE_CHECKING, Final, Protocol, cast

from heinzel import HeinzelError, clean_text
from heinzel.modules.heinzel._page_fetch import Page, look
from heinzel.modules.heinzel._page_text import bare
from heinzel.modules.heinzel._search_models import MOST_READ, MOST_SEARCHES, MOST_WORDS, Searched
from heinzel.modules.heinzel._search_source import NOTHING_MORE, SearchFailedError, Wish
from heinzel.modules.heinzel._search_words import says_something
from heinzel.services.session._stays_private import NOT_SENT
from heinzel.spec._unseen import without_unseen

if TYPE_CHECKING:
    from heinzel.modules.heinzel._data_rights import TurnDataRights
    from heinzel.modules.heinzel._job_turn import JobTurn
    from heinzel.modules.heinzel._search_journal import JournalNotes
    from heinzel.modules.heinzel._search_models import SearchQuestion
    from heinzel.modules.heinzel._search_source import Found, SearchSource
    from heinzel.modules.heinzel._web_count import WebCount

_BY_HZ: Final = 3
"""How many pages hz reads itself where the model may not choose one; for each it can't read it tries the next."""
_ROOM: Final = 8_000
"""How much of one page a turn hears."""
_PASSAGES: Final = 12_000
"""How much of the pages' own words one search brings, all its results together."""
_OF_ONE: Final = 3_000
"""And how much of one page."""
_ONE_CARD: Final = "Not searched: something waits for your person already, and there is one card at a time"


class SearchNotes(Protocol):
    """Where a turn writes down what it searched for and asks for what it may not."""

    def ask(self, words: str, goes_to: str) -> bool:
        """Put a card with exactly these words before the person; False when this turn has one already."""
        ...

    def done(self, number: int, searched: Searched) -> None:
        """Write one search down as it stands now."""
        ...


_WORD: Final = re.compile(r"[^\W_]+")
_ADDED: Final = 2
_OF_ALL: Final = 5
"""Two of five words of a search may be the model's own, and hz still makes it without them first."""


@dataclass(frozen=True, slots=True)
class Asks:
    """What a turn that has read something private may still do by itself while its person reads along."""

    words: Callable[[str], bool]
    """Whether these words only go out by a press."""
    theirs: Callable[[str], bool]
    """Whether they are the person's own, so that the pages found open without one."""
    others: Callable[[str], list[str]] = lambda _: []
    """The words that are not the person's own."""
    alone: bool = False
    """Whether this holds also while nobody reads along."""


@dataclass(slots=True)
class TurnSearch:
    """The searches of one turn; several may run at the same time."""

    ways: "Sequence[SearchSource]"
    """Who can search, the first choice first."""
    notes: SearchNotes
    private: Callable[[], bool]
    """Whether the turn has read or heard something private by now, or works in a folder."""
    approved: str | None = None
    """The words the person's press allows this turn to search for."""
    watched: bool = True
    """Whether the person reads along: else the card waits until they come."""
    asks: "Asks | None" = None
    """What needs a press once the turn has read something private; None: every search does."""
    repeats: Callable[[str], bool] = lambda _: False
    """Whether words repeat the private profile of the person (`_profile_out`)."""
    see: Callable[[str], Page] = field(default=partial(look, told=True))
    """Looks once: a person waits, and a page that is down is one result less."""
    searched: list[Searched] = field(default_factory=list[Searched], init=False)
    pages: list[Page] = field(default_factory=list[Page], init=False)
    """Every page it opened."""
    _found: "list[tuple[Found, int]]" = field(default_factory=list[tuple["Found", int]], init=False)
    """Every result so far, each with the search it came from: its number goes on over all searches of the turn."""
    _out: "dict[int, str]" = field(default_factory=dict[int, str], init=False)
    """The ways that said why they can't, for the rest of this turn."""
    _shortened: "set[str]" = field(default_factory=set[str], init=False)
    """The searches hz made without the words the model had added."""
    _free: "set[int]" = field(default_factory=set[int], init=False)
    """The searches nothing private could have had a hand in: their pages open without a press."""
    count: "WebCount | None" = None
    """What goes out after something private was read; the turn and its helpers have one count together."""
    _asked: bool = field(default=False, init=False)
    _lock: threading.RLock = field(default_factory=threading.RLock, init=False)
    _mark: str = field(default_factory=lambda: f"web-{secrets.token_hex(6)}", init=False)

    @property
    def goes_to(self) -> str:
        """Who gets the words of the next search."""
        return next((way.goes_to for number, way in enumerate(self.ways) if number not in self._out), "")

    def search(self, words: str, wish: Wish = NOTHING_MORE) -> str:
        """Search the web; what the model hears of it.

        Raises:
            HeinzelError: If this turn may not, or nobody could; the text is for the model.
        """
        with self._lock:
            allowed, self.approved = self.approved, None
        if allowed is not None:
            return self._after_the_press(allowed)
        words = _plain(words)
        if not words:
            msg = "Name the words to search for"
            raise HeinzelError(msg)
        if len(words) > MOST_WORDS:
            msg = f"Search for fewer words: {MOST_WORDS} characters at most"
            raise HeinzelError(msg)
        private, left_out = self.private(), ""
        if private and (fewer := self._fewer(words)):
            left_out = f" hz left out what your person did not write; for all of “{words}” search again."
            words = fewer
        if private and (self.asks is None or self.asks.words(words)):
            return self._on_a_card(words)
        self._goes_out(words, private=private)
        theirs = not private or (self.asks is not None and self.asks.theirs(words))
        number, found = self._look_up(words, wish)
        with self._lock:
            self._free |= {number} if theirs else set()
        if not found:
            return f"{self._nothing(number)}{left_out}"
        more = "" if any(each.passages for each in found) else " Open a page by its number with web_fetch."
        if private and theirs and more:
            more = " These pages open at once. Open the best one by its number with web_fetch before you answer."
        if not theirs and more:
            more = f" {self.in_their_words(words) or 'Its pages open only after a press of your person.'}"
        return f"{self._who(number)} searched for “{words}”.{left_out}{more}\n\n{self._listed(number, found)}"

    def _goes_out(self, words: str, *, private: bool) -> None:
        """Let the words out without a card, and count that.

        Raises:
            HeinzelError: If they repeat the private profile of the person.
        """
        if self.repeats(words):
            raise HeinzelError(NOT_SENT)
        if private and self.count is not None:
            self.count.search()

    def _theirs_of(self, words: str) -> tuple[list[str], str]:
        """The words that are not the person's, and the search without them, if that one is theirs."""
        others = self.asks.others(words) if self.asks is not None else []
        rest = " ".join(each for each in words.split() if not set(_WORD.findall(each.casefold())) & set(others))
        good = others and says_something(rest) and self.asks is not None and self.asks.theirs(rest)
        return others, rest if good else ""

    def _fewer(self, words: str) -> str:
        """The search without the few words the model added, once: most of the time it finds the same, and opens it."""
        others, rest = self._theirs_of(words)
        few = len(others) * _OF_ALL <= len(words.split()) * _ADDED
        if self.asks is None or not rest or not few or (self.asks.words(words) and not self.asks.alone):
            return ""
        with self._lock:
            if words in self._shortened:
                return ""
            self._shortened.add(words)
        return rest

    def in_their_words(self, words: str) -> str:
        """How a search for these words becomes one whose pages open without a press; nothing if it can't."""
        others, rest = self._theirs_of(words)
        if not rest:
            return ""
        return (
            f"Its pages don't open without a press of your person: {', '.join(others)} is not in what they wrote. "
            f"Search again for exactly “{rest}”, then the pages it finds open at once."
        )

    def _look_up(self, words: str, wish: Wish = NOTHING_MORE) -> "tuple[int, list[Found]]":
        """Search by the first way that can; which search of the turn it was, and what it found.

        Raises:
            HeinzelError: If the turn has searched enough, or nobody could.
        """
        with self._lock:
            if len(self.searched) >= MOST_SEARCHES:
                msg = f"You searched {MOST_SEARCHES} times already, and that is all for this answer"
                raise HeinzelError(msg)
            stopped = Searched(words=words, goes_to=self.goes_to, why="it was stopped", at=datetime.now(UTC))
            number = len(self.searched)
            self.searched.append(stopped)
        done = stopped.model_copy(update={"why": "nobody here can search the web now"})
        found, whys = list["Found"](), list[str]()
        try:
            for each, way in enumerate(self.ways):
                if (known := self._out.get(each)) is not None:
                    whys.append(known)
                    continue
                done = done.model_copy(update={"goes_to": way.goes_to, "why": "it was stopped"})
                try:
                    found = way.search(words, wish)
                except SearchFailedError as exc:
                    whys.append(str(exc).rstrip("."))
                    if exc.lasting:
                        self._out[each] = whys[-1]
                    done = done.model_copy(update={"why": ". ".join(whys)})
                    continue
                done = done.model_copy(update={"found": len(found), "why": "", "instead": ". ".join(whys)})
                break
            else:
                done = done.model_copy(update={"why": ". ".join(whys) or done.why})
        finally:
            self._note(number, done)
        if done.why:
            msg = f"Not found out: {done.why}. Say so if it matters, and guess nothing"
            raise HeinzelError(msg)
        return number, found

    def _note(self, number: int, done: Searched) -> None:
        with self._lock:
            self.searched[number] = done
            self.notes.done(number + 1, done)

    def _on_a_card(self, words: str) -> str:
        with self._lock:
            if self._asked:
                raise HeinzelError(_ONE_CARD)
            self._asked = True
        if self.notes.ask(words, goes_to := self.goes_to) is False:  # a page waits for a press
            raise HeinzelError(_ONE_CARD)
        rest = (
            "Say in one short sentence that you need their answer there, and stop."
            if self.watched
            else "Finish without it, and say in one sentence of your report what you would look up."
        )
        where = "right below your answer" if self.watched else "in your chat in the app"
        return (
            f"Not searched: you have read your person's data, so a card {where} asks them whether "
            f"exactly these words may go to {goes_to}. hz tells you with their next message when they pressed. {rest} "
            "Don't guess what you would find."
        )

    def _after_the_press(self, words: str) -> str:
        """Search for what the person has allowed; where no result has words of its own, hz opens the first pages.

        Here no model chooses anything.
        """
        number, found = self._look_up(words)
        with self._lock:
            self._free.add(number)
        if not found:
            return self._nothing(number)
        said = f"{self._who(number)} searched for exactly “{words}”, as your person allowed."
        if any(each.passages for each in found):
            return f"{said}\n\n{self._listed(number, found)}"
        pages = list[Page]()
        while lacks := _BY_HZ - sum(page.state == "up" for page in pages):
            chosen = found[len(pages) : min(len(pages) + lacks, MOST_READ)]
            if not chosen:
                break
            with ThreadPoolExecutor(max_workers=len(chosen)) as pool:
                pages += pool.map(self.see, [each.address for each in chosen])
        self.pages += pages
        self._note(number, self.searched[number].model_copy(update={"read": len(pages)}))
        listed = self._listed(number, found)
        opened = [self._page(each, page) for each, page in enumerate(pages, self._first(number))]
        return "\n\n".join([f"{said} hz opened the first {len(pages)} pages.", *opened, listed])

    def addresses(self) -> list[tuple[str, Searched | None]]:
        """The address of every result of this turn, exactly as the search gave it: no model wrote one of them.

        Each with the search it came from, if opening it needs a press.
        """
        with self._lock:
            return [(each.address, None if n in self._free else self.searched[n]) for each, n in self._found]

    def result(self, number: int) -> str:
        """The address of one result.

        Raises:
            HeinzelError: If there is no such result.
        """
        with self._lock:
            if not 1 <= number <= len(self._found):
                msg = "There is no such page: name the number of a result, or the whole address"
                raise HeinzelError(msg)
            return self._found[number - 1][0].address

    # What the model hears: a stranger's words stand between marks nobody can know -------------------------------------

    def _who(self, number: int) -> str:
        done = self.searched[number]
        return f"{done.instead}, so {done.goes_to}" if done.instead else done.goes_to

    def _nothing(self, number: int) -> str:
        done = self.searched[number]
        return f"{self._who(number)} searched, and the web has nothing for “{done.words}”."

    def _first(self, search: int) -> int:
        """The number of the first result of this search."""
        with self._lock:
            return next((n for n, (_, each) in enumerate(self._found, 1) if each == search), len(self._found) + 1)

    def _listed(self, search: int, found: "list[Found]") -> str:
        with self._lock:
            first = len(self._found) + 1
            self._found += [(each, search) for each in found]
        lines, room = list[str](), _PASSAGES
        for number, each in enumerate(found, first):
            age = f" ({each.age})" if each.age else ""
            lines.append(f"{number}. {each.title or 'No title'}{age}\n{each.address}")
            passages = "\n".join(each.passages)
            if passages and room > 0:
                part = _cut(passages, min(room, _OF_ONE))
                room -= len(part)
                lines.append(part)
            elif each.text:
                lines.append(each.text)
        return "\n".join([f"{self._mark} begins", *lines, f"{self._mark} ends"])

    def _page(self, number: int, page: Page) -> str:
        if page.state != "up":
            return f"Page {number} could not be read: {page.why}."
        text = _cut(bare(page.text), _ROOM)  # the numbers of its links would open nothing here
        title = [f"Title: {page.title}"] if page.title else []
        head = [f"Page {number}:", f"{self._mark} begins", f"Address: {page.address}"]
        return "\n".join([*head, *title, text, f"{self._mark} ends"])


def turn_search(
    ways: "Sequence[SearchSource]",
    notes: "JournalNotes",
    rights: "TurnDataRights | None",
    job: "JobTurn | None",
    asks: "Asks | None" = None,
) -> TurnSearch:
    """What a turn in the chat, or this run of a `job`, may look up by the first of the `ways` that can.

    `asks` counts only where the person reads along, or if it says otherwise; without rights nobody knows that.
    """

    def has_read() -> bool:
        """Whether it has; an older hz in memory can't tell, and then it counts as if it had."""
        return rights is None or bool(getattr(rights, "has_read", lambda: True)())

    if job is not None:  # one without rights reads nothing of the person's
        holds = getattr(job, "holds_private", lambda: False)  # a task of an outside agent has heard its earlier runs
        return TurnSearch(ways, notes, lambda: holds() or (rights is not None and has_read()), watched=False)
    along = rights is not None and getattr(rights, "attended", False) is True
    press = notes.approved()
    named = [way for way in ways if press is not None and way.goes_to == press.goes_to]
    ways = [*named, *(way for way in ways if way not in named)]  # the one the card named is asked first
    search = TurnSearch(ways, notes, has_read, asks=asks if asks is not None and (along or asks.alone) else None)
    search.approved = _let_out(press, search.goes_to)
    return search


def _let_out(press: "SearchQuestion | None", goes_to: str) -> str | None:
    """The words a press lets out; none when they would go to somebody the card did not name, so hz asks anew."""
    search = press is not None and getattr(press, "kind", "search") in {"search", "pages"}
    return press.words if press is not None and search and press.goes_to == goes_to else None


def _cut(text: str, most: int) -> str:
    return text if len(text) <= most else f"{text[:most].rsplit(chr(10), 1)[0]}\n(cut here by hz)"


def _plain(words: str) -> str:
    """The words as the person can see all of them, on one line."""
    return " ".join(clean_text(cast("str", without_unseen(words))).split())

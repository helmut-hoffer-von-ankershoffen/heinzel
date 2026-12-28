"""“Undo” in words: which change of a Heinzel is meant (ADR 0220).

The page has a button for each change; in the chat a person says "undo" for the last one made here, whether it counted
at once or came by a press on a card, or names it: "undo funnier". What is taken back, and what goes with it, is the
same Undo as on the page (`_changes`). hz finds the change in its records, never the model. An "undo" right after an
undo takes back nothing older before the person has said that they mean it. Once a stranger's words are in the chat
there is no Undo in words, only the button of `_undo_button`.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._about_itself",
    "heinzel.modules.heinzel._artifact_refresh",
    "heinzel.modules.heinzel._changes",
    "heinzel.modules.heinzel._crew_words",
    "heinzel.modules.heinzel._job_records",
    "heinzel.modules.heinzel._older_in_memory",
    "heinzel.modules.heinzel._session_crud",
    "heinzel.modules.heinzel._tag_undo",
    "heinzel.modules.heinzel._turn_activity",
]

import contextlib
import re
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from functools import cached_property
from typing import TYPE_CHECKING, Final, Literal

from pydantic import ValidationError

from heinzel import HeinzelError
from heinzel.modules.heinzel._about_itself import withheld
from heinzel.modules.heinzel._artifact_refresh import brought_back
from heinzel.modules.heinzel._changes import Changes
from heinzel.modules.heinzel._crew_words import tags_back_line, undone_line
from heinzel.modules.heinzel._job_records import ANSWERED, CREW, RETIRED
from heinzel.modules.heinzel._older_in_memory import profile_of
from heinzel.modules.heinzel._session_crud import is_retired
from heinzel.modules.heinzel._tag_undo import stood_after_reading
from heinzel.modules.heinzel._turn_activity import interactive_turn_id

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Iterator, Sequence

    from pydantic import JsonValue

    from heinzel import SessionEvent
    from heinzel.kernel import Kernel
    from heinzel.modules.heinzel._change_models import Author, HeinzelChange
    from heinzel.modules.heinzel._session_crud import SessionCrud

LATELY: Final = timedelta(days=1)
"""How old the last change may be for an "undo" that names none: nobody means the Heinzel they made in spring."""
_LOOKED_AT: Final = 50
_NAME_LEFT_OUT: Final = "a Heinzel whose name is left out here"
_AS_LONG: Final = 4
"""So many letters at the beginning make two words the same one: “funnier” and “funny”."""
_NO_NAME: Final = frozenset(
    {
        *("undo", "revert", "take", "back", "that", "it", "this", "the", "a", "an", "last", "latest", "change"),
        *("changes", "please", "again", "of", "to", "my", "your", "and", "rückgängig", "mach", "mache", "nimm"),
        *("once", "more", "noch", "einmal", "mal", "nochmal"),
        *("zurück", "das", "die", "der", "den", "es", "letzte", "letzten", "änderung", "bitte", "wieder"),
    }
)
"""Words that say no more than "undo" does."""
UNDO_ASKED: Final = "crew.undo-asked"
"""The model was told to ask whether older changes shall go too: which ones, in which turn."""
_BY_HZ: Final = ("message-run-", "message-data-answer-", "message-search-answer-")
"""How the keys of messages begin that hz writes in the person's place: none of them is an answer."""
_SHORTEST: Final = 4
"""So many letters a word has to have to name something unasked: “undo that for me” names nothing."""
_BY_UNDO: Final = "undo-"
"""How the request begins with which an "undo" retires one, or brings it back."""
TAKEN: Final = "For this message something was taken back already; say what. Older changes wait for their next message"


@dataclass(frozen=True, slots=True)
class Last:
    """One thing that was done and still stands."""

    at: datetime
    session: str
    name: str
    did: Literal["made", "changed", "retired"]
    change: "HeinzelChange | None" = None
    said_with: str = ""
    """The answer or the pressed card it came with: "undo" takes back all of that."""
    by_undo: bool = False
    """It is retired because an "undo" took back that it was made: a second one does not bring it back."""
    back_from_a_read: bool = False
    """What an Undo brings back may be words that came from a read, so no chat names them."""

    @property
    def key(self) -> str:
        """How the model names it when hz has to ask which one."""
        return self.change.change_id if self.change is not None else self.did

    @property
    def line(self) -> str:
        """What it was, in one line."""
        return self.change.line if self.change is not None else self.did

    def undone(self, language: str, *, named: bool) -> str:
        """What the person reads once it is taken back. `named`: whether the chat may hear its name."""
        for part in self.change.undo.result if self.change is not None and self.change.undo is not None else []:
            if part.what == "tags":
                return tags_back_line(self.name if named and not self.back_from_a_read else "", part.now, language)
        name = (self.change.title if self.change is not None else "") or self.line
        return undone_line(name if named else "", self.change.kind if self.change is not None else "changed", language)


def _words(text: str) -> set[str]:
    return set(re.findall(r"\w+", text.casefold()))


def _same(one: str, other: str) -> bool:
    return one == other or (len(one) >= _AS_LONG and len(other) >= _AS_LONG and one[:_AS_LONG] == other[:_AS_LONG])


def _fits(last: Last, words: set[str]) -> int:
    """How well `words` name it: what is different counts more than what it is about."""
    parts = last.change.parts if last.change is not None else []
    differs = set[str]().union(*(_words(part.was) ^ _words(part.now) for part in parts))
    about = _words(last.name) | {last.did} | (_words(f"{last.change.title} {last.line}") if last.change else set[str]())
    return sum(
        2 if any(_same(word, each) for each in differs) else any(_same(word, each) for each in about) for word in words
    )


def meant(
    found: "Iterable[Last]", words: str, now: datetime, *, whom: bool = False, only_last: bool = False
) -> list[Last]:
    """The one that `words` name; what the last answer or card did when they name none; nothing when hz can't tell.

    `whom`: it was said which Heinzel, so one that an undo retired may be the one that shall come back.
    `only_last`: words that name something find nothing, and of the last answer it is the last thing it did.
    """
    newest = sorted(found, key=lambda each: each.at, reverse=True)
    if only_last:
        newest = [each for each in newest if not each.by_undo]
        return [each for each in newest[:1] if now - each.at <= LATELY] if not _words(words) - _NO_NAME else []
    if (exact := next((each for each in newest if each.key == words.strip()), None)) is not None:
        return [exact]
    named = _words(words) - _NO_NAME
    if not named:
        newest = [each for each in newest if whom or not each.by_undo]
        last = next((each for each in newest[:1] if now - each.at <= LATELY), None)
        together = last.said_with if last is not None else ""
        return [each for each in newest if each is last or (together and each.said_with == together)]
    best = max(newest, key=lambda each: _fits(each, named), default=None)  # of two that fit as well, the newer one
    return [best] if best is not None and _fits(best, named) else []


def which_one(found: "Iterable[Last]", heard: "Callable[[Last], str]", name: "Callable[[Last], str]") -> str:
    """What the model hears when hz can't tell which change is meant.

    `heard` and `name`: a change, and the name of its Heinzel, as this chat may hear them.
    """
    latest = sorted((each for each in found if not each.by_undo), key=lambda each: each.at, reverse=True)[:5]
    if not latest:
        return "Nothing was changed here that can be taken back. Say so"
    lines = "; ".join(f"{each.key} ({name(each)}: {heard(each)})" for each in latest)
    return (
        f"hz can't tell which change that is. The latest are: {lines}. If one of them is meant, call this again with "
        "its first word in `undo` and with its `name`, or with `last` and no `name` for all that the last answer did; "
        "else ask your person which"
    )


def unasked(last: "Sequence[Last]", words: str, message: str, lasts: "Lasts") -> bool:
    """Whether this would take back what was done before the last undo, and the person has not asked for that.

    They have when hz has just had them asked about it, or when their own `message` names it: `words` are the model's,
    and one that tries again can name a change its person never named.
    """
    if not last or lasts.undone_at is None or max(each.at for each in last) > lasts.undone_at:
        return False
    theirs = _words(message)
    said = {each for each in _words(words) - _NO_NAME if len(each) >= _SHORTEST and any(_same(each, w) for w in theirs)}
    # Whose change it is names no change: "Helga, undo that" is said to Helga. That one was made is named by its name.
    named = all(
        _words(each.name) & theirs
        if each.by_undo
        else _fits(each, said - (_words(each.name) if each.change else set()))
        for each in last
    )
    return not named and not {(each.session, each.key) for each in last} <= lasts.asked_about


def refused(read: str, *, already: str) -> str:
    """Why nothing is taken back in words now, for the model; empty when it may be.

    `read`: what of a stranger's was read or heard here, in words; `already`: why this message takes back no more.
    """
    if read:
        return (
            f"you read or heard {read} in this chat, so here nothing is taken back in words. Tell your person to press "
            "the Undo button: it stands with the change on the Heinzel's page"
        )
    return already


def _asked_in(event: "SessionEvent") -> frozenset[tuple[str, str]]:
    """Whose changes, and which, this question was about."""
    found = event.data.get("changes")
    pairs = [each for each in found if isinstance(each, list)] if isinstance(found, list) else []
    return frozenset((str(each[0]), str(each[1])) for each in pairs)


class Lasts:
    """What was done and still stands, from hz's records."""

    def __init__(self, crud: "SessionCrud", session: str, turn: str | None = None) -> None:
        """`session`: the Heinzel whose chat this is; `turn`: the one that answers its person's message now."""
        self._crud, self._session, self._turn = crud, session, turn
        self._known = dict[str, list[Last]]()
        self.undone_at: datetime | None = None
        """When something was taken back here for the last time, as far as what was asked for shows it."""

    def _undone(self, at: datetime) -> None:
        self.undone_at = max(at, self.undone_at or at)

    @cached_property
    def asked_about(self) -> frozenset[tuple[str, str]]:
        """What the Heinzel was to ask about right before this message, which is the answer to that whatever it says.

        A message that was sent before the question, or that comes after another one, is none.
        """
        events = self._crud.repository.control_read(self._session).events
        said = [each for each in events if each.kind == "message.accepted" and not (each.key or "").startswith(_BY_HZ)]
        now = next(
            (n for n, e in enumerate(said) if interactive_turn_id(str(e.data.get("message_id"))) == self._turn), None
        )
        if now is None:
            return frozenset()
        since = said[now - 1].seq if now else 0
        asked = next((e for e in reversed(events) if e.kind == UNDO_ASKED and since < e.seq < said[now].seq), None)
        return _asked_in(asked) if asked is not None else frozenset()

    def asked(self, words: str, among: "Iterable[Last] | None" = None) -> list[Last]:
        """What the Heinzel has just asked about and its person's answer is for, unless `words` name something.

        `among`: what an answer that names a Heinzel can be for; without it also what was done in another one's chat.
        """
        if _words(words) - _NO_NAME or not self.asked_about:
            return []
        if among is None:
            among = [
                *self.here(),
                *(each for one in sorted({of for of, _ in self.asked_about}) for each in self.of(one)),
            ]
        return list({(e.session, e.key): e for e in among if (e.session, e.key) in self.asked_about}.values())

    def choice(self, words: str, now: datetime, *, itself: bool) -> tuple[list[Last], list[Last], list[Last]]:
        """What there is to choose from here, what of it `words` mean, and what the person's answer is for.

        `itself`: this Heinzel was named. That may be who is spoken to, or whose change it is: where the change that is
        meant is another one's, hz can't tell, and nothing is.
        """
        here = self.here()
        own, keyed = [e for e in here if e.session == self._session], [e for e in here if e.key == words.strip()]
        asked = self.asked(words, own if itself else None)
        others = any(each.session != self._session for each in meant(here, words, now))
        if len(keyed) > 1 if not itself else others and not asked and not any(each in own for each in keyed):
            return here, [], []
        found = own if itself else here
        return found, meant(found, words, now), asked

    def ask_first(self, last: "Sequence[Last]", heard: "Callable[[Last], str]", name: "Callable[[Last], str]") -> str:
        """What the model hears where its person has to be asked about these; hz writes down that it was to ask.

        `heard` and `name`: a change, and the name of its Heinzel, as this chat may hear them.
        """
        if self._turn is not None:
            about: list[JsonValue] = [[each.session, each.key] for each in last]
            events = self._crud.repository.control_read(self._session).events
            before = [each for each in events if each.kind == UNDO_ASKED and each.turn == self._turn]
            if not before or _asked_in(before[-1]) != frozenset((each.session, each.key) for each in last):
                key = f"{self._turn}-undo-asked-{len(before)}"  # a turn that runs again may have to ask something else
                with self._crud.repository.control_writer(self._session) as writer:
                    writer.append(UNDO_ASKED, key=key, turn=self._turn, data={"changes": about})
        lines = "; ".join(f"{name(each)}: {heard(each)}" for each in last)
        return (
            f"Nothing was taken back now: the last thing here was an undo already. Done before it was: {lines}. Ask "
            "your person in one short sentence that names all of it whether that shall go too, and say what was undone "
            "last. Only when their next message wants it, call this again with `last` and no `name`"
        )

    def here(self) -> list[Last]:
        """What was done in this chat: with this Heinzel, and through it with others; not what was said to another."""
        events = self._crud.repository.control_read(self._session).events
        events = [event for event in events if event.kind in {CREW, ANSWERED}]
        own = [each for each in self.of(self._session) if each.change is not None and not each.change.through]
        found = {(each.session, each.key): each for event in events[-_LOOKED_AT:] for each in self._through(event)}
        for each in own:
            found.setdefault((each.session, each.key), each)
        return list(found.values())

    def heard_name(self, last: Last, *, hears_all: bool) -> str:
        """Its name for the model; one that came from a read is said only where such words may be heard."""
        hidden = not hears_all and ("", "name") in withheld(self._crud, last.session)
        return _NAME_LEFT_OUT if hidden else last.name

    def of(self, session: str) -> list[Last]:
        """Every change of one that can be taken back, by whom it may be."""
        if session not in self._known:
            self._known[session] = self._read(session)
        return self._known[session]

    def _read(self, session: str) -> list[Last]:
        with contextlib.suppress(HeinzelError, OSError, ValidationError):
            events = self._crud.repository.control_read(session).events
            name = profile_of(self._crud, session, events).name
            strange = {f"change-{each.seq}" for each in events if stood_after_reading(each)}
            changes = Changes(self._crud, session).seen(_LOOKED_AT).changes
            for change in changes:
                if change.undoes and bool(change.through) is (session != self._session):
                    self._undone(change.at)
            return [
                Last(
                    change.at,
                    session,
                    name,
                    "changed",
                    change,
                    change.turn_id or "",
                    back_from_a_read=change.change_id in strange,
                )
                for change in changes
                if change.undo is not None and not change.undone and not change.undoes
            ]
        return []

    def _through(self, event: "SessionEvent") -> "Iterator[Last]":
        """What one record of this chat did with another one, if that still stands.

        Yields:
            Each change, or that it was made or retired.
        """
        data = event.data
        if event.kind == CREW and event.turn:
            other, did = str(data.get("other")), data.get("did")
            ids = Changes(self._crud, other).said_in(event.turn) if did == "changed" else []
            if did == "changed" and not ids:  # it was brought back from being retired
                self._undone(event.ts)
        elif event.kind == ANSWERED and isinstance(data.get("made"), str):
            other, did, ids = str(data["made"]), "made", list[str]()
        elif event.kind == ANSWERED and isinstance(changed := data.get("changed"), dict):
            other, did = str(changed.get("session_id")), "retired" if changed.get("retired") is True else "changed"
            ids = [str(each) for each in named] if isinstance(named := changed.get("changes"), list) else []
        else:
            return
        with_it = event.turn or event.key or ""
        if did == "changed":
            yield from (replace(each, said_with=with_it) for each in self.of(other) if each.key in ids)
            return
        with contextlib.suppress(HeinzelError, OSError, ValidationError):
            theirs = self._crud.repository.control_read(other).events
            if is_retired(theirs) is (did == "retired"):
                gone = next((each.key or "" for each in reversed(theirs) if each.kind == RETIRED), "")
                by_undo = did == "retired" and gone.startswith(f"lifecycle-{_BY_UNDO}")
                if by_undo:
                    self._undone(event.ts)
                yield Last(event.ts, other, profile_of(self._crud, other, theirs).name, did, None, with_it, by_undo)  # type: ignore[arg-type]


def take_back(  # noqa: PLR0913, PLR0917 - whose change, which one, what goes with it, and who says so
    kernel: "Kernel | None", crud: "SessionCrud", session: str, change_id: str, also: list[str], by: "Author"
) -> None:
    """Undo one change. What may alert again by it waits for the person's press: nobody pressed Undo here."""
    Changes(crud, session, kernel).undo(change_id, also, by=by)
    if kernel is not None:
        brought_back(kernel, crud, session, pressed=False)


__all__ = ["LATELY", "TAKEN", "Last", "Lasts", "meant", "refused", "take_back", "unasked", "which_one"]

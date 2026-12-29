"""When a Heinzel makes a skill of what its person says, without being asked for one (ADR 0237).

The model has the idea, and hz decides what becomes of it: it counts at once, it stands on a card, or it is not
written. The model names what its person said, letter for letter, and hz looks that up among the messages the person
typed here themselves. Whether they asked for a skill, and whether something shall hold, hz reads from fixed words
(`_skill_plain`, `_skill_wish`, `_skill_words`).

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._came_through",
    "heinzel.modules.heinzel._crew_tools",
    "heinzel.modules.heinzel._job_journal",
    "heinzel.modules.heinzel._job_records",
    "heinzel.modules.heinzel._models",
    "heinzel.modules.heinzel._rewind",
    "heinzel.modules.heinzel._skill_ask",
    "heinzel.modules.heinzel._skill_plain",
    "heinzel.modules.heinzel._skill_wish",
    "heinzel.modules.heinzel._skill_words",
]

import contextlib
import re
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Final, Literal

from pydantic import ValidationError

from heinzel import Config, HeinzelError
from heinzel.modules.heinzel._came_through import came_through
from heinzel.modules.heinzel._crew_tools import own_words
from heinzel.modules.heinzel._job_journal import digest_of
from heinzel.modules.heinzel._job_records import ANSWERED
from heinzel.modules.heinzel._models import HeinzelSettings
from heinzel.modules.heinzel._rewind import gone
from heinzel.modules.heinzel._skill_ask import (
    ASKED,
    _open,  # pyright: ignore[reportPrivateUsage] - one rule for which cards wait
)
from heinzel.modules.heinzel._skill_plain import allows_again, asks_plainly, wants_it_used
from heinzel.modules.heinzel._skill_reason import Reason, SkillSaid
from heinzel.modules.heinzel._skill_wish import speaks_of_one, wish
from heinzel.modules.heinzel._skill_words import (
    holds,
    is_among,
    may_be_pasted,
    only_theirs,
    places,
    with_their_links,
)

if TYPE_CHECKING:
    from heinzel import SessionEvent
    from heinzel.modules.heinzel._session_crud import SessionCrud
    from heinzel.modules.heinzel._skill_models import Learns, SkillAsk
    from heinzel.modules.heinzel._skill_records import Known
    from heinzel.modules.heinzel._skill_shelf import SkillShelf

BY_ITSELF: Final = "skill.by-itself"
"""The person said in the chat whether this Heinzel makes skills by itself; `says` is what they said."""
WROTE: Final = "skill.wrote"
"""An answer wrote a skill at once: which one, which version, and whose idea it was."""
_LOOKED_AT: Final = 60
"""So many of the person's newest messages a skill can rest on."""
_LEAST: Final = 8
"""Fewer letters than this say nothing, unless they are the whole message."""
_LATELY: Final = timedelta(days=30)
_PAUSE: Final = timedelta(hours=1)
"""After such a gap between two messages another conversation begins."""
_NEW_A_DAY: Final = 1
_CHANGES_A_DAY: Final = 3
_NOT_SURE: Final = "hz is not sure that they asked for it in this message"
_LIMITED: Final = (
    "they spoke of a skill in other words than a plain wish, and what this rests on is not from after that, so it may "
    "be what they set a limit to"
)
_WAITS: Final = "a card about it waits for their yes already, and they did not say since then that it shall hold"
_SAY_IT: Final = (
    "If they asked for it just now, tell them that it counts when they say it plainly, in a message of its own, like "
    "“make a skill of that” or “change the skill”. Else don't bring it up"
)
_BY_HAND: Final = frozenset({"made", "changed", "by-hand"})

_WORD: Final = re.compile(r"[^\W\d_]{4,}")
_SAY_NOTHING: Final = frozenset(
    (
        *("skill", "skills", "when", "with", "your", "person", "somebody", "someone", "says", "this", "that", "them"),
        *("they", "from", "into", "what", "asks", "about", "using", "used", "every", "each", "does", "done", "make"),
        *("wenn", "eine", "einen", "einer", "jemand", "sagt", "dies", "diese", "dieser", "nach", "über", "oder"),
        *("nutzen", "nutze", "benutze", "wird", "werden", "soll", "nimm", "ihnen", "dann", "dein", "deine", "mach"),
    )
)
"""Words that stand in the purpose of any skill."""
_ALIKE: Final = 4
"""So many letters at the beginning make two words the same one, as for an Undo in words."""
_NEAR: Final = 0.5
_TWO: Final = 2


# What the person said -------------------------------------------------------------------------------------------------


def switched_on() -> bool:
    """Whether Settings let Heinzels make skills by themselves; read afresh, and off where it can't be read."""
    try:
        chosen = Config.load(Path.home()).settings(HeinzelSettings, "heinzel")
    except (HeinzelError, OSError, ValidationError, ValueError):
        return False
    return getattr(chosen, "learn_skills", False) is True  # a class from before an update in place has no such field


def learns(crud: "SessionCrud", session: str) -> "Learns":
    """Whether this Heinzel makes skills by itself: `off` for all in Settings, `told` not to in its chat, else `on`."""
    if not switched_on():
        return "off"
    events = crud.repository.control_read(session).events if session else []
    says = (event.data.get("says") for event in reversed(events) if event.kind == BY_ITSELF)
    return "told" if next((each for each in says if each in {"never", "again"}), "") == "never" else "on"


def _plain(text: str) -> str:
    return " ".join(text.casefold().split())


@dataclass(frozen=True, slots=True)
class Typed:
    """One message the person typed here."""

    seq: int
    text: str
    elsewhere: bool = False
    """Whether they wrote it at another computer of theirs (ADR 0243)."""


@dataclass(frozen=True, slots=True)
class Found:
    """Where the pieces stand that a skill rests on."""

    said: tuple[SkillSaid, ...] = ()
    """The messages, the first one first."""
    missing: str = ""
    """The first piece that stands nowhere."""
    pasted: bool = False
    """Whether one of them stands only in a message a part of which may be pasted."""
    holds: bool = False
    """Whether one of those messages says that it shall hold."""
    elsewhere: bool = False
    """Whether one of them was written at another computer: what rests on it waits for a press here."""


def typed(crud: "SessionCrud", session: str, events: "Sequence[SessionEvent]", after: int = 0) -> Iterator[Typed]:
    """The person's own messages in this chat that still count (ADR 0242), the newest first.

    `after`: none up to this place in the journal.

    Yields:
        Each message with its words.
    """
    left, out = _LOOKED_AT, gone(events)
    for event in reversed(events):
        if not left or event.seq <= after:
            return
        if event.kind != "message.accepted" or not own_words(event, "theirs") or event.seq in out:
            continue
        left -= 1
        with contextlib.suppress(HeinzelError, OSError):
            yield Typed(event.seq, crud.read_message(session, event).text, bool(came_through(event)))


def found(session: str, messages: Iterable[Typed], pieces: Sequence[str]) -> Found:
    """Look up what the person is said to have written, letter for letter but for its spaces and capitals."""
    own = [(each, _plain(only_theirs(each.text))) for each in messages]
    places = dict[int, Typed]()
    pasted = False
    for piece in pieces:
        wanted = _plain(only_theirs(piece)).strip(" .,;:!?…")
        there = [each for each, text in own if _stands_in(wanted, text)]
        if not there:
            return Found(missing=piece)
        best = next((each for each in there if not may_be_pasted(each.text)), there[0])
        pasted = pasted or may_be_pasted(best.text)
        places[best.seq] = best
    return Found(
        said=tuple(SkillSaid(session=session, seq=seq) for seq in sorted(places)),
        pasted=pasted,
        holds=any(holds(each.text) for each in places.values()),
        elsewhere=any(each.elsewhere for each in places.values()),
    )


def _stands_in(wanted: str, text: str) -> bool:
    if not wanted:
        return False
    if len(wanted) < _LEAST:
        return wanted == text.strip(" .,;:!?…")
    return re.search(rf"(?<!\w){re.escape(wanted)}(?!\w)", text) is not None


# What there is already ------------------------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Near:
    """A skill that a new one can be the double of."""

    name: str
    purpose: str
    """Empty where somebody else wrote it and nobody said yes to it yet."""
    where: Literal["on", "off", "waits", "retired", "elsewhere"]


def _words(name: str, description: str) -> set[str]:
    return set(_WORD.findall(f"{name.replace('-', ' ')} {description}".casefold())) - _SAY_NOTHING


def near(name: str, description: str, every: Iterable[Near]) -> Near | None:
    """The skill that is most like a new one, by the words of its name and of what it is for; None when none is."""
    mine = {each[:_ALIKE] for each in _words(name, description)}
    best, most = None, 0.0
    for each in every:
        its = {word[:_ALIKE] for word in _words(each.name, each.purpose)}
        both = len(mine & its)
        share = 1.0 if each.name == name else both / min(len(mine), len(its)) if both >= _TWO else 0.0
        if share >= _NEAR and share > most:
            best, most = each, share
    return best


# What becomes of it ---------------------------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Judged:
    """Whose idea it is, and what speaks against it counting at once."""

    reason: Reason = field(default_factory=Reason)
    card: str = ""
    """Why it stands on a card, for the model; empty: nothing here speaks against it."""


@dataclass(slots=True)
class Ideas:
    """What becomes of a skill that the person did not ask for in their newest message."""

    crud: "SessionCrud"
    session: str
    message: str = ""
    """What the person has just typed here themselves; empty in a run, and when somebody else wrote it."""
    heard: str = ""
    """The newest message as the model hears it, whoever wrote it."""
    run: bool = False
    called: str = ""
    """What the person calls this Heinzel: a wish may begin with it."""

    def learns(self) -> "Learns":
        """Whether it may have such an idea at all."""
        return learns(self.crud, self.session)

    def _wish(self) -> str:
        return wish(self.message if self.run or self.message.strip() else self.heard, self.called)

    def asked(self) -> bool:
        """Whether the whole newest message asks for a skill."""
        return self._wish() == "asked"

    def allowed_again(self) -> bool:
        """Whether the whole newest message takes back that no skill comes by itself here."""
        return allows_again(self.message, self.called)

    def wanted_again(self, name: str) -> bool:
        """Whether the whole newest message says that this skill, which is off here, shall be used again."""
        return wants_it_used(self.message, name, self.called)

    def judge(
        self, shelf: "SkillShelf", known: "Known | None", wanted: "SkillAsk", pieces: Sequence[str], *, repeats: bool
    ) -> Judged:
        """Whose idea this is, and whether hz lets it count at once.

        A plain wish counts whatever else is so. A message that may be one is a card, never more; what the person said
        no to stays so. Nothing counts at once while they speak of skills in other words: they may have set a limit.

        `repeats`: it opened a skill that was written after a read, and may repeat it.

        Raises:
            HeinzelError: If it is not written at all; the text is for the model.
        """
        wished = self._wish()
        if wished == "asked" or (wished == "maybe" and not self.message.strip()):
            # written elsewhere, where nobody can say by whom: a card, as it always was
            return Judged(Reason("asked")) if self.message.strip() else Judged()
        if known is not None and _only_named(known, wanted):
            return Judged(Reason("asked"))  # its words tell the model to do it only when asked; one press takes it back
        events = self.crud.repository.control_read(self.session).events
        if wished == "maybe":
            return self._maybe(shelf, known, wanted, pieces, repeats=repeats)
        self._may(events)
        own = self._own(shelf, known, wanted, pieces, repeats=repeats)
        return Judged(own.reason, own.card or _NOT_SURE) if speaks_of_one(self.message) else own

    def _maybe(
        self, shelf: "SkillShelf", known: "Known | None", wanted: "SkillAsk", pieces: Sequence[str], *, repeats: bool
    ) -> Judged:
        """What becomes of it where the message may ask for it: a card at least, but for what they said no to.

        Raises:
            HeinzelError: If they did not want this very thing not long ago.
        """
        events = self.crud.repository.control_read(self.session).events
        self._refused_before(shelf, known, wanted, events, _SAY_IT)
        with contextlib.suppress(HeinzelError):
            self._may(events)
            own = self._own(shelf, known, wanted, pieces, repeats=repeats)
            return Judged(own.reason, own.card or _NOT_SURE)
        return Judged(card=_NOT_SURE)

    def _own(
        self, shelf: "SkillShelf", known: "Known | None", wanted: "SkillAsk", pieces: Sequence[str], *, repeats: bool
    ) -> Judged:
        """What becomes of an idea of its own.

        Raises:
            HeinzelError: If it is not written at all.
        """
        events = self.crud.repository.control_read(self.session).events
        if self.run:
            self._refused_before(shelf, known, wanted, events)
            return Judged(Reason("own"))
        messages = list(typed(self.crud, self.session, events, self._no_source(events)))
        place = self._found(messages, pieces)
        self._refused_before(shelf, known, wanted, events)
        why = _for_a_card(shelf, known, wanted, place, messages) or self._limit(shelf, known, wanted, place, messages)
        if not why and repeats:
            why = "you opened a skill here that was written after reading something private or from outside"
        return Judged(Reason("own", said=place.said), why or self._too_many(wanted, events))

    def _limit(
        self,
        shelf: "SkillShelf",
        known: "Known | None",
        wanted: "SkillAsk",
        place: Found,
        messages: Sequence[Typed],
    ) -> str:
        """Why an idea waits for a yes because of what came before it, for the model; empty when it need not.

        “Change the skill, but ask me first” holds beyond its own message: whatever stands in it or before it is no
        source any more that counts at once. And while a card about the same skill waits, only a rule they said after it
        does; else the answer after the card would do what the card asks.
        """
        first = min((each.seq for each in place.said), default=0)
        if any(
            each.seq >= first and speaks_of_one(each.text) and not asks_plainly(each.text, self.called)
            for each in messages
        ):
            return _LIMITED
        events = self.crud.repository.control_read(self.session).events
        cards = self._about(shelf, known, wanted, _open(events))
        return _WAITS if any(each.seq >= first or not place.holds for each in cards) else ""

    def _may(self, events: "Sequence[SessionEvent]") -> None:
        """Raises where the person wants none made by itself.

        Raises:
            HeinzelError: Then.
        """
        now = self.learns()
        if now != "on":
            where = "switched that off in Settings" if now == "off" else "told you here to make none by yourself"
            msg = (
                f"Nothing was written: your person {where}. You write or change a skill only when they ask for it in "
                "a message of its own, like “make a skill of that”. Do the work, and don't bring it up"
            )
            raise HeinzelError(msg)
        if self._same_talk(events):
            msg = "Nothing was written: your person said that no skill is made of this. Don't bring it up again"
            raise HeinzelError(msg)

    @staticmethod
    def _no_source(events: "Sequence[SessionEvent]") -> int:
        """Up to where the person said that nothing is a source for a skill."""
        return max((e.seq for e in events if e.kind == BY_ITSELF and e.data.get("says") == "not-this"), default=0)

    def _same_talk(self, events: "Sequence[SessionEvent]") -> bool:
        """Whether the conversation still goes on in which the person said “not of this”."""
        at = self._no_source(events)
        if not at:
            return False
        before = events[at - 1].ts
        for event in events[at:]:
            if event.kind == "message.accepted" and own_words(event, "theirs"):
                if event.ts - before >= _PAUSE:
                    return False
                before = event.ts
        return True

    def _found(self, messages: Sequence[Typed], pieces: Sequence[str]) -> Found:
        """Where the pieces stand.

        Raises:
            HeinzelError: If there is none, or one stands nowhere.
        """
        if not pieces:
            msg = (
                "Nothing was written: your person did not ask for a skill in this message. If it rests on something "
                "they said here, give it in `your_person_said`, copied letter for letter from their own messages, one "
                "to three pieces. If they said nothing of the kind, leave it"
            )
            raise HeinzelError(msg)
        place = found(self.session, messages, pieces)
        if place.missing:
            msg = (
                f"Nothing was written: “{place.missing[:80]}” does not stand in what your person typed here "
                "themselves. Copy it letter for letter from their own messages, not from a quote, a page or an "
                "answer of yours; if it isn't there, leave it"
            )
            raise HeinzelError(msg)
        return place

    def _refused_before(
        self,
        shelf: "SkillShelf",
        known: "Known | None",
        wanted: "SkillAsk",
        events: "Sequence[SessionEvent]",
        then: str = "Don't bring it up",
    ) -> None:
        """Raises where the person did not want this very thing not long ago.

        Raises:
            HeinzelError: Then.
        """
        since = datetime.now(UTC) - _LATELY
        if known is not None and _took_back(shelf, known, self.session, since):
            msg = (
                f"Nothing was written: your person took back what you wrote in “{known.name}” not long ago. It is "
                f"changed only when they ask for it. {then}"
            )
            raise HeinzelError(msg)
        if self._turned_down(shelf, known, wanted, events, since):
            what = "this" if known is None else f"a change of “{known.name}”"
            msg = f"Nothing was written: your person said no to {what} on a card not long ago. {then}"
            raise HeinzelError(msg)

    def _turned_down(
        self,
        shelf: "SkillShelf",
        known: "Known | None",
        wanted: "SkillAsk",
        events: "Sequence[SessionEvent]",
        since: datetime,
    ) -> bool:
        """Whether the person said no on a card, since then, to this skill, one near to it or any change of it."""
        said_no = {e.key for e in events if e.kind == ANSWERED and e.data.get("yes") is False and e.ts >= since}
        if not said_no:
            return False
        cards = [e for e in events if e.kind == ASKED and e.key in said_no and e.data.get("did") != "retire"]
        digest = digest_of(wanted.model_dump(mode="json"))
        return any(e.data.get("digest") == digest for e in cards) or bool(self._about(shelf, known, wanted, cards))

    def _about(
        self, shelf: "SkillShelf", known: "Known | None", wanted: "SkillAsk", cards: "Sequence[SessionEvent]"
    ) -> "list[SessionEvent]":
        """Those of the cards about this skill, under any name it had; for a new one also about one near to it."""
        if not cards:
            return []
        if known is None:
            return [
                e
                for e in cards
                if e.data.get("skill") == wanted.name
                or (
                    e.data.get("did") == "new"
                    and near(wanted.name, wanted.description, [Near(*self._on_the_card(e), "waits")]) is not None
                )
            ]
        versions = shelf.versions(known)
        names = {known.name, *(each.name for each in versions)}
        made = min((each.at for each in versions), default=None)
        # not of another one before it
        return [e for e in cards if e.data.get("skill") in names and (made is None or e.ts >= made)]

    def _on_the_card(self, asked: "SessionEvent") -> tuple[str, str]:
        """The name and the purpose of the skill on a card; the name alone where the rest can't be read."""
        stored: object = None
        with contextlib.suppress(HeinzelError, OSError):
            stored = self.crud.read_body(self.session, asked)
        skill = stored.get("skill") if isinstance(stored, dict) else None
        purpose = skill.get("description") if isinstance(skill, dict) else None
        return str(asked.data.get("skill") or ""), purpose if isinstance(purpose, str) else ""

    @staticmethod
    def _too_many(wanted: "SkillAsk", events: "Sequence[SessionEvent]") -> str:
        """Why it is enough for today; one that was asked for never counts."""
        today = datetime.now(UTC).astimezone().date()
        own = [
            e.data.get("did")
            for e in events
            if e.kind == WROTE and e.data.get("how") == "own" and e.ts.astimezone().date() == today
        ]
        new = own.count("new")
        if wanted.did == "new":
            return "one new skill a day is all you make by yourself" if new >= _NEW_A_DAY else ""
        return "three changes a day are all you make by yourself" if len(own) - new >= _CHANGES_A_DAY else ""


def _only_named(known: "Known", wanted: "SkillAsk") -> bool:
    """Whether a change is only about what the skill is called."""
    same = (wanted.description, wanted.text.strip()) == (wanted.was_description, wanted.was_text.strip())
    same = same and wanted.files == wanted.was_files and set(wanted.needs) == set(known.needs)
    return wanted.did == "change" and bool(wanted.new_name) and wanted.new_name != wanted.name and same


def _took_back(shelf: "SkillShelf", known: "Known", session: str, since: datetime) -> bool:
    """Whether the person took a version of this Heinzel back since then."""
    versions = {each.number: each for each in shelf.versions(known)}
    for each in versions.values():
        if each.at < since:
            continue
        gone = each.undoes if each.what == "undone" else each.number - 1 if each.what == "back" else None
        of = versions.get(gone) if gone is not None else None
        if of is not None and of.by.heinzel == session:
            return True
    return False


def _for_a_card(
    shelf: "SkillShelf", known: "Known | None", wanted: "SkillAsk", place: Found, messages: Sequence[Typed]
) -> str:
    """Why an idea of its own waits for a yes, for the model; empty when it need not."""
    fine = places(f"{wanted.was_description}\n{wanted.was_text}")
    fine |= {
        place for each in messages if not may_be_pasted(each.text) for place in places(with_their_links(each.text))
    }
    versions = shelf.versions(known) if known is not None else []
    by_hand = any(each.by.heinzel is None and each.what in _BY_HAND for each in versions)
    against = (
        (place.elsewhere, "they wrote it at another computer"),
        (
            place.pasted,
            "they said it only in a long message, or in one with several lines or a colon, which may be pasted",
        ),
        (
            known is None and len(place.said) < _TWO and not place.holds,
            "they said it only once, and not that it shall hold from now on",
        ),
        (set(wanted.needs) - set(known.needs if known is not None else ()), "it asks for something new"),
        (wanted.files, "it has a file beside it"),
        (
            any(not is_among(each, fine) for each in places(f"{wanted.description}\n{wanted.text}")),
            "it holds a link, an address or a number that your person did not write",
        ),
        (known is not None and known.source, "somebody else wrote this skill"),
        (by_hand and not place.holds, "your person wrote in this skill themselves"),
    )
    return next((why for so, why in against if so), "")


__all__ = [
    "BY_ITSELF",
    "WROTE",
    "Found",
    "Ideas",
    "Judged",
    "Near",
    "Typed",
    "found",
    "learns",
    "near",
    "switched_on",
    "typed",
]

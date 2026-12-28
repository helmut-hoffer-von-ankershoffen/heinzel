"""When a Heinzel makes a skill of what its person says, without being asked for one (ADR 0237).

The model has the idea, and hz decides what becomes of it: it counts at once, it stands on a card, or it is not
written. The model names what its person said, letter for letter, and hz looks that up among the messages the person
typed here themselves. Quotes, code, links and what was passed on are none of their words. Whether they asked for a
skill, and whether something shall hold, hz reads from fixed words, in the manner of `_alert_word`.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._crew_tools",
    "heinzel.modules.heinzel._job_journal",
    "heinzel.modules.heinzel._job_records",
    "heinzel.modules.heinzel._models",
    "heinzel.modules.heinzel._skill_ask",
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
from heinzel.modules.heinzel._alert_word import (
    _LINK,  # pyright: ignore[reportPrivateUsage] - one rule for what a person's own words are
    _OTHERS,  # pyright: ignore[reportPrivateUsage] - as above
    _PASSED_ON,  # pyright: ignore[reportPrivateUsage] - as above
    _QUOTED,  # pyright: ignore[reportPrivateUsage] - as above
)
from heinzel.modules.heinzel._asked_for import (
    _ASKS,  # pyright: ignore[reportPrivateUsage] - one rule for a wish
    _NO,  # pyright: ignore[reportPrivateUsage] - as above
    split,
)
from heinzel.modules.heinzel._crew_tools import own_words
from heinzel.modules.heinzel._job_journal import digest_of
from heinzel.modules.heinzel._job_records import ANSWERED
from heinzel.modules.heinzel._models import HeinzelSettings
from heinzel.modules.heinzel._skill_ask import ASKED
from heinzel.modules.heinzel._skill_records import Reason, SkillSaid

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
_LONG: Final = 1_000
"""A message with more letters may be pasted: a piece that stands only there is not surely the person's own."""
_LEAST: Final = 8
"""Fewer letters than this say nothing, unless they are the whole message."""
_LATELY: Final = timedelta(days=30)
_PAUSE: Final = timedelta(hours=1)
"""After such a gap between two messages another conversation begins."""
_NEW_A_DAY: Final = 1
_CHANGES_A_DAY: Final = 3
_BY_HAND: Final = frozenset({"made", "changed", "by-hand"})

_SKILL: Final = re.compile(r"\bskills?\b", re.IGNORECASE)
_MAKE: Final = re.compile(
    r"\b(?:make|create|write|save|keep|turn|put|build|add|change|update|remember|fix|rename|adjust|correct|extend|note"
    r"|store|learn|mach\w*|erstell\w*|schreib\w*|speicher\w*|merk\w*|leg\w*|änder\w*|pass\w*"
    r"|ergänz\w*|nimm|bau\w*|korrigier\w*|verbesser\w*|notier\w*|lern\w*)\b"
    r"|\b(?:want|need|(?:woul)?d\s+like|will|möchte|brauch\w*|hätte(?:\s+gern\w*)?)\s+(?:an?|one|einen|dafür|daraus|this|that"
    r"|das)\b",
    re.IGNORECASE,
)
_NO_SKILL: Final = re.compile(r"\b(?:no|without|ohne)\s+(?:\w+\s+)?skills?\b", re.IGNORECASE)
_REMEMBER_HOW: Final = re.compile(
    r"\bremember\s+(?:how|the\s+way)\b|\b(?:write|note)\s+down\s+how\b|\bmerk\w*\s+(?:dir|euch)\b[^.!?]{0,40}\bwie\b"
    r"|\b(?:schreib|notier)\w*\s+(?:dir\s+)?(?:bitte\s+)?auf\s*,?\s+wie\b",
    re.IGNORECASE,
)
_WHAT_FIRST: Final = re.compile(
    r"^\W*(?:(?:and|but|so|und|aber|also)\W+)?(?:what|when|where|who|why|how|which|was|wann|wo|wer|warum|wie|welche\w*)\b",
    re.IGNORECASE,
)
_HOLDS: Final = re.compile(
    r"\bfrom\s+now\s+on\b|\b(?:the\s+)?next\s+time\b|\balways\b|\bin\s+(?:the\s+)?future\b|\bab\s+(?:jetzt|sofort)\b"
    r"|\b(?:zu)?künftig\b|\bin\s+zukunft\b|\bnächstes\s+mal\b|\bimmer\b",
    re.IGNORECASE,
)
_HOLDS_NOT: Final = re.compile(
    r"\b(?:as|like|not|almost|nearly|wie|nicht|fast|beinahe)\s+(?:always|immer)\b|\bimmer\s+(?:noch|wieder|mehr)\b",
    re.IGNORECASE,
)
_MAIL_BELOW: Final = re.compile(
    r"^\s*-{2,}\s*(?:original|forwarded|ursprüngliche|weitergeleitete)\b|^\s*(?:on|am)\b.{4,80}\b(?:wrote|schrieb)\b.*:\s*$",
    re.IGNORECASE | re.MULTILINE,
)
_PLACE: Final = re.compile(
    r"\bhttps?://[^\s<>()\"'“”„`]+|\bwww\.[^\s<>()\"'“”„`]+|[\w.+-]+@[\w-]+(?:\.[\w-]+)+"
    r"|\b(?:[a-z0-9-]+\.)+(?:com|org|net|de|eu|io|app|dev|info|ch|at)\b",
    re.IGNORECASE,
)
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


def only_theirs(message: str) -> str:
    """A message without what stands in quotes, in code or in a link, and without a mail that was put below it."""
    for form in (_PASSED_ON, _MAIL_BELOW):
        if (found := form.search(message)) is not None:
            message = message[: found.start()]
    return _QUOTED.sub(" ", _LINK.sub(" ", message))


def _is_a_wish(piece: str) -> bool:
    if piece.rstrip().endswith("?") and (_WHAT_FIRST.search(piece) or not _ASKS.search(piece)):
        return False
    return not _NO.search(piece) and not _NO_SKILL.search(piece)


def _asks_for_a_skill(piece: str) -> bool:
    if (found := _REMEMBER_HOW.search(piece)) is None and (found := _SKILL.search(piece)) is None:
        return False
    named = _SKILL.search(piece) is not None and _MAKE.search(piece) is not None
    return (named or _REMEMBER_HOW.search(piece) is not None) and not _OTHERS.search(piece[: found.start()])


def holds(message: str) -> bool:
    """Whether this message says that something shall be so from now on."""
    pieces = [_HOLDS_NOT.sub(" ", each) for each in split(only_theirs(message))]
    return any(
        (found := _HOLDS.search(each)) is not None
        and not (each.rstrip().endswith("?") and not _ASKS.search(each))
        and not _OTHERS.search(each[: found.start()])
        for each in pieces
    )


def wish(message: str) -> Literal["asked", "holds", ""]:
    """What the person's own message wants: a skill, or that something holds from now on; a no is never `asked`."""
    pieces = split(only_theirs(message))
    if any(_is_a_wish(each) and _asks_for_a_skill(each) for each in pieces):
        return "asked"
    return "holds" if holds(message) else ""


def _plain(text: str) -> str:
    return " ".join(text.casefold().split())


@dataclass(frozen=True, slots=True)
class Typed:
    """One message the person typed here."""

    seq: int
    text: str


@dataclass(frozen=True, slots=True)
class Found:
    """Where the pieces stand that a skill rests on."""

    said: tuple[SkillSaid, ...] = ()
    """The messages, the first one first."""
    missing: str = ""
    """The first piece that stands nowhere."""
    is_long: bool = False
    """Whether one of them stands only in a message that may be pasted."""
    holds: bool = False
    """Whether one of those messages says that it shall hold."""


def typed(crud: "SessionCrud", session: str, events: "Sequence[SessionEvent]", after: int = 0) -> Iterator[Typed]:
    """The person's own messages in this chat, the newest first.

    `after`: none up to this place in the journal.

    Yields:
        Each message with its words.
    """
    left = _LOOKED_AT
    for event in reversed(events):
        if not left or event.seq <= after:
            return
        if event.kind != "message.accepted" or not own_words(event, "theirs"):
            continue
        left -= 1
        with contextlib.suppress(HeinzelError, OSError):
            yield Typed(event.seq, crud.read_message(session, event).text)


def found(session: str, messages: Iterable[Typed], pieces: Sequence[str]) -> Found:
    """Look up what the person is said to have written, letter for letter but for its spaces and capitals."""
    own = [(each, _plain(only_theirs(each.text))) for each in messages]
    places = dict[int, Typed]()
    is_long = False
    for piece in pieces:
        wanted = _plain(only_theirs(piece)).strip(" .,;:!?…")
        there = [each for each, text in own if _stands_in(wanted, text)]
        if not there:
            return Found(missing=piece)
        best = next((each for each in there if len(each.text) <= _LONG), there[0])
        is_long = is_long or len(best.text) > _LONG
        places[best.seq] = best
    return Found(
        said=tuple(SkillSaid(session=session, seq=seq) for seq in sorted(places)),
        is_long=is_long,
        holds=any(holds(each.text) for each in places.values()),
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

    def learns(self) -> "Learns":
        """Whether it may have such an idea at all."""
        return learns(self.crud, self.session)

    def judge(
        self, shelf: "SkillShelf", known: "Known | None", wanted: "SkillAsk", pieces: Sequence[str], *, repeats: bool
    ) -> Judged:
        """Whose idea this is, and whether hz lets it count at once.

        `repeats`: it opened a skill that was written after a read, and may repeat it.

        Raises:
            HeinzelError: If it is not written at all; the text is for the model.
        """
        if wish(self.message) == "asked":
            return Judged(Reason("asked"))
        if not self.run and not self.message.strip() and wish(self.heard) == "asked":
            return Judged()  # written elsewhere, where nobody can say by whom: a card, as it always was
        if wanted.did == "change" and _only_named(wanted):
            return Judged(Reason("asked"))  # the tool does it only when asked, and one press takes it back
        events = self.crud.repository.control_read(self.session).events
        self._may(events)
        if self.run:
            self._refused_before(shelf, known, wanted, events)
            return Judged(Reason("own"))
        messages = list(typed(self.crud, self.session, events, self._no_source(events)))
        place = self._found(messages, pieces)
        self._refused_before(shelf, known, wanted, events)
        why = _for_a_card(shelf, known, wanted, place, messages)
        if not why and repeats:
            why = "you opened a skill here that was written after reading something private or from outside"
        return Judged(Reason("own", said=place.said), why or self._too_many(wanted, events))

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
                "so many words, like “make a skill of that”. Do the work, and don't bring it up"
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
        self, shelf: "SkillShelf", known: "Known | None", wanted: "SkillAsk", events: "Sequence[SessionEvent]"
    ) -> None:
        """Raises where the person did not want this very thing not long ago.

        Raises:
            HeinzelError: Then.
        """
        since = datetime.now(UTC) - _LATELY
        if known is None and any(each.name == wanted.name and each.state == "retired" for each in shelf.all()):
            msg = (
                f"Nothing was written: your person put the skill “{wanted.name}” in the trash. It comes back, or is "
                "written anew, only when they ask for it. Don't bring it up"
            )
            raise HeinzelError(msg)
        if known is not None and _took_back(shelf, known, self.session, since):
            msg = (
                f"Nothing was written: your person took back what you wrote in “{known.name}” not long ago. It is "
                "changed only when they ask for it. Don't bring it up"
            )
            raise HeinzelError(msg)
        said_no = {e.key for e in events if e.kind == ANSWERED and e.data.get("yes") is False and e.ts >= since}
        turned_down = [e for e in events if e.kind == ASKED and e.key in said_no]
        digest = digest_of(wanted.model_dump(mode="json"))
        if any(
            e.data.get("digest") == digest or (wanted.did == "new" and e.data.get("skill") == wanted.name)
            for e in turned_down
        ):
            msg = "Nothing was written: your person said no to this on a card not long ago. Don't bring it up"
            raise HeinzelError(msg)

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


def _only_named(wanted: "SkillAsk") -> bool:
    """Whether a change is only about what the skill is called."""
    same = (wanted.description, wanted.text.strip()) == (wanted.was_description, wanted.was_text.strip())
    return bool(wanted.new_name) and wanted.new_name != wanted.name and same and wanted.files == wanted.was_files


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
    before = f"{wanted.was_description}\n{wanted.was_text}".casefold()
    theirs = "\n".join(each.text for each in messages).casefold()
    links = [each.rstrip(".,;:!?") for each in _PLACE.findall(f"{wanted.description}\n{wanted.text}".casefold())]
    versions = shelf.versions(known) if known is not None else []
    by_hand = any(each.by.heinzel is None and each.what in _BY_HAND for each in versions)
    against = (
        (place.is_long, "they said it only in a long message, which may be pasted"),
        (
            known is None and len(place.said) < _TWO and not place.holds,
            "they said it only once, and not that it shall hold from now on",
        ),
        (set(wanted.needs) - set(known.needs if known is not None else ()), "it asks for something new"),
        (wanted.files, "it has a file beside it"),
        (
            any(link not in before and link not in theirs for link in links),
            "it holds a link or an address that your person did not write",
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
    "holds",
    "learns",
    "near",
    "only_theirs",
    "switched_on",
    "typed",
    "wish",
]

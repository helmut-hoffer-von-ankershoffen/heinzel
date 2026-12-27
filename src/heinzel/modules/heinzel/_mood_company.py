"""With whom a Heinzel was together, and since when nothing has happened to it: company and boredom (ADR 0221).

A talk with its person makes a Heinzel happy, and so does an exchange with another one that was answered. Each counts
once a day, so nobody writes for the mood's sake: a second message on that day changes nothing, and one that nobody
answers never does.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._about_itself",
    "heinzel.modules.heinzel._job_journal",
    "heinzel.modules.heinzel._older_in_memory",
]

import contextlib
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import TYPE_CHECKING, Final

from pydantic import ValidationError

from heinzel import HeinzelError, SessionEvent
from heinzel.modules.heinzel._about_itself import withheld
from heinzel.modules.heinzel._job_journal import JobJournal
from heinzel.modules.heinzel._job_records import ANSWERED, ENDED, STARTED
from heinzel.modules.heinzel._message_journal import MessageFacts, MessageJournal, message_store
from heinzel.modules.heinzel._message_models import STEPS, Address
from heinzel.modules.heinzel._mood import A_DAY, Happened
from heinzel.modules.heinzel._older_in_memory import jobs_of

if TYPE_CHECKING:
    from heinzel.modules.heinzel._session_crud import SessionCrud

BY_HZ: Final = ("message-run-", "message-data-answer-")
"""How the keys of messages begin that hz writes in the person's place."""
_SIGNS: Final = frozenset({"message.accepted", STARTED, ENDED, ANSWERED, "draft.published", "mood.thanked"})
"""The records that say that somebody spoke with it, or that it had work; its dream at night is neither."""


@dataclass(slots=True)
class _Met:
    """What the messages of all Heinzels say of one of them."""

    exchanges: list[tuple[Address, datetime]] = field(default_factory=list[tuple[Address, datetime]])
    written_to: datetime | None = None


type _Seen = tuple[tuple[str, int, int], ...]
_met: dict[str, tuple[_Seen, dict[str, _Met]]] = {}
"""What was read last, for each store of messages: a list of twenty Heinzels must not read them twenty times."""


def with_its_person(events: Iterable[SessionEvent], now: datetime, *, asked: bool) -> Iterable[Happened]:
    """The talks with its person, one for each day at the last word of it."""
    last = dict[object, datetime]()
    for each in _that_count(events, asked=asked):
        if each.kind == "message.accepted" and each.key and not each.key.startswith(BY_HZ):
            last[each.ts.astimezone(now.tzinfo).date()] = each.ts
    return (Happened("talked", at) for at in last.values())


def with_others(crud: "SessionCrud", session: str, now: datetime, *, hears_all: bool) -> list[Happened]:
    """The exchanges that were answered, one for each day and each of the others."""
    last = dict[object, tuple[Address, datetime]]()
    for other, at in _of(crud, session).exchanges:
        if now - at < A_DAY:
            last[other.place, at.astimezone(now.tzinfo).date()] = other, at
    return [
        Happened("exchanged", at, "/".join(other.place), _name(crud, other, hears_all=hears_all))
        for other, at in last.values()
    ]


def quiet_since(crud: "SessionCrud", session: str, events: Sequence[SessionEvent], *, asked: bool) -> datetime | None:
    """Since when nobody spoke with it and nothing was done; None for one whose jobs are all paused."""
    signs = [each.ts for each in _that_count(events, asked=asked) if each.kind in _SIGNS]
    written = _of(crud, session).written_to
    jobs = jobs_of(JobJournal(crud), session, list(events))
    if not events or (jobs and all(each.paused for each in jobs)):
        return None
    return max([events[0].ts, *signs, *([written] if written is not None else [])])


def _that_count(events: Iterable[SessionEvent], *, asked: bool) -> list[SessionEvent]:
    """While it answers, the message it answers doesn't count yet: asked how it is, it says how it was until then."""
    found = list(events)
    if not asked:
        return found
    answered = max((at for at, each in enumerate(found) if each.kind == "message.replied"), default=-1)
    return [each for at, each in enumerate(found) if at <= answered or each.kind != "message.accepted"]


def _of(crud: "SessionCrud", session: str) -> _Met:
    """What the messages say of it; nothing when they can't be read, for their page says what is damaged."""
    with contextlib.suppress(HeinzelError, OSError, ValidationError):
        store = message_store(crud)
        # The records of a month only grow; when none did, what was read stands.
        files = sorted(store.root.glob("messages-*/session.jsonl"))
        seen = tuple((each.parent.name, (now := each.stat()).st_size, now.st_mtime_ns) for each in files)
        kept = _met.get(str(store.root))
        if kept is None or kept[0] != seen:
            _met[str(store.root)] = kept = seen, _read(MessageJournal(crud).facts()) if seen else {}
        return kept[1].get(session, _Met())
    return _Met()


def _read(facts: MessageFacts) -> dict[str, _Met]:
    found = dict[str, _Met]()
    for each in facts.written.values():
        if each.kind != "message" or each.chain.step > STEPS:
            continue
        for reader in each.to:
            if reader.here and not each.is_by(reader.place):
                found.setdefault(reader.heinzel, _Met()).written_to = each.event.ts
        asked = facts.written.get(each.answers or "")
        if each.by is None or asked is None or asked.by is None or asked.by.place == each.by.place:
            continue
        for one, other in ((each.by, asked.by), (asked.by, each.by)):
            if one.here:
                found.setdefault(one.heinzel, _Met()).exchanges.append((other, each.event.ts))
    return found


def _name(crud: "SessionCrud", other: Address, *, hears_all: bool) -> str:
    """Its name then; none where the name came from a read and this one may not hear it (ADR 0193)."""
    return "" if other.here and not hears_all and ("", "name") in withheld(crud, other.heinzel) else other.name

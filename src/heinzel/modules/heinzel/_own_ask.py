"""What a Heinzel asks about its own schedule after it heard somebody else's words, and the press on it (ADR 0206).

It asks for a web page, too, whose address its person did not type (ADR 0258); then nothing says that it had read.

A new entry, other words and other times wait on a card then; a pause and taking one out do not, for they only make it
quieter. The entry stands in the question whole, so a yes keeps what the person read and nothing else. If the entry has
changed since, the card is another one, and a press on the old one does not count.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._change_models",
    "heinzel.modules.heinzel._job_journal",
    "heinzel.modules.heinzel._job_kept",
    "heinzel.modules.heinzel._job_model",
    "heinzel.modules.heinzel._job_models",
    "heinzel.modules.heinzel._job_records",
    "heinzel.modules.heinzel._own_ask_models",
    "heinzel.modules.heinzel._own_journal",
    "heinzel.modules.heinzel._own_records",
    "heinzel.modules.heinzel._own_runs_on",
    "heinzel.modules.heinzel._own_times",
    "heinzel.modules.heinzel._rule_models",
    "heinzel.modules.heinzel._session_bodies",
]

import secrets
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any, Final

from pydantic import ValidationError

from heinzel import HeinzelError, SessionEvent
from heinzel.modules.heinzel._change_models import Author
from heinzel.modules.heinzel._job_journal import digest_of
from heinzel.modules.heinzel._job_kept import by_then
from heinzel.modules.heinzel._job_model import in_words
from heinzel.modules.heinzel._job_models import HeinzelAsk
from heinzel.modules.heinzel._job_records import ANSWERED
from heinzel.modules.heinzel._own_ask_models import WakeAsk, WakeWords
from heinzel.modules.heinzel._own_journal import OwnJournal, as_kept, seen_whole
from heinzel.modules.heinzel._own_models import OwnEntry
from heinzel.modules.heinzel._own_records import OWN_DROPPED
from heinzel.modules.heinzel._own_runs_on import model_beside, with_its_model
from heinzel.modules.heinzel._own_times import Kept, line_of
from heinzel.modules.heinzel._rule_models import rule_in
from heinzel.modules.heinzel._session_bodies import immutable_body

if TYPE_CHECKING:
    from pydantic import JsonValue

    from heinzel.modules.heinzel._session_crud import SessionCrud

OWN_ASKED: Final = "own.asked"
"""The Heinzel asks for an entry; the newest question about one entry counts, by its key."""
MOST: Final = 5
"""How many of these questions wait at once."""
_WORDS: Final = ("what", "prompt", "when", "tell", "where", "with_sound", "skill", "runs_on")


@dataclass(frozen=True, slots=True)
class _Asked:
    """One question as it was stored."""

    event: SessionEvent
    entry: OwnEntry
    was: OwnEntry | None
    """The entry it was written over; None for a new one."""


def own_asked(events: Iterable[SessionEvent]) -> dict[str, SessionEvent]:
    """The questions that wait, by their id; one about the same entry takes the place of the last."""
    open_ = dict[str, SessionEvent]()
    for event in events:
        if event.kind == ANSWERED:
            open_.pop(event.key or "", None)
        elif event.kind in {OWN_ASKED, OWN_DROPPED}:
            gone = {str(each) for name in ("entry_id", "instead") if (each := event.data.get(name)) is not None}
            open_ = {key: each for key, each in open_.items() if each.data.get("entry_id") not in gone}
            if event.kind == OWN_ASKED and event.key:
                open_[event.key] = event
    return open_


def ask_for_wake(crud: "SessionCrud", session: str, entry: OwnEntry, was: OwnEntry | None) -> OwnEntry:
    """Store the question; the same one again changes nothing. What it asks for, as the card shows it.

    Raises:
        HeinzelError: If a yes could not keep it, or too many wait already.
    """
    journal, now = OwnJournal(crud), datetime.now(UTC)
    entry = seen_whole(entry.model_copy(update={"alone": False}))
    with crud.repository.control_writer(session) as writer:
        events = crud.repository.control_read(session).events
        journal.refuse(session, entry, events, now)
        waiting = [each for event in own_asked(events).values() if (each := _asked(crud, session, event)) is not None]
        like = next((each for each in waiting if _same(each, entry, was)), None)
        if (
            like is not None
            and _words(like.entry) == _words(entry)
            and (like.entry.after_reading or not entry.after_reading)
        ):
            return like.entry
        if like is None and len(waiting) >= MOST:
            msg = f"{MOST} cards about your schedule wait for your person already; they answer those first"
            raise HeinzelError(msg)
        said: dict[str, JsonValue] = {
            "entry": as_kept(entry),
            "was": as_kept(was) if was is not None else None,
            **model_beside(entry),
            **({"was_on": model_beside(was).get("runs_on")} if was is not None and was.runs_on is not None else {}),
        }
        data: dict[str, JsonValue] = {
            **immutable_body(writer, "own-ask", said, control=True).model_dump(mode="json"),
            "entry_id": entry.entry_id,
            "digest": digest_of(said),
            "owner": crud.repository.principal_id,
        }
        if like is not None:
            data["instead"] = like.entry.entry_id
        writer.append(OWN_ASKED, key=f"ask-{secrets.token_hex(16)}", data=data)
    return entry


def open_own_asks(crud: "SessionCrud", session: str) -> list[HeinzelAsk]:
    """The questions that wait, as their cards show them; one that can't be read any more is no question."""
    events = crud.repository.control_read(session).events
    waiting = [each for event in own_asked(events).values() if (each := _asked(crud, session, event)) is not None]
    return [_card(crud, session, each) for each in waiting] if waiting else []


def asked_entries(crud: "SessionCrud", session: str) -> dict[str, tuple[OwnEntry, str]]:
    """What the questions that wait would keep, by their id: the entry, and its line on the card."""
    events = crud.repository.control_read(session).events
    found = {key: _asked(crud, session, event) for key, event in own_asked(events).items()}
    return {
        key: (each.entry, _in_words(crud, session, each.entry, each.event.seq)["line"])
        for key, each in found.items()
        if each is not None
    }


def answer_own(crud: "SessionCrud", session: str, ask_id: str, digest: str, *, yes: bool) -> bool:
    """Keep the person's answer and do what it says; False when this is no question about its schedule.

    Raises:
        HeinzelError: If the question is not open any more, the person saw another text, or the entry fits no more.
    """
    with crud.repository.control_writer(session) as writer:
        events = crud.repository.control_read(session).events
        if not any((event.kind, event.key) == (OWN_ASKED, ask_id) for event in events):
            return False
        given: dict[str, JsonValue] = {"yes": yes, "digest": digest}
        if any((e.kind, e.key) == (ANSWERED, ask_id) and given.items() <= e.data.items() for e in events):
            return True  # the same press after a lost reply
        event = own_asked(events).get(ask_id)
        asked = _asked(crud, session, event) if event is not None else None
        if asked is None:
            msg = "This question is not open any more; look at the Heinzel again"
            raise HeinzelError(msg)
        if _card(crud, session, asked).digest != digest:
            msg = "This is not the text you saw; look at the question again before you answer"
            raise HeinzelError(msg)
        if yes:
            journal, author = OwnJournal(crud), Author("heinzel", asked=True, after_reading=asked.entry.after_reading)
            marks = journal.marks(writer, author)
            journal.write_entry(writer, session, _would(asked, _standing(crud, session, asked)), marks)
        who = {"owner": crud.repository.principal_id, "origin": crud.repository.authentication}
        writer.append(ANSWERED, key=ask_id, data={**given, **who})
    return True


# What is asked --------------------------------------------------------------------------------------------------------


def _asked(crud: "SessionCrud", session: str, event: SessionEvent) -> _Asked | None:
    """The question of a record; None when its text is damaged or is not what was asked."""
    try:
        body: Any = crud.read_body(session, event)
        if digest_of(body) != event.data.get("digest"):
            return None
        was = body["was"]
        return _Asked(
            event,
            with_its_model(body["entry"], body),
            with_its_model(was, {"runs_on": body.get("was_on")}) if was is not None else None,
        )
    except (HeinzelError, KeyError, OSError, TypeError, ValidationError):
        return None


def _words(entry: OwnEntry) -> dict[str, Any]:
    return entry.model_dump(include=set(_WORDS))


def _same(asked: _Asked, entry: OwnEntry, was: OwnEntry | None) -> bool:
    """Whether both are about one thing: the same entry, or a new one that does the same."""
    if was is not None or asked.was is not None:
        return asked.entry.entry_id == entry.entry_id
    return asked.entry.what.casefold() == entry.what.casefold()


def _standing(crud: "SessionCrud", session: str, asked: _Asked) -> OwnEntry | None:
    """The entry as it stands today; None for a new one.

    Raises:
        HeinzelError: If it is gone.
    """
    return OwnJournal(crud).one(session, asked.entry.entry_id).entry if asked.was is not None else None


def _would(asked: _Asked, today: OwnEntry | None) -> OwnEntry:
    """What a yes keeps: only what the question wanted different, on top of what stands today."""
    if today is None or asked.was is None:
        return asked.entry
    new, was = asked.entry, asked.was
    wanted = {name: getattr(new, name) for name in _WORDS if getattr(new, name) != getattr(was, name)}
    after = new.after_reading or today.after_reading
    return today.model_copy(update={**wanted, "after_reading": after, "alone": False})


def _in_words(crud: "SessionCrud", session: str, entry: OwnEntry, seq: int) -> dict[str, Any]:
    """What a card says of an entry; `seq`: the record of the question."""
    now = datetime.now(UTC)
    line = line_of(Kept.new(entry.model_copy(update={"pause": None}), now), now)
    on = in_words(by_then(crud, session, entry.as_job, seq)) if entry.runs_on is not None else ""
    why = entry.runs_on.why if entry.runs_on is not None else ""
    return {
        "line": f"{line[:1].upper()}{line[1:]}",
        "prompt": entry.prompt,
        "tell": entry.tell,
        "rule": rule_in(entry.when),
        "runs_on": on,
        "why_model": why,
    }


def _card(crud: "SessionCrud", session: str, asked: _Asked) -> HeinzelAsk:
    try:
        today = _standing(crud, session, asked)
    except HeinzelError:
        today = asked.was
    digest = str(asked.event.data.get("digest"))
    if today != asked.was:  # changed since: another card, so a press on the old one does not count
        digest = digest_of([digest, today.model_dump(mode="json") if today is not None else None])
    return HeinzelAsk(
        ask_id=asked.event.key or "",
        session_id=session,
        by="heinzel",
        wake=WakeAsk.model_validate(
            {
                **_in_words(crud, session, _would(asked, today), asked.event.seq),
                "entry_id": asked.entry.entry_id,
                "today": WakeWords.model_validate(_in_words(crud, session, today, asked.event.seq))
                if today is not None
                else None,
            }
        ),
        after_reading=asked.entry.after_reading,
        digest=digest,
        asked_at=asked.event.ts,
    )


__all__ = ["MOST", "OWN_ASKED", "answer_own", "ask_for_wake", "asked_entries", "open_own_asks", "own_asked"]

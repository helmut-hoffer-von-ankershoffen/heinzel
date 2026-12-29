"""What a Heinzel's journal says of its mood: the records in, how it is out, and what it said of it itself (ADR 0221).

The rules are in `_mood`. This reads the runs, the answers to its suggestions, the questions that are open and the
thank-yous. What was nobody's fault does not count: a run its person stopped, one that was skipped, a job that is gone.
Taking back a change does not count either: looking back must cost a person nothing (ADR 0198).

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._changes",
    "heinzel.modules.heinzel._data_journal",
    "heinzel.modules.heinzel._job_journal",
    "heinzel.modules.heinzel._job_records",
    "heinzel.modules.heinzel._job_times",
    "heinzel.modules.heinzel._mood_company",
    "heinzel.modules.heinzel._older_in_memory",
    "heinzel.modules.heinzel._senses",
    "heinzel.modules.heinzel._session_bodies",
    "heinzel.modules.heinzel._turn_activity",
    "heinzel.modules.heinzel._turn_stop",
    "heinzel.modules.heinzel._two_places",
]

import json
from collections.abc import Iterable, Sequence
from datetime import datetime
from functools import partial
from typing import TYPE_CHECKING, Any, Final, cast

from pydantic import ValidationError

from heinzel import HeinzelError, SessionEvent
from heinzel.modules.heinzel._changes import Changes
from heinzel.modules.heinzel._data_journal import turns_that_heard_a_stranger, turns_that_read
from heinzel.modules.heinzel._job_journal import JobJournal
from heinzel.modules.heinzel._job_records import ANSWERED, ENDED, QUESTIONS, STARTED, facts_of, outcome_of
from heinzel.modules.heinzel._job_times import next_time
from heinzel.modules.heinzel._mood import TOO_LATE, WAITS_LONG, Happened, HeinzelMood, Kind, Said, in_words, mood_of
from heinzel.modules.heinzel._mood_company import BY_HZ, quiet_since, with_its_person, with_others
from heinzel.modules.heinzel._older_in_memory import jobs_of
from heinzel.modules.heinzel._senses import around
from heinzel.modules.heinzel._session_bodies import immutable_body
from heinzel.modules.heinzel._turn_activity import interactive_turn_id
from heinzel.modules.heinzel._turn_stop import STOP, stop_wanted
from heinzel.modules.heinzel._two_places import theirs

if TYPE_CHECKING:
    from heinzel.modules.heinzel._session_crud import SessionCrud

SAID: Final = "mood.said"
"""What the Heinzel said of its mood: the step in the record, its words in a body beside it."""
THANKED: Final = "mood.thanked"
"""The person said thank you, once for each turn."""
_PUBLISHED: Final = "draft.published"
_WHY: Final = 240
MOOD: Final = "How you are: "
"""How the line about its mood begins."""
_HELP: Final = "And ask them plainly, as a question, for the one thing that would help."
_NEXT: Final = "Asked how you are, say plainly what went wrong and what you try next, or what you need for it."

_IDEA: Final = (
    "What you were until this message is over now. Asked how you are, say it lightly and with that reason. If their "
    "message leaves room for it, you may offer one idea of what you could do for them, in one sentence."
)


def happened_in(events: Iterable[SessionEvent], now: datetime) -> list[Happened]:
    """What counts for the mood, from the records alone."""
    found = list(events)
    return [*_runs(found, now), *_answers(found), *_waiting(found, now), *_others(found)]


def _runs(events: list[SessionEvent], now: datetime) -> Iterable[Happened]:
    ended = {event.key: event for event in events if event.kind == ENDED}
    stops = [event for event in events if event.kind == STOP]
    here = facts_of(events).jobs
    for started in (event for event in events if event.kind == STARTED and event.key):
        end, data = ended.get(started.key), cast("dict[str, Any]", started.data)
        outcome, job = outcome_of(started, end, now), str(data["job_id"])
        if outcome not in {"done", "failed"} or (outcome == "failed" and job not in here):
            continue
        if outcome == "failed" and stop_wanted(stops, interactive_turn_id(started.key or "")):
            continue
        at = end.ts if end is not None else datetime.fromisoformat(data["until"])
        kind: Kind = "partly" if end is not None and end.data.get("partly") is True else cast("Kind", outcome)
        yield Happened(kind, at, job, str(data["title"]))
        meant = data.get("meant_for")
        if (
            kind != "failed"
            and meant
            and datetime.fromisoformat(data["started_at"]) - datetime.fromisoformat(meant) > TOO_LATE
        ):
            yield Happened("late", at, job, str(data["title"]))


def _answers(events: list[SessionEvent]) -> Iterable[Happened]:
    """What became of its suggestions; a question the person wrote, for example on its page, is none."""
    its = {event.key for event in events if event.kind in QUESTIONS and event.data.get("by") == "heinzel"}
    return (
        Happened("taken" if event.data.get("yes") is True else "turned-down", event.ts)
        for event in events
        if event.kind == ANSWERED and event.key in its and not {"birth", "withdrawn"} & event.data.keys()
    )


def _waiting(events: list[SessionEvent], now: datetime) -> Iterable[Happened]:
    for ask in facts_of(events).open.values():
        if ask.data.get("by") == "heinzel" and now - ask.ts > WAITS_LONG:
            yield Happened("waits", ask.ts + WAITS_LONG)


def _others(events: list[SessionEvent]) -> Iterable[Happened]:
    kinds: dict[str, Kind] = {_PUBLISHED: "taken", THANKED: "thanked"}
    return (Happened(kinds[event.kind], event.ts) for event in events if event.kind in kinds)


def _spoke(events: Iterable[SessionEvent]) -> datetime | None:
    """When its person last wrote in its chat."""
    said = (e.ts for e in events if e.kind == "message.accepted" and e.key and not e.key.startswith(BY_HZ))
    return max(said, default=None)


def said_last(crud: "SessionCrud", session: str, events: Iterable[SessionEvent]) -> Said | None:
    """What the Heinzel said of its mood last."""
    event = next((each for each in reversed(list(events)) if each.kind == SAID), None)
    if event is None:
        return None
    words = cast("dict[str, Any]", crud.read_body(session, event))
    return Said(event.ts, int(cast("int", event.data.get("step", 0))), str(words["words"]), str(words["why"]))


def mood_in(  # noqa: PLR0913 - whose mood, when, and who asks
    crud: "SessionCrud",
    session: str,
    now: datetime | None = None,
    *,
    hears_all: bool = True,
    events: list[SessionEvent] | None = None,
    asked: bool = False,
    talking: bool = False,
) -> HeinzelMood:
    """How this Heinzel is; calm when its records can't be read, for its page says what is damaged.

    `hears_all`: also the titles of jobs that may repeat private data (ADR 0193). `events`: its journal, if it was read
    already. `asked`: somebody talks with it right now, so it is awake, and it says how it was until then. `talking`:
    this talk counts already.
    """
    now = (now or crud.clock()).astimezone()
    before = asked and not talking
    return _moods_in(crud, session, now, (before,), hears_all=hears_all, events=events, asked=asked)[0]


def _moods_in(  # noqa: PLR0913 - as above
    crud: "SessionCrud",
    session: str,
    now: datetime,
    before: Sequence[bool],
    *,
    hears_all: bool,
    events: list[SessionEvent] | None = None,
    asked: bool,
) -> list[HeinzelMood]:
    """How it is, once for each of `before`: whether the message it answers does not count yet."""
    try:
        found = events if events is not None else crud.repository.control_read(session).events
        happened, said = happened_in(found, now), said_last(crud, session, found)
        if not hears_all:
            gone = {thing[1] for thing, what in Changes(crud, session).written_after_a_read(found) if what == "title"}
            happened = [Happened(h.kind, h.at, h.job, "" if h.job in gone else h.title) for h in happened]
        happened += with_others(crud, session, now, hears_all=hears_all)
        here = around(crud)
        work_out = partial(mood_of, now=now, said=said, around=here, may_sleep=not asked, spoke=_spoke(found))
        moods = list[HeinzelMood]()
        for each in before:
            all_of_it = [*happened, *with_its_person(found, now, asked=each)]
            mood = work_out(all_of_it, quiet_since=quiet_since(crud, session, found, asked=each))
            if mood.mood == "asleep":  # only then is it worth reading its jobs
                jobs = jobs_of(JobJournal(crud), session, found)
                due = [at for job in jobs if not job.paused and (at := next_time(job.job.when, now)) is not None]
                mood = work_out(all_of_it, due=min(due, default=None))
            moods.append(mood)
    except (HeinzelError, OSError, ValidationError, KeyError, TypeError, ValueError):
        return [HeinzelMood(mood="calm", by_facts="calm") for _ in before]
    return moods


def _now_and_until(crud: "SessionCrud", session: str, now: datetime) -> tuple[HeinzelMood, HeinzelMood | None]:
    """How it is now, exactly as the list and `heinzel_read` say it, and how it was until this message.

    None when that was the same mood: a screen shows one face, so no answer names another one beside it.
    """
    is_now, until = _moods_in(crud, session, now, (False, True), hears_all=False, asked=True)
    return is_now, until if until.mood != is_now.mood else None


def mood_told(crud: "SessionCrud", session: str, now: datetime | None = None) -> str:
    """What it hears of its mood with the last message: few words, and none that may repeat private data."""
    now = theirs(now or crud.clock())
    return _told(crud, session, *_now_and_until(crud, session, now), now)


def _told(crud: "SessionCrud", session: str, mood: HeinzelMood, until: HeinzelMood | None, now: datetime) -> str:
    """This `mood`, and the one `until` this message, in the words of `mood_told`."""
    told = {"you_are": in_words(mood, now)}
    if until is not None:
        told["until_this_message"] = in_words(until, now)
    if mood.said:
        told["you_said_of_it"] = mood.said
    low = mood.by_facts in {"down", "needs-help"}
    if low and (why := _why_it_failed(crud, session)):
        told["what_went_wrong"] = why
    more = f" {_NEXT}" if low else f" {_IDEA}" if until is not None and until.mood == "bored" else ""
    return MOOD + json.dumps(told, ensure_ascii=False) + more + (f" {_HELP}" if mood.by_facts == "needs-help" else "")


def mood_changed(crud: "SessionCrud", session: str, before: Sequence[str]) -> str | None:
    """The line about its mood when it says something else than the newest one `before`; None when nothing is new.

    One that is calm because nothing has happened hears nothing at all: that is how each begins. Nor does one that is
    happy only because of this talk and was calm until then: it knows that by its rules, and each new chat would pay
    for a line.
    """
    now = theirs(crud.clock())
    mood, until = _now_and_until(crud, session, now)
    told = _told(crud, session, mood, until, now)
    if before:
        return told if told != before[-1] else None
    talked = mood.mood == "happy" and all(
        each.kind == "talked" and each.at.astimezone(now.tzinfo).date() == now.date() for each in mood.facts
    )
    known = until is None or until.mood == "calm"
    return None if ((talked and known) or (mood.mood == "calm" and not mood.facts)) and not mood.said else told


def mood_words(crud: "SessionCrud", session: str) -> str:
    """How another Heinzel is, for whoever asks: the mood, what led there, and what it says of it itself."""
    now = theirs(crud.clock())
    mood = mood_in(crud, session, now, hears_all=False, asked=True, talking=True)
    return in_words(mood, now) + (f". It says: “{mood.said}”" if mood.said else "")


def _why_it_failed(crud: "SessionCrud", session: str) -> str:
    """Why the newest failed run failed, in hz's words; nothing when they may repeat what the run has read."""
    try:
        events = crud.repository.control_read(session).events
        failed = [e for e in events if e.kind == ENDED and e.data.get("outcome") == "failed" and e.key]
        if not failed:
            return ""
        run = failed[-1].key or ""
        if interactive_turn_id(run) in turns_that_heard_a_stranger(events) | turns_that_read(events):
            return ""
        return JobJournal(crud).run(session, run).reason[:_WHY]
    except (HeinzelError, OSError, ValidationError):
        return ""


def keep_said(crud: "SessionCrud", session: str, turn: str | None, said: Said) -> None:
    """Write down what the Heinzel says of its mood."""
    with crud.repository.control_writer(session) as writer:
        body = immutable_body(writer, "mood", {"words": said.words, "why": said.why}, control=True)
        writer.append(SAID, turn=turn, data={**body.model_dump(mode="json"), "step": said.step})


def keep_thanks(crud: "SessionCrud", session: str, turn: str) -> None:
    """Write down that its person said thank you in this turn, once."""
    with crud.repository.control_writer(session) as writer:
        events = crud.repository.control_read(session).events
        if not any(event.kind == THANKED and event.turn == turn for event in events):
            writer.append(THANKED, key=f"thanked-{turn}", turn=turn)

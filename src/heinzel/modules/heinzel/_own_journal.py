"""Keeps a Heinzel's own schedule in its control journal, and says which of its runs may begin (ADR 0206).

Every change is made to what stands under the lock, never to what somebody read before: a pause the person pressed in
between stays. Who may write is decided before: the Heinzel through its one tool, the person through the app and the
terminal. What the person paused, only they start again, and it can't be dropped to come back as another one either.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._job_model",
    "heinzel.modules.heinzel._job_records",
    "heinzel.modules.heinzel._own_page_models",
    "heinzel.modules.heinzel._own_pages",
    "heinzel.modules.heinzel._own_times",
    "heinzel.modules.heinzel._rule_models",
    "heinzel.modules.heinzel._session_bodies",
    "heinzel.modules.heinzel._session_crud",
    "heinzel.modules.heinzel._turn_activity",
]

from collections.abc import Callable
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any, Final, override

from pydantic import ValidationError

from heinzel import HeinzelError, SessionEvent
from heinzel.modules.heinzel._change_models import THE_PERSON, Author
from heinzel.modules.heinzel._job_journal import JobJournal
from heinzel.modules.heinzel._job_model import as_chosen
from heinzel.modules.heinzel._job_models import HeinzelJob, JobRun
from heinzel.modules.heinzel._job_records import ENDED, STARTED
from heinzel.modules.heinzel._own_models import A_DAY, ALONE_A_DAY, MAX_OWN, TURNS_A_DAY, OwnEntry
from heinzel.modules.heinzel._own_page_models import page_of, watches
from heinzel.modules.heinzel._own_pages import refuse_more_pages
from heinzel.modules.heinzel._own_records import KEPT_FOR_NEWS, OWN_DROPPED, OWN_SAVED, OwnFacts, own_facts
from heinzel.modules.heinzel._own_times import Due, Kept, due, kept, wakes_a_day
from heinzel.modules.heinzel._rule_models import rule_in
from heinzel.modules.heinzel._session_bodies import immutable_body
from heinzel.modules.heinzel._session_crud import is_retired
from heinzel.modules.heinzel._turn_activity import interactive_turn_id
from heinzel.spec._unseen import without_unseen

if TYPE_CHECKING:
    from collections.abc import Mapping
    from datetime import timedelta

    from pydantic import JsonValue

    from heinzel import SessionWriter

_CHANGES: Final = frozenset({OWN_SAVED, OWN_DROPPED})
NO_ENTRY: Final = "There is no such entry in its own schedule"
THEIRS: Final = "Your person paused this, so it rests until they start it again inside you, under Customize, or ask you"


class OwnJournal(JobJournal):
    """Reads and writes the entries of one owner's Heinzels; as a job's journal, it keeps their runs."""

    # What stands ------------------------------------------------------------------------------------------------------

    def facts(self, session: str) -> OwnFacts:
        """What the records say now."""
        return own_facts(self.crud.repository.control_read(session).events)

    def read(self, session: str, event: SessionEvent | None) -> OwnEntry | None:
        """The entry a record holds; None when its text is damaged, for one entry must not stop the others."""
        try:
            return with_its_model(self.crud.read_body(session, event), event.data) if event is not None else None
        except (HeinzelError, OSError, ValidationError):
            return None

    def kept(self, session: str, facts: OwnFacts | None = None) -> list[Kept]:
        """The entries that can be read, the oldest first; those that are over, too."""
        now, facts = datetime.now(UTC), facts or self.facts(session)
        found = ((self.read(session, each.saved), each) for each in facts.entries.values())
        return [kept(entry, standing, now) for entry, standing in found if entry is not None]

    def one(self, session: str, entry_id: str, facts: OwnFacts | None = None) -> Kept:
        """One entry.

        Raises:
            HeinzelError: If there is none.
        """
        found = next((each for each in self.kept(session, facts) if each.entry.entry_id == entry_id), None)
        if found is None:
            raise HeinzelError(NO_ENTRY)
        return found

    # Changes ----------------------------------------------------------------------------------------------------------

    def save_entry(self, session: str, entry: OwnEntry, author: Author = THE_PERSON) -> OwnEntry:
        """Keep a new or a changed entry as it is given; it counts at once. This is the person's hand.

        Raises:
            HeinzelError: If the Heinzel is retired, there are too many, or they would wake it too often.
        """
        with self.crud.repository.control_writer(session) as writer:
            return self.write_entry(writer, session, entry, self.marks(writer, author), author.turn)

    def change_entry(
        self, session: str, entry_id: str, change: Callable[[OwnEntry], OwnEntry], author: Author, *, watched: bool
    ) -> OwnEntry:
        """Let the Heinzel change an entry as it stands under the lock; `watched`: its person asks for it in this turn.

        Then it may start again what they paused, but never put another pause in the place of theirs.

        Raises:
            HeinzelError: If there is none, it would change a pause that is not its own, or it does not fit.
        """
        with self.crud.repository.control_writer(session) as writer:
            standing = self.one(session, entry_id).entry
            entry = change(standing)
            held = standing.held_by_its_person(datetime.now(UTC), watched=watched) and entry.pause != standing.pause
            if held and not (watched and entry.pause is None):
                raise HeinzelError(THEIRS)
            return self.write_entry(writer, session, entry, self.marks(writer, author), author.turn)

    def write_entry(
        self,
        writer: "SessionWriter",
        session: str,
        entry: OwnEntry,
        marks: "dict[str, JsonValue]",
        turn: str | None = None,
    ) -> OwnEntry:
        """The same into a journal that is open already.

        Raises:
            HeinzelError: As `save_entry`.
        """
        entry, events, now = seen_whole(entry), self.crud.repository.control_read(session).events, datetime.now(UTC)
        before = self.refuse(session, entry, events, now)
        if before == entry:
            return entry
        new_times = before is None or before.when != entry.when
        body = immutable_body(writer, "own-entry", as_kept(entry), control=True)
        data: dict[str, JsonValue] = {
            **body.model_dump(mode="json"),
            "entry_id": entry.entry_id,
            "new_times": new_times,
            "goes_on": before is not None and before.rests(now) and not entry.rests(now),
            "alone": entry.alone,
            **({KEPT_FOR_NEWS: True} if page_of(entry.when) is not None else {}),
            **model_beside(entry),
        }
        writer.append(OWN_SAVED, turn=turn, data={**data, **marks})
        return entry

    def refuse(self, session: str, entry: OwnEntry, events: list[SessionEvent], now: datetime) -> OwnEntry | None:
        """Refuse what can't be kept now; the entry as it stands, or None for a new one.

        Raises:
            HeinzelError: As `save_entry`.
        """
        if is_retired(events):
            msg = "This Heinzel is retired; restore it first"
            raise HeinzelError(msg)
        facts = own_facts(events)
        there = self.kept(session, facts)
        before = next((each.entry for each in there if each.entry.entry_id == entry.entry_id), None)
        if before == entry:
            return before
        others = [each for each in there if each.entry.entry_id != entry.entry_id and not each.over(now)]
        if before is None and len(others) >= MAX_OWN:
            msg = f"There are {MAX_OWN} entries already; drop one first"
            raise HeinzelError(msg)
        refuse_more_pages(entry, others)
        refuse_too_often(entry, others, facts, now)
        return before

    def drop_entry(self, session: str, entry_id: str, author: Author = THE_PERSON, *, watched: bool = True) -> bool:
        """Take an entry out; one that is gone already changes nothing. Whether it was there.

        Raises:
            HeinzelError: If its person paused it and the Heinzel wants to drop it: it could write it anew.
        """
        with self.crud.repository.control_writer(session) as writer:
            facts = self.facts(session)
            if entry_id not in facts.entries:
                return False
            entry = self.read(session, facts.entries[entry_id].saved)
            held = entry is not None and entry.held_by_its_person(datetime.now(UTC), watched=watched)
            if author.by == "heinzel" and held:
                msg = "Your person paused this, so it stays as it is; only they take it out or start it again"
                raise HeinzelError(msg)
            writer.append(OWN_DROPPED, turn=author.turn, data={"entry_id": entry_id, **self.marks(writer, author)})
            return True

    # Runs -------------------------------------------------------------------------------------------------------------

    def begin(self, session: str, run: JobRun, longest: "timedelta") -> HeinzelJob | None:
        """Record that the run of an entry begins; None when it began before or its time is not due any more.

        Raises:
            HeinzelError: If it may not begin now: it is paused or gone, or woke as often today as it may.
        """

        def still(events: list[SessionEvent]) -> None:
            facts, now = own_facts(events), datetime.now(UTC)
            each = self.one(session, run.job_id, facts)
            if rule_in(each.entry.when) is None and due(each, now) is None:
                msg = "Nothing of it is due any more"
                raise HeinzelError(msg)
            if why := used_up(each, facts, now):
                raise HeinzelError(why)

        return self.start_run(session, run, longest, still)

    @override
    def may_run(self, session: str, job_id: str) -> HeinzelJob:
        """A job, or an entry in the words of one, if it may run now, read afresh.

        Raises:
            HeinzelError: If the Heinzel is retired, or the entry is paused or gone.
        """
        if not job_id.startswith("own-"):
            return super().may_run(session, job_id)
        events = self.crud.repository.control_read(session).events
        if is_retired(events):
            msg = "This Heinzel is retired; restore it, then start its schedule again"
            raise HeinzelError(msg)
        if self._did_it_itself(events, job_id):
            return self._as_it_was(session, events, job_id)
        entry = self.one(session, job_id, own_facts(events)).entry
        if entry.rests(datetime.now(UTC)):
            msg = "This was paused in its own schedule"
            raise HeinzelError(msg)
        return entry.as_job

    @override
    def _saved_job(self, session: str, events: list[SessionEvent], job_id: str) -> HeinzelJob | None:
        if not job_id.startswith("own-"):
            return super()._saved_job(session, events, job_id)
        there = own_facts(events).entries.get(job_id)
        entry = self.read(session, there.saved) if there is not None else None
        return entry.as_job if entry is not None else None

    @staticmethod
    def _did_it_itself(events: list[SessionEvent], entry_id: str) -> bool:
        """Whether the run that goes on has dropped or paused its own entry: then it still comes to its end."""
        last = next((e for e in reversed(events) if e.kind in _CHANGES and e.data.get("entry_id") == entry_id), None)
        ended = {event.key for event in events if event.kind == ENDED}
        going = [e.key for e in events if e.kind == STARTED and e.data.get("job_id") == entry_id and e.key not in ended]
        return last is not None and last.turn in {interactive_turn_id(key) for key in going if key is not None}

    def _as_it_was(self, session: str, events: list[SessionEvent], entry_id: str) -> HeinzelJob:
        """An entry that is gone by now, by the last record of it.

        Raises:
            HeinzelError: If it can't be read.
        """
        saved = [event for event in events if event.kind == OWN_SAVED and event.data.get("entry_id") == entry_id]
        if (entry := self.read(session, saved[-1] if saved else None)) is None:
            raise HeinzelError(NO_ENTRY)
        return entry.as_job


def dues(entries: list[Kept], now: datetime) -> list[Due]:
    """What is due now, the one that waits longest first."""
    return sorted((its for each in entries if (its := due(each, now)) is not None), key=lambda its: its.meant_for)


def used_up(each: Kept, facts: OwnFacts, now: datetime) -> str:
    """Why this entry can't wake it any more today; empty when it can."""
    if facts.woke_on(now) >= A_DAY:
        return f"Its own schedule woke it {A_DAY} times today, as often as it may; the rest waits until tomorrow"
    if watches(each.entry.when) and facts.woke_on(now, of=each.entry.entry_id) >= TURNS_A_DAY:
        return f"This woke it {TURNS_A_DAY} times today, as often as it may; the rest waits until tomorrow"
    if each.entry.alone and facts.woke_on(now, alone=True) >= ALONE_A_DAY:
        return f"What it set while nobody watched woke it {ALONE_A_DAY} times today; the rest waits until tomorrow"
    return ""


def refuse_too_often(entry: OwnEntry, others: list[Kept], facts: OwnFacts, now: datetime) -> None:
    """Hold all entries together to what a day allows.

    Raises:
        HeinzelError: If it would be woken more often; the text is for the Heinzel and for its person.
    """
    if entry.rests(now):
        return
    together = [*others, Kept.new(entry, now)]
    often = wakes_a_day(together, facts.woke_on(now), now)
    if often > A_DAY:
        beside = ", together with what stands there already" if others else ""
        msg = (
            f"Not kept: that would be {often} times in one day{beside}, and {A_DAY} is the most. Come less often, only "
            "between two times of the day, or only so many times"
        )
        raise HeinzelError(msg)
    alone = [each for each in together if each.entry.alone]
    if entry.alone and (often := wakes_a_day(alone, facts.woke_on(now, alone=True), now)) > ALONE_A_DAY:
        msg = (
            f"Not kept: what you set while your person does not watch, or after reading words from outside, may wake "
            f"you {ALONE_A_DAY} times in one day, and with this it would be {often}. Come less often, or ask your "
            "person in the chat"
        )
        raise HeinzelError(msg)


def as_kept(entry: OwnEntry) -> "JsonValue":
    """The entry for the journal; of a skill or a named end that it has not there is no word, for an older hz.

    Its model stands beside it (`model_beside`): an older hz refuses an entry with a word it doesn't know.
    """
    without = {name for name in ("skill", "ends_when") if not getattr(entry, name)}
    return entry.model_dump(mode="json", exclude=without | {"runs_on"})


def model_beside(entry: OwnEntry) -> "dict[str, JsonValue]":
    """What the entry wakes on, for the record that holds its text."""
    return {"runs_on": entry.runs_on.model_dump(mode="json")} if entry.runs_on is not None else {}


def with_its_model(body: object, beside: "Mapping[str, Any]") -> OwnEntry:
    """An entry as its record holds it, with the model that stands beside it."""
    entry = OwnEntry.model_validate(body)
    return entry.model_copy(update={"runs_on": as_chosen(beside.get("runs_on"))})


def seen_whole(entry: OwnEntry) -> OwnEntry:
    """The entry as the person can see all of it, without characters nobody sees.

    Raises:
        HeinzelError: If a text holds nothing else.
    """
    try:
        return OwnEntry.model_validate(without_unseen(entry.model_dump(mode="json")))
    except ValidationError:
        msg = "A text holds only characters nobody sees; write it again"
        raise HeinzelError(msg) from None

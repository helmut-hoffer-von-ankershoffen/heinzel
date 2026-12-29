"""What the journal says about a Heinzel's own schedule, without opening a body: events in, facts out (ADR 0206).

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._job_records",
    "heinzel.modules.heinzel._move_marks",
]

from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime
from typing import Final

from heinzel import SessionEvent
from heinzel.modules.heinzel._job_records import ENDED, RETIRED, STARTED
from heinzel.modules.heinzel._move_marks import by_a_move

OWN_SAVED: Final = "own.saved"
"""An entry, new or changed, with its pause; the newest one of its id counts."""
OWN_DROPPED: Final = "own.dropped"
OWN_SWITCHED: Final = "own.switched"
"""What hz itself set for every Heinzel was paused, or goes on, for this one."""
KEPT_FOR_NEWS: Final = "kept_for_news"
"""In the record of an entry that waits for a page: a run that failed told nothing, so it is none of its times."""
OWN_BEGAN: Final = "own.began"
"""What hz itself set began; its key is the entry and its moment, so one moment begins once, also after a crash."""


@dataclass(slots=True)
class Standing:
    """What the records say about one entry."""

    saved: SessionEvent | None
    """The record that holds its words; None for one that is only being weighed."""
    since: datetime
    """Since when its times count: they were set, or its pause ended by a word."""
    used: int = 0
    """How many of its times have come since they were set."""
    last: datetime | None = None
    """When its latest run began."""
    stopped: bool = False
    """The Heinzel was retired since: after a restore its person starts it again."""
    by_card: bool = False
    """Its person said yes on a card to the times as they stand, so hz has said nothing yet of how a page is."""
    before: datetime | None = None
    """`last` before the latest run, for one that then did not take place."""


@dataclass(slots=True)
class OwnFacts:
    """The entries of a Heinzel, and how often they woke it."""

    entries: dict[str, Standing] = field(default_factory=dict[str, Standing])
    """By entry id, the oldest first."""
    began: dict[str, tuple[datetime, str, bool]] = field(default_factory=dict[str, tuple[datetime, str, bool]])
    """By run: when, which entry, and whether that one was set while nobody watched; also of entries that are gone."""
    tried: dict[str, int] = field(default_factory=dict[str, int])
    """By entry, how many runs were written down, also those that then did not take place."""
    switched: dict[str, SessionEvent] = field(default_factory=dict[str, SessionEvent])
    """By what hz itself set: the last word about its pause."""
    stood: dict[str, datetime] = field(default_factory=dict[str, datetime])
    """By what hz itself set: when it last began."""
    born: datetime | None = None

    def woke_on(self, now: datetime, *, alone: bool = False, of: str = "") -> int:
        """How many times its own schedule woke it on the day of `now`.

        `alone`: only what it set while alone; `of`: only this entry.
        """
        today = now.astimezone().date()
        return sum(
            at.astimezone().date() == today and (is_alone or not alone) and of in {"", entry}
            for at, entry, is_alone in self.began.values()
        )


def own_facts(events: Iterable[SessionEvent]) -> OwnFacts:
    """Go through the records once; the newest word counts."""
    facts = OwnFacts()
    for event in events:
        facts.born = facts.born or event.ts
        _apply(facts, event)
    return facts


def _apply(facts: OwnFacts, event: SessionEvent) -> None:
    entry = event.data.get("entry_id")
    if event.kind == RETIRED:
        if not by_a_move(event):
            for each in facts.entries.values():
                each.stopped = True
    elif event.kind == STARTED:
        _began(facts, event)
    elif event.kind == ENDED and event.key in facts.began and event.data.get("outcome") == "skipped":
        _, of, _ = facts.began.pop(event.key)
        if (standing := facts.entries.get(of)) is not None:  # it did not take place, so its time is still to come
            standing.used, standing.last = max(0, standing.used - 1), standing.before
    elif event.kind == ENDED and event.key in facts.began and event.data.get("outcome") == "failed":
        standing = facts.entries.get(facts.began[event.key][1])
        if standing is not None and standing.saved is not None and standing.saved.data.get(KEPT_FOR_NEWS) is True:
            standing.used = max(0, standing.used - 1)  # it still counts for what a day allows
    elif isinstance(entry, str):
        _changed(facts, entry, event)


def _changed(facts: OwnFacts, entry: str, event: SessionEvent) -> None:
    if event.kind == OWN_SAVED:
        _saved(facts, entry, event)
    elif event.kind == OWN_DROPPED:
        facts.entries.pop(entry, None)
    elif event.kind == OWN_SWITCHED:
        facts.switched[entry] = event
    elif event.kind == OWN_BEGAN:
        facts.stood[entry] = event.ts


def _saved(facts: OwnFacts, entry: str, event: SessionEvent) -> None:
    standing = facts.entries.get(entry)
    if standing is None or event.data.get("new_times") is True:
        facts.entries[entry] = Standing(event, event.ts, by_card=event.data.get("asked") is True)
        return
    standing.saved, standing.stopped = event, standing.stopped and event.data.get("goes_on") is not True
    if event.data.get("goes_on") is True:
        standing.since, standing.by_card = event.ts, False


def _began(facts: OwnFacts, event: SessionEvent) -> None:
    of = event.data.get("job_id")
    standing = facts.entries.get(of) if isinstance(of, str) else None
    if standing is None or not isinstance(of, str) or event.key is None or standing.saved is None:
        return
    facts.began[event.key] = event.ts, of, standing.saved.data.get("alone") is True
    facts.tried[of] = facts.tried.get(of, 0) + 1
    standing.before, standing.last = standing.last, event.ts
    standing.used += 1

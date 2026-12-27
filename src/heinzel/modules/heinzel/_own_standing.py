"""What hz itself sets in the own schedule of every Heinzel, such as dreaming once a night (ADR 0206).

Whoever builds such a thing registers it once, with a name for the person, its times for one Heinzel and what is done
then. It stands among the entries of the Heinzel, on its page and in its own answer about its schedule. The person, or
the Heinzel in a chat with them, pauses it and lets it go on; nobody removes it, and what the person paused stays so.

The rest is this schedule's: one moment begins once, also after a crash; a moment that was missed comes late, but only
as long as it says; it waits while another run of the same Heinzel goes on. It counts in none of the numbers a day has
for what a Heinzel set itself, so it takes care of its own cost and looks at the limit of the day (`_job_limit`).

    register_standing_entry(StandingEntry(key="dream", what="thinks back on its day", when=..., run=...))

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._own_journal",
    "heinzel.modules.heinzel._own_records",
    "heinzel.modules.heinzel._own_times",
]

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Final

from pydantic import JsonValue, ValidationError

from heinzel import HeinzelError, Kernel
from heinzel.modules.heinzel._change_models import Author
from heinzel.modules.heinzel._own_journal import THEIRS, OwnJournal
from heinzel.modules.heinzel._own_models import OwnEntry, OwnPause, OwnWhen
from heinzel.modules.heinzel._own_records import OWN_BEGAN, OWN_SWITCHED, OwnFacts, Standing
from heinzel.modules.heinzel._own_times import Due, Kept, due, kept

if TYPE_CHECKING:
    from heinzel.modules.heinzel._session_crud import SessionCrud
    from heinzel.modules.heinzel._user_chat import UserChatService

PREFIX: Final = "own-hz-"


@dataclass(frozen=True, slots=True)
class StandingWake:
    """One time of such an entry, for whoever carries it out."""

    kernel: Kernel
    crud: "SessionCrud"
    chat: "UserChatService"
    session: str
    """The Heinzel."""
    meant_for: datetime
    now: datetime


@dataclass(frozen=True, slots=True)
class StandingEntry:
    """Something every Heinzel does at times that hz sets."""

    key: str
    """Short and for good, like `dream`; its entry is `own-hz-dream`."""
    what: str
    """What it does, for the person, before the times: “thinks back on its day”."""
    when: "Callable[[SessionCrud, str], OwnWhen | None]"
    """Its times for this Heinzel, the same at every call of a day; None: this one never does it."""
    run: Callable[[StandingWake], JsonValue]
    """Do it, in the background service's child, and answer with a few words for its log. What it raises is logged."""
    late: timedelta = timedelta(hours=6)
    """How long after a missed moment it still comes; after that it waits for the next one."""
    waits: "Callable[[SessionCrud, str, datetime], bool]" = lambda _crud, _session, _now: False
    """Whether this is a bad moment to begin: it is then asked again each minute, for as long as `late` says."""

    @property
    def entry_id(self) -> str:
        """Its id among the entries."""
        return f"{PREFIX}{self.key}"


_REGISTERED: Final[dict[str, StandingEntry]] = {}


def register_standing_entry(entry: StandingEntry) -> None:
    """Let every Heinzel do this at its times; the same key again takes the place of the one before."""
    _REGISTERED[entry.entry_id] = entry


def standing_entry(entry_id: str) -> StandingEntry | None:
    """The one with this id."""
    return _REGISTERED.get(entry_id)


def standing_kept(crud: "SessionCrud", session: str, facts: OwnFacts, now: datetime) -> list[Kept]:
    """Those of one Heinzel, each like an entry of its own; one whose times can't be told is left out."""
    found = list[Kept]()
    for each in _REGISTERED.values():
        try:
            when = each.when(crud, session)
        except (HeinzelError, OSError, ValidationError):
            continue
        if when is None:
            continue
        entry = OwnEntry(entry_id=each.entry_id, what=each.what, prompt=each.what, when=when, tell="never")
        since, switched = now - each.late, facts.switched.get(each.entry_id)
        since = max(since, facts.born) if facts.born is not None else since
        if switched is not None:
            pause = switched.data.get("pause")
            entry = entry.model_copy(update={"pause": OwnPause.model_validate(pause) if pause else None})
            since = max(since, switched.ts)
        found.append(kept(entry, Standing(None, since, last=facts.stood.get(each.entry_id)), now))
    return found


def switch_standing(  # noqa: PLR0913 - which one, of whom, and who does it
    journal: OwnJournal, session: str, entry_id: str, pause: OwnPause | None, author: Author, *, watched: bool = True
) -> None:
    """Pause one of them for this Heinzel, or let it go on.

    Raises:
        HeinzelError: If there is none, or a Heinzel would end the pause of its person.
    """
    with journal.crud.repository.control_writer(session) as writer:
        now = datetime.now(UTC)
        each = next(
            (
                e
                for e in standing_kept(journal.crud, session, journal.facts(session), now)
                if e.entry.entry_id == entry_id
            ),
            None,
        )
        if each is None:
            msg = "There is no such entry in its own schedule"
            raise HeinzelError(msg)
        held = author.by == "heinzel" and each.entry.held_by_its_person(now, watched=watched)
        if held and not (watched and pause is None):
            raise HeinzelError(THEIRS)
        said = pause.model_dump(mode="json") if pause is not None else None
        data: dict[str, JsonValue] = {"entry_id": entry_id, "pause": said, **journal.marks(writer, author)}
        writer.append(OWN_SWITCHED, turn=author.turn, data=data)


def begin_standing(journal: OwnJournal, session: str, its: Due) -> bool:
    """Write down that this moment begins; False when it began before, is not due any more, or has to wait."""
    entry_id = its.kept.entry.entry_id
    with journal.crud.repository.control_writer(session) as writer:
        now = datetime.now(UTC)
        there = standing_kept(journal.crud, session, journal.facts(session), now)
        if not any(each.entry.entry_id == entry_id and due(each, now) is not None for each in there):
            return False
        its_own = standing_entry(entry_id)
        if its_own is not None and its_own.waits(journal.crud, session, now):
            return False
        writer.append(OWN_BEGAN, data={"entry_id": entry_id, "meant_for": its.meant_for.isoformat()})
        return True


__all__ = ["StandingEntry", "StandingWake", "register_standing_entry"]

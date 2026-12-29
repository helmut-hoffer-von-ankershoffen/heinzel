"""How a step ended: as the commands it started and the sub-Heinzel it sent did, not as its call came back (ADR 0252).

A call of `run` comes back also when its only command failed or was stopped, and one that goes on beside the answer
comes back at once. So a person hears of the work itself: what it is now, how it ended and how long it took.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._done_work",
    "heinzel.modules.heinzel._helper_record",
    "heinzel.modules.heinzel._step_kinds",
]

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Final, Protocol

from heinzel import SessionEvent
from heinzel.modules.heinzel._done_work import state_of
from heinzel.modules.heinzel._helper_record import helpers_in
from heinzel.modules.heinzel._step_kinds import kind_of

if TYPE_CHECKING:
    from heinzel.modules.heinzel._command_models import How, State
    from heinzel.modules.heinzel._commands import Known
    from heinzel.modules.heinzel._helper_record import Helper

BAD: Final[frozenset[str]] = frozenset({"failed", "ended-by-hz", "cut-off"})
"""The ends of a command or a sub-Heinzel that did not work; one that was stopped did not fail."""
SEARCH_ASKED: Final = "search.asked"
CARDS: Final = frozenset({SEARCH_ASKED, "data.asked"})
"""What stands in the journal when a step had to ask its person first."""
_LOOKS: Final = frozenset({"search", "page"})
_READS: Final = frozenset({"tool", "question", "file-read"})


@dataclass(frozen=True, slots=True)
class Work:
    """A command or a sub-Heinzel that a step started, and how it stands."""

    id: str
    turn: str
    state: "State"
    started: datetime
    ended: datetime | None
    outside: bool = False
    """Whether a stranger's words may be in what it says."""
    how: "How | None" = None
    """What ended a command; None while it runs, and for a sub-Heinzel."""
    code: int = 0
    """The number a command ended with."""

    @property
    def bad(self) -> bool:
        """Whether it did not work."""
        return self.state in BAD

    @property
    def by_press(self) -> bool:
        """Whether somebody stopped it: its person, or its Heinzel; else hz did, as when the Heinzel is retired."""
        return self.state == "stopped" and self.how in {None, "stopped"}


def commands_as(known: "Iterable[Known]") -> list[Work]:
    """The commands of a Heinzel as they stand now, the oldest first."""
    found = [
        Work(
            each.about.id,
            each.about.turn,
            state_of(each.ended),
            each.about.started,
            datetime.fromtimestamp(each.ended.at, UTC) if each.ended is not None else None,
            each.about.outside > 0,
            each.ended.how if each.ended is not None else None,
            each.ended.code if each.ended is not None else 0,
        )
        for each in known
    ]
    return sorted(found, key=lambda work: work.started)


def helper_as(helper: "Helper") -> Work:
    """A sub-Heinzel as the journal tells it."""
    state: State = helper.state  # type: ignore[assignment] # pyright: ignore[reportAssignmentType] - the journal's own words
    return Work(helper.id, helper.turn, state, helper.started, helper.ended, helper.outside)


def sent_by_call(events: Iterable[SessionEvent], session: str) -> dict[tuple[str, str], Work]:
    """The sub-Heinzel of each call that sent one, by its answer and the id of the call."""
    return {(each.turn, each.call): helper_as(each) for each in helpers_in(events, session).values() if each.call}


class Asks(Protocol):
    """A step that may have put a card before its person."""

    @property
    def name(self) -> str:
        """The tool, as the record names it."""
        ...

    @property
    def id(self) -> str:
        """The call; empty in a record from before hz wrote it down."""
        ...


def that_asked[Step: Asks](card: SessionEvent, running: Sequence[Step]) -> Step | None:
    """Which of the steps that run left this card; None when that is not clear.

    The card names its call. One from before that did not: then it is the only one of a kind that leaves such a card.
    """
    if given := str(card.data.get("call") or ""):
        return next((step for step in running if step.id == given), None)
    kinds = _LOOKS if card.kind == SEARCH_ASKED else _READS
    fits = [step for step in running if kind_of(step.name) in kinds]
    return fits[0] if len(fits) == 1 else None


__all__ = ["BAD", "CARDS", "Work", "commands_as", "helper_as", "sent_by_call", "that_asked"]

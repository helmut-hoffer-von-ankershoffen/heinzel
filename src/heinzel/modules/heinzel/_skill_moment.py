"""Says behind a message that now may be the moment to put a way of working into a skill, and why (ADR 0237).

At most one line, only with a reason, and only as a fact from hz's own records: the last answer went by a skill, the
person stepped into it, or the same job was changed again. Whether the message corrects anything is for the model to
read; hz never says that it does. The line stands behind the last message and in no later one, so the talk before it
stays letter for letter the same and the AI's cache holds.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._changes",
    "heinzel.modules.heinzel._crew_tools",
    "heinzel.modules.heinzel._job_records",
    "heinzel.modules.heinzel._note_tools",
    "heinzel.modules.heinzel._skill_learn",
    "heinzel.modules.heinzel._skill_shelf",
    "heinzel.modules.heinzel._turn_stop",
]

from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Final

from heinzel.modules.heinzel._changes import Changes
from heinzel.modules.heinzel._crew_tools import own_words
from heinzel.modules.heinzel._job_records import SAVED
from heinzel.modules.heinzel._note_tools import or_none
from heinzel.modules.heinzel._skill_learn import learns
from heinzel.modules.heinzel._skill_shelf import SkillShelf
from heinzel.modules.heinzel._turn_stop import stop_wanted

if TYPE_CHECKING:
    from collections.abc import Sequence

    from heinzel import Kernel, SessionEvent
    from heinzel.modules.heinzel._session_crud import SessionCrud

_LATELY: Final = timedelta(days=14)
_LOOKED_AT: Final = 50
_SECOND: Final = 2


def skill_moment(
    crud: "SessionCrud", kernel: "Kernel | None", session: str, accepted: "SessionEvent", *, hears_all: bool
) -> list[dict[str, str]]:
    """The line for the turn that answers `accepted`; none where nothing speaks for one.

    `hears_all`: whether this turn may hear what was written after a read; else no name of such a thing is said.
    """
    if kernel is None or not own_words(accepted, "theirs"):
        return []
    said = or_none(lambda: _line(crud, kernel, session, accepted, hears_all=hears_all))
    return [{"role": "system", "text": f"hz: {said}"}] if said else []


def _line(
    crud: "SessionCrud", kernel: "Kernel", session: str, accepted: "SessionEvent", *, hears_all: bool
) -> str | None:
    if learns(crud, session) != "on":
        return None
    events = crud.repository.control_read(session).events
    before = events[: accepted.seq - 1]
    turn = _last_answer(before)
    if turn is None:
        return None
    return (
        _by_a_skill(SkillShelf(kernel), session, turn)
        or _stepped_in(before, turn)
        or _changed_again(crud, session, before, turn, hears_all=hears_all)
    )


def _last_answer(before: "Sequence[SessionEvent]") -> str | None:
    """The answer or the report that stands right before this message; not the end of one that was read meanwhile."""
    begun = {event.key for event in before if event.kind == "interactive.started"}
    ended = (event.key for event in reversed(before) if event.kind == "message.replied" and event.key in begun)
    return next(ended, None)


def _by_a_skill(shelf: SkillShelf, session: str, turn: str) -> str | None:
    used = [each for each in shelf.used_in(turn) if each.state == "on"]
    if not used:
        return None
    known = used[-1]
    if session in shelf.off().get(known.id, ()):
        return None
    # A name that somebody else gave it, or that was written after a read, may repeat a stranger's words.
    which = "a skill" if known.source or known.after_reading else f"the skill “{known.name}”"
    return (
        f"your last answer went by {which}. If this message corrects how that work is done, change that skill in this "
        "answer and say why."
    )


def _stepped_in(before: "Sequence[SessionEvent]", turn: str) -> str | None:
    """Whether the person wrote while that answer was worked on, or stopped it."""
    start = next(event.seq for event in before if (event.kind, event.key) == ("interactive.started", turn))
    end = next(event.seq for event in before if (event.kind, event.key) == ("message.replied", turn))
    wrote = any(
        event.kind == "message.accepted" and event.data.get("when_busy") == "steer" and own_words(event, "theirs")
        for event in before[start:end]
    )
    if not wrote and not stop_wanted(before, turn):
        return None
    return (
        "your person stepped in during your last answer. If that changes how work is done that comes again, "
        "skill_write says what to do."
    )


def _changed_again(
    crud: "SessionCrud", session: str, before: "Sequence[SessionEvent]", turn: str, *, hears_all: bool
) -> str | None:
    """Whether the last answer changed a job that was changed already not long ago."""
    jobs = [event.data.get("job_id") for event in before if event.kind == SAVED and event.turn == turn]
    if not jobs:
        return None
    since = datetime.now(UTC) - _LATELY
    changes = [
        each
        for each in Changes(crud, session).seen(_LOOKED_AT).changes
        if each.kind == "changed" and each.job_id == jobs[-1] and not each.undone and not each.undoes
        if each.at >= since
    ]
    if len(changes) < _SECOND or changes[0].turn_id != turn:
        return None
    hidden = not changes[0].title or (changes[0].after_reading and not hears_all)
    which = "one of your jobs" if hidden else f"“{changes[0].title}”"
    number = "the second change" if len(changes) == _SECOND else f"change number {len(changes)}"
    return (
        f"this was {number} to how {which} is done in 14 days. If it will hold, put the way into a skill and let the "
        "job name it."
    )


__all__ = ["skill_moment"]

"""What the person wrote in one talk themselves, for whoever has to know that a word is theirs (ADR 0241).

Nothing an agent, a program or hz wrote is among it, also not in the person's place, and nothing they only passed on,
such as a page shared from another app.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._came_through",
    "heinzel.modules.heinzel._job_records",
    "heinzel.modules.heinzel._rewind",
]

from contextlib import suppress
from typing import TYPE_CHECKING, Final

from pydantic import ValidationError

from heinzel import HeinzelError
from heinzel.modules.heinzel._came_through import came_through
from heinzel.modules.heinzel._job_records import ANSWERED, ASKED, ROLE, SAVED
from heinzel.modules.heinzel._rewind import gone

if TYPE_CHECKING:
    from pydantic import JsonValue

    from heinzel import SessionEvent
    from heinzel.modules.heinzel._session_crud import SessionCrud

_NEWEST: Final = 2_000
"""How many of their messages count, the newest."""


def typed_here(  # noqa: PLR0913 - how much of it, and what of it counts for whom
    crud: "SessionCrud",
    session: str,
    before: int | None = None,
    most: int = _NEWEST,
    *,
    anywhere: bool = False,
    at_home: bool = False,
) -> list[str]:
    """The person's own messages in this talk, the newest first; those hz no longer keeps are not among them.

    `before`: only what stands in the journal before this place. `most`: no more than so many. `anywhere`: also what
    they typed at another computer of theirs (ADR 0243), for what gives nobody anything: when something ends, or what a
    number was meant for. `at_home`: for what stays and holds for all: none they went back from (ADR 0242).
    """
    from heinzel.modules.heinzel._crew_tools import own_words  # noqa: PLC0415 - it holds the tools of a whole chat
    from heinzel.modules.heinzel._search_journal import BY_PRESS  # noqa: PLC0415 - as above

    said = list[str]()
    events = crud.repository.control_read(session).events
    out = gone(events) if at_home else frozenset[int]()
    for event in reversed(events):
        if event.seq in out:
            continue
        if before is not None and event.seq >= before:
            continue
        if event.kind != "message.accepted" or (event.key or "").startswith(BY_PRESS):
            continue
        if came_through(event) and not anywhere:
            continue
        with suppress(HeinzelError, OSError, ValidationError):
            if text := own_words(event, read_own(crud, session, event)):
                said.append(text)
        if len(said) >= most:
            break
    return said


def typed_before_birth(crud: "SessionCrud", session: str, job_id: str, task: str) -> list[str]:
    """What the person had typed in the talk this Heinzel comes from, before the card that made it was written.

    Only for a job that came with it and has the same words still, and only if no data of the person's had been read
    there before that card. Both journals must say that this very card made it. What hz can't read counts as no.
    """
    with suppress(HeinzelError, OSError, ValidationError, KeyError, TypeError, AttributeError):
        saved = (event for event in crud.repository.control_read(session).events if event.kind == SAVED)
        first = next((event for event in saved if event.data.get("job_id") == job_id), None)
        if first is None or first.data.get("birth") is not True or _of(crud.read_body(session, first), "task") != task:
            return []
        maker, card = _of(first.data["born_in"], "session"), _of(first.data["born_in"], "ask")
        there = crud.repository.control_read(maker).events
        asked = next((event for event in there if (event.kind, event.key) == (ASKED, card)), None)
        made = any(
            (event.kind, event.key) == (ANSWERED, card)
            and event.data.get("yes") is True
            and event.data.get("made") == session
            for event in there
        )
        if made and asked is not None and asked.data.get("private") is False:
            return typed_here(crud, maker, before=asked.seq)
    return []


def _of(body: "JsonValue", name: str) -> str:
    """One text of a record.

    Raises:
        TypeError: If there is no such text.
    """
    said = body.get(name) if isinstance(body, dict) else None
    if not isinstance(said, str):
        raise TypeError(name)
    return said


def read_own(crud: "SessionCrud", session: str, event: "SessionEvent") -> str:
    """The text of one message."""
    return crud.read_message(session, event).text


def written_after_reading(crud: "SessionCrud", session: str, job_id: str = "") -> bool:
    """Whether the Heinzel wrote its role, or this job, after it had read something: a private word may be in there."""
    return any(
        event.data.get("after_reading") is True and (event.kind == ROLE or event.data.get("job_id") == job_id)
        for event in crud.repository.control_read(session).events
        if event.kind in {ROLE, SAVED}
    )


__all__ = ["typed_before_birth", "typed_here", "written_after_reading"]

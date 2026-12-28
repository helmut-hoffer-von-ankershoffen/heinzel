"""How long the talk with a Heinzel may get before its older part is summed up, chosen by its person (ADR 0242).

Without a choice hz's own setting `[heinzel] chat_history_kb` counts, and nothing is stored: "by itself" goes along
when that setting changes. A choice is a record in the Heinzel's journal and holds from the next answer on.

A file of its own, which no published hz has loaded (ADR 0180).
"""

from collections.abc import Iterable
from dataclasses import replace
from typing import TYPE_CHECKING, Final

from heinzel import HeinzelError, SessionEvent
from heinzel.modules.heinzel._turn_pace import TurnPace

if TYPE_CHECKING:
    from heinzel.modules.heinzel._session_crud import SessionCrud

CHOSEN: Final = "talk.length"
"""The record of a choice; the newest one counts. An hz from before it passes it over."""
LENGTHS: Final = (24, 48, 96, 160, 240)
"""What there is to choose, in kB. Below the first a summary would come with nearly every question."""


def chosen_length(events: Iterable[SessionEvent]) -> int | None:
    """How many kB somebody chose; None: hz's setting counts."""
    found: object = None
    for event in events:
        if event.kind == CHOSEN:
            found = event.data.get("kb")
    return found if isinstance(found, int) and LENGTHS[0] <= found <= LENGTHS[-1] else None


def as_chosen(pace: TurnPace, events: Iterable[SessionEvent]) -> TurnPace:
    """`pace` with the length somebody chose; what the model holds still bounds it afterwards (`fitting`)."""
    kb = chosen_length(events)
    return pace if kb is None else replace(pace, history_bytes=kb * 1000)


def choose_length(crud: "SessionCrud", session: str, kb: int | None, request: str) -> None:
    """Keep the choice; the same again changes nothing.

    Raises:
        HeinzelError: If it is none of the lengths, or the Heinzel is retired.
    """
    from heinzel.modules.heinzel._session_crud import is_retired  # noqa: PLC0415 - only for a change

    if kb is not None and kb not in LENGTHS:
        msg = f"Choose one of {', '.join(map(str, LENGTHS))} kB, or nothing for hz's own setting"
        raise HeinzelError(msg)
    with crud.repository.control_writer(session) as writer:
        events = crud.repository.control_read(session).events
        if is_retired(events):
            msg = "This Heinzel is retired; restore it first"
            raise HeinzelError(msg)
        if chosen_length(events) != kb:
            writer.append(CHOSEN, key=f"length-{request}", data={"kb": kb})

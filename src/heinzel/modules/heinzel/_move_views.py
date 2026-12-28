"""What a person sees of a Heinzel that moves, and the one press that gives it again what it was allowed (ADR 0225).

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._alerts",
    "heinzel.modules.heinzel._data_journal",
    "heinzel.modules.heinzel._job_journal",
    "heinzel.modules.heinzel._job_reads",
    "heinzel.modules.heinzel._job_sources",
    "heinzel.modules.heinzel._move_gave",
    "heinzel.modules.heinzel._move_marks",
    "heinzel.modules.heinzel._thing_journal",
]

import hashlib
from typing import TYPE_CHECKING, Final, Literal

from pydantic import AwareDatetime, Field

from heinzel import HeinzelError
from heinzel.modules.heinzel._alerts import Alerts
from heinzel.modules.heinzel._data_journal import ANSWERED, WORDS, always_since
from heinzel.modules.heinzel._job_journal import JobJournal
from heinzel.modules.heinzel._job_models import Access, May, MayFolder, MayRead
from heinzel.modules.heinzel._job_reads import refuse_unable
from heinzel.modules.heinzel._job_sources import what_is_missing
from heinzel.modules.heinzel._move_gave import DECIDED, waits
from heinzel.modules.heinzel._move_marks import MOVED
from heinzel.modules.heinzel._thing_journal import ThingJournal
from heinzel.spec._model import BaseModel

if TYPE_CHECKING:
    from datetime import datetime

    from heinzel import Kernel, SessionEvent
    from heinzel.modules.heinzel._session_crud import SessionCrud
    from heinzel.spec._private_data import DataKind

type Way = Literal["here", "waits", "packs", "asks", "elsewhere"]
_BESIDE_A_FOLDER: Final = (
    "It works in a folder here, and then its jobs read none of your data: take the folder back first"
)
_CHANGED: Final = "This is not the list you saw; look at it again before you answer"


class Again(BaseModel):
    """One thing a Heinzel was allowed where it lived before."""

    says: str = Field(description="What it was, in plain words.")
    needs: str = Field(description="What is missing here for it, or where you give it; empty: this press gives it.")


class MovedIn(BaseModel):
    """A Heinzel that came from another workspace, and what it was allowed there."""

    came_from: str = Field(description="The workspace it lived in before.")
    at: AwareDatetime = Field(description="When it began to live here.")
    again: list[Again] = Field(description="What it was allowed there and is not allowed here yet; empty: nothing.")
    shown: str = Field(description="This list in one word, for the press.")


class Home(BaseModel):
    """A workspace this Heinzel can move to, or why it can't."""

    connection: str = Field(description="The connection to it.")
    name: str = Field(description="What it is called.")
    problem: str = Field(description="Why it can't move there now; empty: it can.")


class HeinzelMove(BaseModel):
    """Where a Heinzel lives, and how far its move is."""

    way: Way = Field(
        description="`here`; `waits` until it has answered; `packs`: its things go over; `asks`: the other workspace "
        "has the last word; `elsewhere`: it lives there."
    )
    to: str = Field(description="The workspace it moves to or lives in; empty when it lives here.")
    connection: str = Field(description="The connection to that one; empty when it is cut or it lives here.")
    can_stay: bool = Field(description="Whether you can still stop it here.")
    can_take_back: bool = Field(description="Whether only you can say that it lives here: the connection is cut.")
    says: str = Field(description="What you should know, in one sentence; empty: nothing.")
    homes: list[Home] = Field(description="Your other workspaces, when it lives here.")
    moved_in: MovedIn | None = Field(description="Where it came from, if it moved here.")


def moved_in(kernel: "Kernel", crud: "SessionCrud", heinzel: str, events: "list[SessionEvent]") -> MovedIn | None:
    """What the page says of one that came from somewhere else."""
    came = next((each for each in reversed(events) if each.kind == MOVED), None)
    if came is None:
        return None
    ready, rest = _again(kernel, crud, heinzel, events)
    listed = [*(Again(says=_words(each), needs="") for each in ready), *rest]
    return MovedIn(came_from=str(came.data.get("from")), at=came.ts, again=listed, shown=_shown(came.ts, listed))


def _shown(at: "datetime", listed: list[Again]) -> str:
    said = [at.isoformat(), *(each.model_dump_json() for each in listed)]
    return hashlib.sha256("\n".join(said).encode()).hexdigest()[:32]


type _Thing = "May | DataKind"


def _again(
    kernel: "Kernel", crud: "SessionCrud", heinzel: str, events: "list[SessionEvent]"
) -> "tuple[list[_Thing], list[Again]]":
    """What one press gives again now, and what needs something else first."""
    waiting = waits(events)
    if waiting is None:
        return [], []
    ready, rest, gave = list[_Thing](), list[Again](), waiting[1]
    has = JobJournal(crud).access(heinzel).may
    for may in gave.access.may:
        if may in has:
            continue
        if not isinstance(may, MayRead):
            says = f"Work in the folder {may.folder}" if isinstance(may, MayFolder) else f"Use {may.name or may.place}"
            rest.append(Again(says=says, needs="Folders and programs differ here: choose it under “What it may use”"))
        elif any(isinstance(each, MayFolder) for each in has):  # `Access` lets nothing stand beside a folder
            rest.append(Again(says=_words(may), needs=_BESIDE_A_FOLDER))
        elif problem := _missing(kernel, may):
            rest.append(Again(says=_words(may), needs=problem))
        else:
            ready.append(may)
    ready.extend(kind for kind in gave.always if kind not in always_since(events))
    open_here = {each.path for each in ThingJournal(crud, heinzel).folders()}
    for each in gave.folders:
        if each.path not in open_here:
            says = f"Look{' and change' * each.change} in the folder {each.name}"
            rest.append(Again(says=says, needs="Folders stay on their own computer: give it one here in its chat"))
    if gave.alerts:
        now = {right.what for right in Alerts(kernel, crud).rights(heinzel).rights}
        needs = "Ask it in its chat to alert you: here it needs your word anew"
        rest.extend(Again(says=f"Alert you: {what}", needs=needs) for what in gave.alerts if what not in now)
    return ready, rest


def _missing(kernel: "Kernel", may: MayRead) -> str:
    alone = Access(may=[may])
    try:
        refuse_unable(kernel, alone)
    except HeinzelError as exc:
        return str(exc)
    return " ".join(what_is_missing(kernel, alone))


def _words(thing: "_Thing") -> str:
    if isinstance(thing, str):
        return f"Always read your {WORDS[thing]} in the chat"
    if isinstance(thing, MayRead):
        return f"Read your {WORDS[thing.data]} in its jobs" + (" and write answers" if thing.answers else "")
    return "Work with something of yours"


def give_again(kernel: "Kernel", crud: "SessionCrud", heinzel: str, shown: str, *, yes: bool) -> None:
    """Do what the person pressed under the list they saw: give all that can be given here, or leave all of it out.

    The caller has checked who pressed. With a yes, what needs something else first stays on the list.

    Raises:
        HeinzelError: If the list is another one by now.
    """
    events = crud.repository.control_read(heinzel).events
    now, waiting = moved_in(kernel, crud, heinzel, events), waits(events)
    if now is None or waiting is None or now.shown != shown:
        raise HeinzelError(_CHANGED)
    ready, rest = _again(kernel, crud, heinzel, events) if yes else ([], [])
    journal = JobJournal(crud)
    may: list[May] = [each for each in ready if not isinstance(each, str)]
    if may:
        ask = journal.ask(heinzel, Access(may=[*journal.access(heinzel).may, *may]), by="person")
        journal.answer(heinzel, ask.ask_id, ask.digest, yes=True)
    who = {"owner": crud.repository.principal_id, "origin": crud.repository.authentication}
    with crud.repository.control_writer(heinzel) as writer:
        for kind in ready:
            if isinstance(kind, str):
                key = f"data-{hashlib.sha256(f'{waiting[0]}:{kind}'.encode()).hexdigest()[:32]}"
                writer.append(ANSWERED, key=key, data={"kind": kind, "answer": "always", **who})
        if not rest:
            writer.append(DECIDED, key=waiting[0], data={"yes": yes, **who})


__all__ = ["Again", "HeinzelMove", "Home", "MovedIn", "give_again", "moved_in"]

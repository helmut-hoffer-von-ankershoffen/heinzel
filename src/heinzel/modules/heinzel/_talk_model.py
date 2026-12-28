"""The model and the effort of the talk with a Heinzel, chosen beside Send or by the Heinzel itself (ADR 0227).

The talk has a choice of its own, a record in the Heinzel's journal. Its level goes on choosing for its jobs, so a dear
model in the chat makes no hourly job dear. A choice holds from the next answer on: a turn reads it once, as it begins,
and an answer that is being written stays on what it began with.

A choice belongs to the way to the AI it was made for. Where the Heinzel runs on another one, its level decides again,
until somebody chooses there: nothing carries a dear model from a plan over to a key that pays for each answer.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._model_names",
]

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, replace
from pathlib import Path
from typing import TYPE_CHECKING, Final, cast, get_args

from heinzel import HeinzelError, SessionEvent
from heinzel.kernel import Effort
from heinzel.kernel.ai._ai_models import ModelOffer
from heinzel.modules.heinzel._change_models import THE_PERSON, Author
from heinzel.modules.heinzel._levels import EFFORT_ORDER, LevelChoice
from heinzel.modules.heinzel._model_names import EFFORT_TITLES, seen, short, title_of

if TYPE_CHECKING:
    from pydantic import JsonValue

    from heinzel.modules.heinzel._session_crud import SessionCrud

CHOSEN: Final = "talk.model"
"""The record of a choice; the newest one counts. An hz from before it passes it over."""
_HAIKU: Final = "The fastest. It sometimes says it did more than it did."
_CLAUDE_CODE: Final[dict[str, str]] = {
    "fable": "For the hardest questions. Takes its time, and some plans bill it on top.",
    "opus": "For hard work that needs care.",
    "sonnet": "For everyday work: a good answer in good time.",
    "haiku": _HAIKU,
}
"""The families Claude Code takes by name, the strongest first, and what each is good for."""


@dataclass(frozen=True, slots=True)
class Wanted:
    """A model and an effort somebody chose; what is left out the level decides."""

    model: str | None = None
    """Its id, or a word of its name such as `haiku`."""
    effort: Effort | None = None
    access: str | None = None
    """The way to the AI it was chosen for; None: whichever one it is."""

    def on(self, access: str) -> "Wanted":
        """What counts of it on the way `access`: all of it, or nothing where it was made for another one."""
        return self if self.access in {None, access} else Wanted()


def newest(events: Iterable[SessionEvent]) -> SessionEvent | None:
    """The record of the choice that counts."""
    found: SessionEvent | None = None
    for event in events:
        if event.kind == CHOSEN:
            found = event
    return found


def wanted_in(event: SessionEvent | None) -> Wanted:
    """What a record chose; nothing for none, and nothing of a word this hz doesn't know."""
    if event is None:
        return Wanted()
    model, effort, access = (event.data.get(name) for name in ("model", "effort", "access"))
    return Wanted(
        model if isinstance(model, str) else None,
        cast("Effort", effort) if effort in get_args(Effort) else None,
        access if isinstance(access, str) else None,
    )


def words_of(model: str | None, effort: str | None) -> tuple[str, str]:
    """A choice in a person's words, for the list of changes."""
    return title_of(model) if model else "its usual model", EFFORT_TITLES.get(cast("Effort", effort), "as usual")


def said(wanted: Wanted) -> "dict[str, JsonValue]":
    """The choice as its record keeps it."""
    return {"model": wanted.model, "effort": wanted.effort, "access": wanted.access}


def choose_for_talk(
    crud: "SessionCrud", session: str, wanted: Wanted, request: str, author: Author = THE_PERSON
) -> None:
    """Keep what somebody chose; the last word counts, and the same press again changes nothing.

    Raises:
        HeinzelError: If the Heinzel is retired.
    """
    from heinzel.modules.heinzel._job_journal import JobJournal  # noqa: PLC0415 - only for a change
    from heinzel.modules.heinzel._session_crud import is_retired  # noqa: PLC0415 - as above

    journal, key = JobJournal(crud), f"talk-{request}"
    with crud.repository.control_writer(session) as writer:
        events = crud.repository.control_read(session).events
        if is_retired(events):
            msg = "This Heinzel is retired; restore it first"
            raise HeinzelError(msg)
        if any(event.kind == CHOSEN and event.key == key for event in events) or wanted_in(newest(events)) == wanted:
            return
        writer.append(CHOSEN, key=key, turn=author.turn, data={**said(wanted), **journal.marks(writer, author)})


def claude_offers(folder: Path | None = None) -> list[ModelOffer]:
    """The models Claude Code takes, with the number of each one that has answered here (`_model_names`)."""
    known = seen(folder) if folder is not None else {}
    return [
        ModelOffer(
            id=family,
            title=title_of(known.get(family, family)),
            description=line,
            efforts=list(EFFORT_ORDER),
            thinking="adaptive",
        )
        for family, line in _CLAUDE_CODE.items()
    ]


def named(offers: list[ModelOffer], model: str) -> ModelOffer:
    """The model somebody means: its id, or a word of its name, as in “haiku”.

    Raises:
        HeinzelError: If none of these is it, or it can't be used now.
    """
    word = model.strip().casefold()
    found = next((offer for offer in offers if offer.id.casefold() == word), None) or next(
        (offer for offer in offers if word and (word in offer.id.casefold() or word in offer.label.casefold())), None
    )
    names = ", ".join(short(offer.label) for offer in offers if not why_not(offer))
    if found is None:
        msg = f"“{model[:60]}” isn't one of the models to choose from here: {names or 'there is none'}."
        raise HeinzelError(msg)
    if reason := why_not(found):
        msg = f"{short(found.label)} can't be used now. {reason} Choose another one: {names or 'there is none'}."
        raise HeinzelError(msg)
    return found


def why_not(offer: ModelOffer) -> str:
    """Why nobody can talk on this model now; empty when they can."""
    if not offer.tools:
        return "It can't use tools, which a Heinzel needs."
    return "" if offer.available else "It didn't answer when hz last asked for it."


def takes(offer: ModelOffer, effort: Effort) -> None:
    """Refuse an effort this model doesn't take.

    Raises:
        HeinzelError: If it doesn't.
    """
    if offer.thinking is not None and effort in offer.efforts:
        return
    efforts = [EFFORT_TITLES[each] for each in offer.efforts] if offer.thinking is not None else []
    has = f"It takes {', '.join(efforts)}." if efforts else "It takes no effort: leave that out."
    msg = f"{short(offer.label)} doesn't think at “{EFFORT_TITLES[effort]}”. {has}"
    raise HeinzelError(msg)


def with_effort(
    picked: LevelChoice, wanted: Wanted, offers: Mapping[str, ModelOffer], *, run: bool = False
) -> LevelChoice:
    """What the level or the exact model brought, with the effort that was chosen.

    `run`: nobody is there to choose again, so a run of a job takes the nearest effort below instead.

    Raises:
        HeinzelError: If the model doesn't take it.
    """
    if wanted.effort is None or picked.model is None or (offer := offers.get(picked.model)) is None:
        return picked
    if run:
        from heinzel.modules.heinzel._job_model import nearest_effort  # noqa: PLC0415 - it imports from here

        return replace(picked, effort=nearest_effort(offer, wanted.effort))
    takes(offer, wanted.effort)
    return replace(picked, effort=wanted.effort)

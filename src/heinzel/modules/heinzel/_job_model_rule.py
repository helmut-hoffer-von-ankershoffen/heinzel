"""What comes out when somebody names a model or an effort for a job: one table for every way to say it (ADR 0227).

Three things meet here: what the job runs on now, a card about it that may wait, and what is said. What waits on a card
is not what the job runs on, so a card never decides what an effort goes with.

**What the job would have** (`meant`). “Now” is what a run would start on this moment, whoever chose that.

| the job has             | an effort alone goes with  | the model it runs on, said again |
|-------------------------|----------------------------|----------------------------------|
| nothing                 | the model hz chooses       | that model, by its name          |
| an effort               | the model hz chooses       | that model, and the effort stays |
| a simple choice         | the model that word means  | nothing changes                  |
| a model                 | that model                 | nothing changes                  |
| a model that is gone    | the one that does its work | nothing changes                  |
| a model for another AI  | the model hz chooses       | that model, by its name          |

Another model comes with the effort that is said, else with the one the job had if that model takes it (chosen by
name, or meant by its simple choice), else with its usual one.

**What becomes of the card** (`card_after`). A card is the person's own where they spoke of what stands on it. Else the
Heinzel suggests it.

| who says what               | the card that waits         | it counts at once         | it needs a press     |
|-----------------------------|-----------------------------|---------------------------|----------------------|
| anybody                     | none                        | none                      | a new one            |
| the person, an effort alone | theirs, about another model | stays, and has the effort | the same             |
| the person, an effort alone | suggests another model      | stays as it is            | the new one instead  |
| the person, an effort alone | about the model it has now  | goes: this is the answer  | the new one instead  |
| the person, a model alone   | theirs, for an effort alone | stays, and has the model  | the same             |
| the person, anything else   | any                         | goes: this is the answer  | the new one instead  |
| the Heinzel by itself       | theirs                      | stays as it is            | stays, it is refused |
| the Heinzel by itself       | a suggestion                | stays as it is            | the new one instead  |

A card for an effort alone asks for no other model than the job has, also where the person named that one. Written for
a job with no model of its own and no simple choice, it names none and goes with the model the job has when it is
pressed (`as_it_stands` in `_other_heinzels`); where that one doesn't take the effort, the card says so and changes
nothing. Else it keeps the model it was written with, and so it does once another wish has joined it.

A card that asks for just what counts now goes as well, and none goes for words that hz can't read as a wish. One of
theirs keeps its effort when they only say its model once more. What may count at once at all, `dispatch` in
`_job_model_tool` decides before this; where the job has it already, the card follows as if it counted now.

A file of its own, which no published hz has loaded (ADR 0180).
"""

from dataclasses import dataclass
from typing import TYPE_CHECKING, Final, Literal

from heinzel.modules.heinzel._job_model import JobModel, as_chosen

if TYPE_CHECKING:
    from pydantic import JsonValue

    from heinzel.kernel import Effort
    from heinzel.modules.heinzel._job_choice import JobChoices
    from heinzel.modules.heinzel._job_models import HeinzelJob
    from heinzel.modules.heinzel._session_crud import SessionCrud

ON_A_CARD: Final = "job.model.asked"
"""The record of a choice that was put on a card, and whether the person spoke of it themselves."""

After = Literal["none", "stays", "joins", "goes", "new", "refused"]
"""The card afterwards: `joins` gets what is said now and keeps the rest; `new` takes the place of the last one."""


@dataclass(frozen=True, slots=True)
class Meant:
    """What somebody says about a job, as the job would have it."""

    whole: JobModel | None
    """The choice the job would have; None: what it runs on stays as it is."""
    said: JobModel
    """What of it is new, for only that can be too dear to count without a press."""
    effort_alone: bool


@dataclass(frozen=True, slots=True)
class OnTheCard:
    """The choice on the card that waits for the same job."""

    chosen: JobModel | None
    """None where it asks for a simple choice, or for hz to choose again."""
    theirs: bool
    """Whether the person spoke of it, so that it is no suggestion of the Heinzel."""
    another_model: bool
    """Whether a run would go on another model than now."""
    just_that: bool
    """Whether it asks for just what is said now."""
    effort_alone: bool
    """Whether it asks for an effort on the model the job has now, and for no other model."""
    same_model_again: bool
    """Whether what is said now is only the model that stands on it."""


def meant(choices: "JobChoices", job: "HeinzelJob", new: JobModel, *, names_the_model: bool) -> Meant:
    """What `new` would make of the job; `names_the_model`: the person has said the model of it themselves.

    Raises:
        HeinzelError: If the model the job runs on doesn't take the effort.
    """
    if new.model is not None and new.model != choices.kept(job):
        effort = _had(choices, job, new) if new.effort is None else None
        offer = next((each for each in choices.offers if each.id == new.model), None)
        if effort is not None and offer is not None and offer.thinking is not None and effort in offer.efforts:
            return Meant(choices.chosen(new.model, effort), new, effort_alone=False)
        return Meant(new, new, effort_alone=False)
    if new.effort is None:
        return Meant(None, new, effort_alone=False)
    said = JobModel(effort=new.effort, access=new.access)
    return Meant(choices.with_effort(job, new.effort), said, effort_alone=new.model is None or not names_the_model)


def _had(choices: "JobChoices", job: "HeinzelJob", new: JobModel) -> "Effort | None":
    """The effort somebody chose for this job on the AI of `new`, by name or with a simple choice.

    Raises:
        HeinzelError: As `meant`.
    """
    had: JobModel | None = getattr(job, "runs_on", None)
    if had is not None:
        return had.effort if had.access in {None, new.access} else None
    now = choices.asks(job) if getattr(job, "thinking", None) is not None else None
    return now.effort if now is not None else None


def card_after(card: OnTheCard | None, wants: Meant, *, counts: bool, theirs: bool, plain: bool) -> After:
    """What becomes of the card that waits, by the table above.

    `theirs`: the person has spoken of it; `plain`: as a wish hz can read, for only that takes a card away.
    """
    if card is None:
        return "none" if counts else "new"
    beside = wants.effort_alone and card.another_model
    if theirs and card.theirs and card.effort_alone and wants.said.effort is None:
        return "joins"
    if counts:
        if card.just_that or (plain and not beside):
            return "goes"
        return "joins" if beside and theirs and card.theirs else "stays"
    if card.theirs and not theirs:
        return "refused"
    return "joins" if card.theirs and (beside or card.same_model_again) else "new"


def keep_whose(  # noqa: PLR0913 - which job of whom, and whose choice it is
    crud: "SessionCrud", session: str, whose: str, job_id: str, chosen: JobModel, *, theirs: bool
) -> None:
    """Remember in this chat whether the person spoke of what stands on the card for this job of the Heinzel `whose`."""
    data: dict[str, JsonValue] = {
        "whose": whose,
        "their_job": job_id,
        "choice": chosen.model_dump(mode="json"),
        "theirs": theirs,
    }
    with crud.repository.control_writer(session) as writer:
        writer.append(ON_A_CARD, data=data)


def is_theirs(crud: "SessionCrud", session: str, whose: str, job_id: str, chosen: JobModel | None) -> bool:
    """Whether the person spoke of this choice on a card; the newest record counts, and without one it is suggested."""
    events = crud.repository.control_read(session).events
    kept = [each.data for each in events if each.kind == ON_A_CARD]
    newest = next((e for e in reversed(kept) if (e.get("whose"), e.get("their_job")) == (whose, job_id)), None)
    if newest is None or chosen is None:
        return False
    # An effort alone is shown with the model the job has got since.
    spoke_of = as_chosen(newest.get("choice"))
    same = spoke_of == chosen or (spoke_of is not None and (spoke_of.model, spoke_of.effort) == (None, chosen.effort))
    return newest.get("theirs") is True and same


__all__ = ["ON_A_CARD", "Meant", "OnTheCard", "card_after", "is_theirs", "keep_whose", "meant"]

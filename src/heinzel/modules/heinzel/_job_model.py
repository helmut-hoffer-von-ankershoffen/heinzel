"""The model and the effort somebody chose for one job, and what a run makes of them (ADR 0227).

“Quick”, “normal” and “thorough” stay the simple choice: they say how hard a job thinks, and hz knows which model and
effort that is. Whoever wants another one names it, and then it stands with the job, beside its words. A job has one of
the two and never both.

A choice belongs to the way to the AI it was made for, as in a talk: on another one the Heinzel's own counts, so that
nothing carries a dear model from a plan over to a key that pays for each run. A model that is no longer offered stops
no run: the nearest one of the same maker does it, and the report says so once.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._levels",
    "heinzel.modules.heinzel._model_names",
    "heinzel.modules.heinzel._talk_model",
]

import re
from typing import TYPE_CHECKING, Any, Final

from pydantic import ConfigDict, Field, ValidationError, model_validator

from heinzel.kernel import Effort
from heinzel.modules.heinzel._levels import EFFORT_ORDER
from heinzel.modules.heinzel._model_names import EFFORT_TITLES, short, title_of
from heinzel.modules.heinzel._talk_model import Wanted, why_not
from heinzel.spec._model import BaseModel

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from heinzel.kernel.ai._ai_models import ModelOffer
    from heinzel.modules.heinzel._model_names import RanOn
    from heinzel.spec._ai_model_types import Level as Tier

_FAMILIES: Final = ("haiku", "sonnet", "opus", "fable")
"""Claude's families from the smallest to the strongest: where one is gone, its neighbour is the nearest."""
_BY_ITSELF: Final = "opus"
"""The strongest one hz puts in the place of another one: the one above it only a person chooses."""
_WORDS: Final = re.compile(r"[a-z]{3,}")


class JobModel(BaseModel):
    """What the runs of a job run on, because somebody chose it for this job."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    model: str | None = Field(
        default=None, max_length=200, description="The model, as job-model names it; null: only the effort was chosen."
    )
    effort: Effort | None = Field(default=None, description="How hard it thinks; null: as the Heinzel usually does.")
    access: str | None = Field(default=None, max_length=200, description="The way to the AI it was chosen for.")
    title: str = Field(default="", max_length=200, description="What the model was called for a person then.")

    @model_validator(mode="after")
    def says_something(self) -> "JobModel":
        """An empty choice is none.

        Raises:
            ValueError: If neither a model nor an effort is there.
        """
        if self.model is None and self.effort is None:
            msg = "Choose a model, an effort or both"
            raise ValueError(msg)
        return self


def one_of_both(fields: "dict[str, Any]") -> "dict[str, Any]":
    """The fields of a job that would change, where the simple choice and a named model take each other's place."""
    if fields.get("runs_on") is not None:
        return fields | {"thinking": None}
    return fields | {"runs_on": None} if "thinking" in fields else fields


def in_words(chosen: JobModel | None, language: str = "English") -> str:
    """The choice as a person reads it: “Opus 5.6, high”, “high effort”."""
    if chosen is None:
        return "what hz finds right for it"
    title = chosen.title or (title_of(chosen.model) if chosen.model else "")
    effort = EFFORT_TITLES[chosen.effort].lower() if chosen.effort is not None else ""
    return (
        ", ".join(filter(None, [title, effort]))
        if title
        else (f"Aufwand „{effort}“" if language == "German" else f"{effort} effort")
    )


def nearest_effort(offer: "ModelOffer", effort: "Effort | None") -> "Effort | None":
    """The effort this model takes that comes closest without being above it; its least where all are above."""
    if effort is None or offer.thinking is None or not offer.efforts:
        return None
    takes, most = [EFFORT_ORDER.index(each) for each in offer.efforts], EFFORT_ORDER.index(effort)
    return EFFORT_ORDER[max((each for each in takes if each <= most), default=min(takes))]


def words_in(offer: "ModelOffer", offers: "Sequence[ModelOffer]") -> frozenset[str]:
    """The words that tell this model from the others of its AI, such as `opus`; none that they all have."""
    each = [frozenset(_WORDS.findall(f"{one.id} {one.label}".casefold())) for one in offers]
    common = frozenset[str].intersection(*each) if len(each) > 1 else frozenset({"claude"})
    return frozenset(_WORDS.findall(f"{offer.id} {offer.label}".casefold())) - common


def nearest(chosen: JobModel, offers: "Sequence[ModelOffer]", marked: "Mapping[Tier, str]") -> "ModelOffer | None":
    """The chosen model, or the one of the same maker that comes closest; None where hz knows of none.

    The same model under its new number first, then the family beside it, and else the middle one of its maker. What hz
    puts in its place is never the dearest: Fable runs a job only where a person has chosen Fable. None then is what the
    Heinzel begins with.
    """
    usable = [offer for offer in offers if not why_not(offer)]
    if (exact := next((offer for offer in usable if offer.id == chosen.model), None)) is not None:
        return exact
    was = frozenset(_WORDS.findall(f"{chosen.model} {chosen.title}".casefold()))
    above = frozenset(_FAMILIES[_FAMILIES.index(_BY_ITSELF) + 1 :])
    # The dearest does a job only where a person chose that very family.
    usable = [each for each in usable if not above & words_in(each, ()) or above & words_in(each, ()) & was]
    if (same := next((offer for offer in usable if words_in(offer, offers) & was), None)) is not None:
        return same
    ranks = {offer.id: rank for offer in usable for rank, name in enumerate(_FAMILIES) if name in offer.id.casefold()}
    at = next((rank for rank, name in enumerate(_FAMILIES) if name in was), None)
    if at is not None and (known := [offer for offer in usable if offer.id in ranks]):
        return min(known, key=lambda offer: (abs(ranks[offer.id] - at), ranks[offer.id]))
    return next((offer for offer in usable if offer.id == marked.get("medium")), None)


def as_chosen(stored: object) -> JobModel | None:
    """The choice in the record of a job; None for one that this hz doesn't know, so that the job still runs."""
    try:
        return JobModel.model_validate(stored) if isinstance(stored, dict) else None
    except ValidationError:
        return None


def for_run(chosen: JobModel, access: str, offers: "Sequence[ModelOffer]", marked: "Mapping[Tier, str]") -> Wanted:
    """What a run takes of the choice on the way `access`; nothing of one that was made for another way."""
    if chosen.access not in {None, access}:
        return Wanted()
    if chosen.model is None:
        return Wanted(None, chosen.effort, access)
    if (offer := nearest(chosen, offers, marked)) is None:
        return Wanted()
    return Wanted(offer.id, nearest_effort(offer, chosen.effort), access)


def on_this_way(
    chosen: JobModel | None,
    wanted: Wanted,
    access: str,
    offers: "Sequence[ModelOffer]",
    marked: "Mapping[Tier, str]",
) -> tuple[Wanted, bool]:
    """What a turn asks for, once the choice for its job is counted in, and whether its effort may give way.

    A helper of a run asks for more itself (`wanted`), and that comes first: its model, and how hard it thinks.
    """
    if chosen is None or wanted.model is not None:
        return wanted, False
    own = for_run(chosen, access, offers, marked)
    return (own, True) if wanted.effort is None else (Wanted(own.model, wanted.effort, access), False)


def instead(chosen: JobModel | None, access: str | None, got: "RanOn | None") -> str:
    """Why a run goes on something else than what was chosen, in one sentence; empty when it does not."""
    if chosen is None or got is None:
        return ""
    runs = f"{got.title}, {got.effort_title.lower()}" if got.effort_title else got.title
    if chosen.access is not None and chosen.access != access:
        return (
            f"{_sentence(in_words(chosen))} was chosen for another AI than this Heinzel has now, so it runs on {runs}."
        )
    if chosen.model is not None and chosen.model != got.model:
        title = chosen.title or title_of(chosen.model)
        return f"{short(title)} is not offered any more, so it runs on {runs}."
    if chosen.effort is not None and chosen.effort != got.effort:
        return f"{got.title} does not think at “{EFFORT_TITLES[chosen.effort]}”, so it runs on {runs}."
    return ""


def _sentence(words: str) -> str:
    return words[:1].upper() + words[1:]


__all__ = [
    "JobModel",
    "as_chosen",
    "for_run",
    "in_words",
    "instead",
    "nearest",
    "nearest_effort",
    "on_this_way",
    "one_of_both",
    "words_in",
]

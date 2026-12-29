"""The model and the effort somebody chose for one job, and what a run makes of them (ADR 0227).

“Quick”, “normal” and “thorough” stay the simple choice: they say how hard a job thinks, and hz knows which model and
effort that is. Whoever wants another one names it, and then it stands with the job, beside its words. A job has one of
the two and never both.

A choice belongs to the way to the AI it was made for, as in a talk: on another one the Heinzel's own counts, so that
nothing carries a dear model from a plan over to a key that pays for each run. A choice names one version. Once that is
gone, the next higher one does the job, and the report says so once (ADR 0256, `_model_versions`).

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._job_unread",
    "heinzel.modules.heinzel._levels",
    "heinzel.modules.heinzel._model_names",
    "heinzel.modules.heinzel._model_versions",
    "heinzel.modules.heinzel._talk_model",
]

import re
from typing import TYPE_CHECKING, Any, Final, override

from pydantic import ConfigDict, Field, ValidationError, model_validator

from heinzel.kernel import Effort
from heinzel.modules.heinzel._job_unread import unmarked
from heinzel.modules.heinzel._levels import EFFORT_ORDER
from heinzel.modules.heinzel._model_names import EFFORT_TITLES, RanOn, short, title_of
from heinzel.modules.heinzel._model_versions import StandIn, stands_in, version_of
from heinzel.modules.heinzel._talk_model import Wanted
from heinzel.spec._ai_model_types import Level as Tier
from heinzel.spec._model import BaseModel

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from heinzel.kernel.ai._ai_models import ModelOffer

_WORDS: Final = re.compile(r"[a-z]{3,}")
MAX_REASON: Final = 160


class JobModel(BaseModel):
    """What the runs of a job run on, because somebody chose it for this job."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    model: str | None = Field(
        default=None, max_length=200, description="The model, as job-model names it; null: only the effort was chosen."
    )
    effort: Effort | None = Field(default=None, description="How hard it thinks; null: as the Heinzel usually does.")
    access: str | None = Field(default=None, max_length=200, description="The way to the AI it was chosen for.")
    title: str = Field(default="", max_length=200, description="What the model was called for a person then.")
    tier: Tier | None = Field(
        default=None, description="How its AI had marked it: what is higher when it is gone and nothing else tells."
    )
    why: str = Field(
        default="", max_length=MAX_REASON, description="Why the Heinzel chose this, in its own few words; else empty."
    )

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

    @override
    def __eq__(self, other: object) -> bool:
        """The same choice, whatever the model was called then and whoever gave which reason."""
        return isinstance(other, JobModel) and self._choice == other._choice

    @override
    def __hash__(self) -> int:
        return hash(self._choice)

    @property
    def _choice(self) -> tuple[str | None, str | None, str | None]:
        return self.model, self.effort, self.access


class JobRunsOn(BaseModel):
    """What the next run of a job goes on, by name."""

    now: RanOn | None = Field(
        default=None, description="The model and effort; none when none can start, see `problem`."
    )
    words: str = Field(description="That for a person, e.g. `Sonnet 5.6, medium`; it also says what isn't known.")
    chosen: str = Field(default="", description="What somebody chose for this job, in words; empty: hz chooses by it.")
    why: str = Field(default="", description="Why the Heinzel chose that, in its own words.")
    instead: str = Field(default="", description="Why it runs on something else than before or than was chosen.")
    problem: str | None = Field(default=None, description="Why hz can't say it now, in a sentence.")


def one_of_both(fields: "dict[str, Any]") -> "dict[str, Any]":
    """The fields of a job that would change, where the simple choice and a named model take each other's place."""
    if fields.get("runs_on") is not None:
        return fields | {"thinking": None}
    return fields | {"runs_on": None} if "thinking" in fields else fields


def with_version(model: str, title: str, language: str = "") -> str:
    """The name of a model, which says so where nobody knows its version yet: “Opus (version not known yet)”."""
    if version_of(model).number or version_of(title).number:
        return title
    return f"{title} ({'Version noch nicht bekannt' if language == 'German' else 'version not known yet'})"


def in_words(chosen: JobModel | None, language: str = "English", *, version: bool = True) -> str:
    """The choice as a person reads it: “Opus 5.6, high”, “high effort”.

    `version`: it also says where that is not known yet; not of a choice that is over, for which it doesn't matter.
    """
    if chosen is None:
        return "what hz finds right for it"
    title = chosen.title or (title_of(chosen.model) if chosen.model else "")
    if version and chosen.model:
        title = with_version(chosen.model, title, language)
    effort = EFFORT_TITLES[chosen.effort].lower() if chosen.effort is not None else ""
    return (
        ", ".join(filter(None, [title, effort]))
        if title
        else (f"Aufwand „{effort}“" if language == "German" else f"{effort} effort")
    )


def nearest_effort(offer: "ModelOffer", effort: "Effort | None") -> "Effort | None":
    """The effort this model takes that comes closest, the lower one of two as close."""
    if effort is None or offer.thinking is None or not offer.efforts:
        return None
    at = EFFORT_ORDER.index(effort)
    return min(offer.efforts, key=lambda each: (abs(EFFORT_ORDER.index(each) - at), EFFORT_ORDER.index(each)))


def words_in(offer: "ModelOffer", offers: "Sequence[ModelOffer]") -> frozenset[str]:
    """The words that tell this model from the others of its AI, such as `opus`; none that they all have."""
    each = [frozenset(_WORDS.findall(f"{one.id} {one.label}".casefold())) for one in offers]
    common = frozenset[str].intersection(*each) if len(each) > 1 else frozenset({"claude"})
    return frozenset(_WORDS.findall(f"{offer.id} {offer.label}".casefold())) - common


def nearest(chosen: JobModel, offers: "Sequence[ModelOffer]", marked: "Mapping[Tier, str]") -> StandIn | None:
    """The version that was chosen, or what stands in for it (`stands_in`); None where hz knows of nothing."""
    return stands_in(chosen.model or "", chosen.tier, offers, marked.get("medium"))


def as_chosen(stored: object) -> JobModel | None:
    """The choice in the record of a job; None for one that this hz doesn't know, so that the job still runs."""
    try:
        return JobModel.model_validate(stored) if isinstance(stored, dict) else None
    except ValidationError:
        return None


def given(chosen: JobModel | None, own: str | None, access: str | None) -> JobModel | None:
    """What a job is to run on: what was chosen for it, and else the exact model its Heinzel has (`own`)."""
    if own is None or (chosen is not None and (chosen.model is not None or chosen.access not in {None, access})):
        return chosen
    return JobModel(model=own, effort=chosen.effort if chosen is not None else None, access=access)


def held_to(chosen: JobModel | None, access: str) -> tuple[str | None, str]:
    """The model a job is held to on the way `access`, and its name; None where nobody chose one there."""
    if chosen is None or chosen.model is None or chosen.access not in {None, access}:
        return None, ""
    return chosen.model, short(chosen.title or title_of(chosen.model))


def for_run(chosen: JobModel, access: str, offers: "Sequence[ModelOffer]", marked: "Mapping[Tier, str]") -> Wanted:
    """What a run takes of the choice on the way `access`; nothing of one that was made for another way."""
    if chosen.access not in {None, access}:
        return Wanted()
    if chosen.model is None:
        return Wanted(None, chosen.effort, access)
    if (found := nearest(chosen, offers, marked)) is None:
        return Wanted()
    offer = found.offer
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


def runs_words(got: RanOn) -> str:
    """“Sonnet 5.6, medium”."""
    return f"{got.title}, {got.effort_title.lower()}" if got.effort_title else got.title


def runs_line(chosen: "JobModel | None", language: str = "", about: str = "") -> str:
    """Hz's own line in the chat on what a new job runs on, and why; `about`: which one, where nothing else says it."""
    if chosen is None:
        return ""
    what = in_words(chosen, language or "English")
    who = about or ("Der Job" if language == "German" else "It")
    why = f": {unmarked(chosen.why.rstrip('.'))}" if chosen.why else ""
    return f"{who} läuft mit {what}{why}." if language == "German" else f"{who} runs on {what}{why}."


def same_version(chosen: str, got: str) -> bool:
    """Whether it is the version that was chosen; a name without a number means the newest of its family."""
    was, now = version_of(chosen), version_of(got)
    return chosen == got or (was.family == now.family and was.number in {now.number, ()})


def instead(  # noqa: PLR0913 - the choice, what came of it, and how that is said
    chosen: JobModel | None,
    access: str | None,
    got: RanOn | None,
    *,
    dearer: bool = False,
    lower: bool = False,
    language: str = "",
) -> str:
    """Why a run goes on something else than what was chosen, in a sentence or two; empty when it does not.

    `dearer`: whether that costs clearly more; `lower`: whether it is a lower one, for nothing higher is there.
    """
    if chosen is None or got is None:
        return ""
    german, runs = language == "German", runs_words(got)
    if chosen.access is not None and chosen.access != access:
        what = _sentence(in_words(chosen, language or "English", version=False))
        return (
            f"{what} wurde für eine andere KI gewählt; dieser Heinzel hat eine neue. Darum läuft dieser Job mit {runs}."
            if german
            else f"{what} was chosen for another AI than this Heinzel has now, so it runs on {runs}."
        )
    if chosen.model is not None and not same_version(chosen.model, got.model):
        title = short(chosen.title or title_of(chosen.model))
        return " ".join(
            filter(
                None,
                [
                    f"{title} gibt es nicht mehr, darum läuft dieser Job jetzt mit {runs}."
                    if german
                    else f"{title} is not offered any more, so it runs on {runs}.",
                    ("Etwas Höheres gibt es hier nicht." if german else "There is nothing higher here.")
                    if lower
                    else "",
                    ("Das kostet deutlich mehr." if german else "That costs clearly more.") if dearer else "",
                ],
            )
        )
    if chosen.effort is not None and chosen.effort != got.effort:
        effort = EFFORT_TITLES[chosen.effort]
        return (
            f"{got.title} kennt den Aufwand „{effort}“ nicht, darum läuft dieser Job mit {runs}."
            if german
            else f"{got.title} does not think at “{effort}”, so it runs on {runs}."
        )
    return ""


def answered_by(asked: RanOn, got: RanOn, *, lost: str = "", dearer: bool = False, language: str = "") -> str:
    """Why a run goes on another model than hz asks for: its AI answers with that one.

    `lost`: the model that was chosen, where that one is gone and hz asks for the next one already.
    """
    if language == "German":
        asks = (
            f"{lost} gibt es nicht mehr, darum fragt dieser Job jetzt nach {asked.title}"
            if lost
            else f"Dieser Job fragt nach {asked.title}"
        )
        said = f"{asks}, aber es antwortet {got.title}. Darum läuft er mit {runs_words(got)}."
        return f"{said} Das kostet deutlich mehr." if dearer else said
    asks = (
        f"{lost} is not offered any more. This job asks for {asked.title} now"
        if lost
        else (f"This job asks for {asked.title}")
    )
    said = f"{asks}, but {got.title} answers, so it runs on {runs_words(got)}."
    return f"{said} That costs clearly more." if dearer else said


def _sentence(words: str) -> str:
    return words[:1].upper() + words[1:]


__all__ = [
    "MAX_REASON",
    "JobModel",
    "JobRunsOn",
    "answered_by",
    "as_chosen",
    "for_run",
    "given",
    "held_to",
    "in_words",
    "instead",
    "nearest",
    "nearest_effort",
    "on_this_way",
    "one_of_both",
    "runs_line",
    "runs_words",
    "same_version",
    "with_version",
    "words_in",
]

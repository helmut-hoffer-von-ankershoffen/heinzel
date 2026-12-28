"""What a job ran on last, so that its version stays known and a change of it is said once (ADR 0256).

Claude Code takes a family by its name and runs the newest version of it. So a job for which somebody chose “Sonnet”
is held, from its first run on, to the version that answered then. Where nobody chose, hz goes on choosing; when that
means another version, model or effort than the last time, the next report says so.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._job_model",
    "heinzel.modules.heinzel._model_names",
    "heinzel.modules.heinzel._model_versions",
]

from typing import TYPE_CHECKING, Any, Final, cast

from pydantic import JsonValue, ValidationError

from heinzel.modules.heinzel._job_model import JobModel, runs_words, same_version
from heinzel.modules.heinzel._model_names import RanOn, short, title_of
from heinzel.modules.heinzel._model_versions import untagged, version_of

if TYPE_CHECKING:
    from collections.abc import Iterable

    from heinzel import SessionEvent
    from heinzel.modules.heinzel._job_models import HeinzelJob
    from heinzel.modules.heinzel._session_crud import SessionCrud

KEPT: Final = "job.kept"
"""The record of what a job ran on; a new one only when that is another one than before."""


def _asked(job: "HeinzelJob", access: str | None) -> dict[str, JsonValue]:
    """What the job was to run on, by which a record counts for it or not."""
    chosen: JobModel | None = getattr(job, "runs_on", None)
    return {
        "thinking": getattr(job, "thinking", None),
        "model": chosen.model if chosen is not None else None,
        "effort": chosen.effort if chosen is not None else None,
        "access": access,
    }


def last(events: "Iterable[SessionEvent]", job: "HeinzelJob", access: str | None) -> RanOn | None:
    """What this job ran on last with the choice it has now; None before the first run with it."""
    newest = None
    for event in events:
        if event.kind == KEPT and event.data.get("job_id") == job.job_id:
            newest = cast("dict[str, Any]", event.data)
    if newest is None or newest.get("asked") != _asked(job, access):
        return None
    try:
        return RanOn.model_validate(newest.get("ran"))
    except ValidationError:
        return None


def pinned(events: "Iterable[SessionEvent]", job: "HeinzelJob", access: str | None) -> JobModel | None:
    """The choice of a job with its version, where it was made before anyone knew that."""
    chosen: JobModel | None = getattr(job, "runs_on", None)
    if chosen is None or chosen.model is None or chosen.access not in {None, access}:
        return chosen
    was = version_of(chosen.model)
    if was.number or (ran := last(events, job, access)) is None or version_of(ran.model).family != was.family:
        return chosen
    return chosen.model_copy(update={"model": ran.model, "title": short(title_of(ran.model))})


def _of_it(chosen: JobModel | None, ran: RanOn) -> bool:
    """Whether `ran` is of the family that was chosen."""
    return chosen is not None and version_of(chosen.model or "").family == version_of(ran.model).family


def keep(crud: "SessionCrud", session: str, job: "HeinzelJob", access: str | None, ran: RanOn) -> None:
    """Remember what a run went on, if the one before it went on something else.

    A chosen job keeps the version of its first run: once that is gone, its page goes on saying what stands in for it.
    """
    chosen: JobModel | None = getattr(job, "runs_on", None)
    held = chosen is not None and chosen.model is not None
    with crud.repository.control_writer(session) as writer:
        before = last(crud.repository.control_read(session).events, job, access)
        # What stood in while the whole family was gone is no version of it, so the first one that is takes its place.
        found = held and before is not None and not _of_it(chosen, before) and _of_it(chosen, ran)
        if before is None or (before != ran and (found or not held)):
            data = {"job_id": job.job_id, "asked": _asked(job, access), "ran": ran.model_dump(mode="json")}
            writer.append(KEPT, data=cast("dict[str, JsonValue]", data))


def another_one(was: RanOn | None, now: RanOn | None, language: str = "") -> str:
    """The sentence for a job nobody chose a model for, when hz's own choice is another one by now; else empty."""
    if (
        was is None
        or now is None
        or (same_version(was.model, untagged(now.model, was.model)) and was.effort == now.effort)
    ):
        return ""
    before, after = runs_words(was), runs_words(now)
    return (
        f"Dieser Job lief bisher mit {before}. Ab jetzt läuft er mit {after}."
        if language == "German"
        else f"This job ran on {before} until now. From now on it runs on {after}."
    )


__all__ = ["KEPT", "another_one", "keep", "last", "pinned"]

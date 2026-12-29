"""What a job ran on last, so that its version stays known and a change of it is said once (ADR 0256).

Claude Code takes a family by its name and runs the newest version of it. So a job for which somebody chose “Sonnet”
is held, from its first run on, to the version that answered then. Where nobody chose, hz goes on choosing; when that
means another version, model or effort than the last time, the next report says so. Of a job from before there were
these records, its last run tells what it ran on.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._chat_access",
    "heinzel.modules.heinzel._job_fields",
    "heinzel.modules.heinzel._job_journal",
    "heinzel.modules.heinzel._job_model",
    "heinzel.modules.heinzel._job_records",
    "heinzel.modules.heinzel._model_names",
    "heinzel.modules.heinzel._model_versions",
    "heinzel.modules.heinzel._turn_activity",
]

from typing import TYPE_CHECKING, Any, Final, cast

from pydantic import JsonValue, ValidationError

from heinzel import HeinzelError
from heinzel.modules.heinzel._chat_access import CLAUDE_CODE
from heinzel.modules.heinzel._job_fields import as_read
from heinzel.modules.heinzel._job_journal import JobJournal
from heinzel.modules.heinzel._job_model import JobModel, runs_words, same_version
from heinzel.modules.heinzel._job_records import SAVED, STARTED
from heinzel.modules.heinzel._model_names import RanOn, of_reply, short, title_of
from heinzel.modules.heinzel._model_versions import untagged, version_of
from heinzel.modules.heinzel._turn_activity import interactive_turn_id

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


def before_records(
    crud: "SessionCrud", session: str, events: "list[SessionEvent]", job: "HeinzelJob", access: str | None
) -> RanOn | None:
    """What a job from before these records ran on last, on Claude Code, which set its effort by itself then.

    None once there is a record of it, and where somebody has chosen something else for it since that run.
    """
    mine = [each for each in events if each.data.get("job_id") == job.job_id]
    if access != CLAUDE_CODE or getattr(job, "runs_on", None) is not None or any(e.kind == KEPT for e in mine):
        return None
    done = (
        run for run in JobJournal(crud).runs(session, job.job_id, len(mine), events=events) if run.outcome != "running"
    )
    run = next((each for each in done if each.outcome in {"done", "partly"}), None)
    if run is None or not _thought_so(crud, session, mine, run.run_id, job):
        return None
    turn = interactive_turn_id(run.run_id)
    reply = next((e for e in reversed(events) if e.kind == "message.replied" and e.key == turn), None)
    if reply is None:
        return None
    try:
        said = crud.read_message(session, reply)
    except (HeinzelError, OSError):
        return None
    binding = said.backend_binding
    return of_reply(binding, said.used) if binding is not None and binding.backend == access else None


def _thought_so(crud: "SessionCrud", session: str, mine: "list[SessionEvent]", run_id: str, job: "HeinzelJob") -> bool:
    """Whether the job had the same simple choice, and no other, when this run of it began."""
    began = next((at for at, each in enumerate(mine) if each.kind == STARTED and each.key == run_id), 0)
    saved = next((each for each in reversed(mine[:began]) if each.kind == SAVED), None)
    if saved is None:  # an entry of its own schedule has no such choice
        return True
    try:
        was = type(job).model_validate(as_read(type(job), crud.read_body(session, saved), saved.data))
    except (HeinzelError, OSError, ValidationError):
        return False
    return (was.thinking, was.runs_on) == (getattr(job, "thinking", None), None)


def pinned(events: "Iterable[SessionEvent]", job: "HeinzelJob", access: str | None) -> JobModel | None:
    """The choice of a job with its version, where it was made before anyone knew that."""
    chosen: JobModel | None = getattr(job, "runs_on", None)
    if chosen is None or chosen.model is None or chosen.access not in {None, access}:
        return chosen
    was = version_of(chosen.model)
    if was.number or (ran := last(events, job, access)) is None or version_of(ran.model).family != was.family:
        return chosen
    return chosen.model_copy(update={"model": ran.model, "title": short(title_of(ran.model))})


def by_then(crud: "SessionCrud", session: str, job: "HeinzelJob", saved: int) -> JobModel | None:
    """The choice in the record `saved` of a job, with the version it had then or in its first run after that."""
    chosen: JobModel | None = getattr(job, "runs_on", None)
    if chosen is None or chosen.model is None or version_of(chosen.model).number:
        return chosen
    kept = [
        e for e in crud.repository.control_read(session).events if e.kind == KEPT and e.data.get("job_id") == job.job_id
    ]
    near = [*[e for e in kept if e.seq < saved][-1:], *[e for e in kept if e.seq > saved][:1]]
    found = (pinned([each], job, chosen.access) for each in near)
    return next((each for each in found if each is not None and each != chosen), chosen)


def _of_it(chosen: JobModel | None, ran: RanOn) -> bool:
    """Whether `ran` is of the family that was chosen."""
    return chosen is not None and version_of(chosen.model or "").family == version_of(ran.model).family


def keep(  # noqa: PLR0913, PLR0917 - the job, and what its run went on
    crud: "SessionCrud", session: str, job: "HeinzelJob", access: str | None, ran: RanOn, run: str
) -> None:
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
            data = {
                "job_id": job.job_id,
                "asked": _asked(job, access),
                "ran": ran.model_dump(mode="json"),
                "run_id": run,
            }
            writer.append(KEPT, data=cast("dict[str, JsonValue]", data))


def another_one(was: RanOn | None, now: RanOn | None, language: str = "") -> str:
    """The sentence for a job nobody chose a model for, when hz's own choice is another one by now; else empty."""
    if was is None or now is None:
        return ""
    one, other = untagged(was.model, now.model), untagged(now.model, was.model)
    # The name of the family alone stands for the version that is not known yet, so it tells of no change.
    same_model = same_version(one, other) or same_version(other, one)
    if same_model and was.effort == now.effort:
        return ""
    before, after = runs_words(was), runs_words(now)
    if was.effort is None and same_model:
        return (
            f"Bisher war für diesen Job kein Aufwand festgelegt. Ab jetzt läuft er mit {after}."
            if language == "German"
            else f"Until now no effort was set for this job. From now on it runs on {after}."
        )
    return (
        f"Dieser Job lief bisher mit {before}. Ab jetzt läuft er mit {after}."
        if language == "German"
        else f"This job ran on {before} until now. From now on it runs on {after}."
    )


__all__ = ["KEPT", "another_one", "before_records", "by_then", "keep", "last", "pinned"]

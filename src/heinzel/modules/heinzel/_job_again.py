"""What hz says when a run begins again because its model is gone, and in which language it speaks of a job (ADR 0256).

Such a run did nothing yet, so its line in the chat has one short sentence and no answer of a turn: the next run, which
begins at once, has the report.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._model_names",
    "heinzel.modules.heinzel._said_language",
]

from typing import TYPE_CHECKING, Final

from heinzel.modules.heinzel._model_names import short, title_of
from heinzel.modules.heinzel._said_language import called, language_of, named

if TYPE_CHECKING:
    from collections.abc import Sequence

    from heinzel.modules.heinzel._job_models import HeinzelJob, JobRun
    from heinzel.modules.heinzel._session_crud import SessionCrud
    from heinzel.modules.heinzel._turn_use import TurnMeter

_ENGLISH: Final = "is not there any more, so this run did nothing; the next model takes over"
_GERMAN: Final = "gibt es nicht mehr, darum hat dieser Lauf nichts getan; das nächste Modell übernimmt"


def language_for(crud: "SessionCrud", session: str, job: "HeinzelJob") -> str:
    """The language of its chat, and where nobody has written there yet, that of the job's own words."""
    return language_of(called(crud, session)) or named(f"{job.title} {job.task}")


def gone_in(meters: "Sequence[TurnMeter]", before: frozenset[str]) -> str:
    """The model a run asked for and heard that there is none, before anything answered; else empty.

    `before`: what was known to be gone when it began. An hz that updated itself may hold a meter without the field.
    """
    if any(meter.used for meter in meters):
        return ""
    return next((gone for each in meters if (gone := getattr(each, "gone", None)) and gone not in before), "")


def again_words(model: str, language: str) -> str:
    """Why the run ends here; it stays true where its job was paused before the next one could begin."""
    return f"{short(title_of(model))} {_GERMAN if language == 'German' else _ENGLISH}"


def begins_again(run: "JobRun") -> bool:
    """Whether this run ended because its model was gone, and another one was to begin in its place."""
    return run.outcome == "skipped" and run.reason.endswith((_ENGLISH, _GERMAN))


__all__ = ["again_words", "begins_again", "gone_in", "language_for"]

"""What a run of a job was handed on its way: each mail, entry, issue and document once, in its order (ADR 0194).

It is kept with the run's report and as private as that, so that the Heinzel can find the thing itself again. A subject
is a stranger's words: whoever shows it shows it as plain text, and only where the report may be shown.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = ["heinzel.modules.heinzel._job_looked_models", "heinzel.modules.heinzel._job_models"]

from collections.abc import Iterable
from typing import TYPE_CHECKING, Any, Final

from heinzel.modules.heinzel._job_looked_models import LookedAt
from heinzel.modules.heinzel._job_models import JobRun
from heinzel.spec._looked_at import Thing
from heinzel.spec._private_data import DataKind

if TYPE_CHECKING:
    from heinzel.modules.heinzel._job_tools import JobTools

MOST: Final = 100
"""So many are kept; the rest is counted."""


class Looked:
    """The things of one run."""

    def __init__(self) -> None:
        """Nothing was read yet."""
        self._heard: dict[tuple[object, ...], LookedAt] = {}
        self._unheard = set[tuple[object, ...]]()

    def note(self, kind: DataKind, things: Iterable[tuple[Thing, bool]]) -> None:
        """Keep each of `things`, which says whether the AI heard of it before the answer was cut."""
        for thing, heard in things:
            key = (kind, thing.place, thing.id or (thing.subject, thing.at))
            if heard:
                self._heard.setdefault(
                    key, LookedAt(kind=kind, place=thing.place, id=thing.id, subject=thing.subject, at=thing.at)
                )
            else:
                self._unheard.add(key)

    def kept(self) -> dict[str, Any]:
        """The fields of the run."""
        found = list(self._heard.values())
        missing = len(self._unheard - self._heard.keys())
        return {"looked_at": found[:MOST], "looked_at_more": max(0, len(found) - MOST) + missing}


def looked_at_by(tools: "JobTools | None") -> dict[str, Any]:
    """What a run with these `tools` was handed; nothing when it ended before it had any."""
    looked = Looked() if tools is None else getattr(tools.unread, "looked", None)
    return looked.kept() if looked is not None else {}


def without_things(run: JobRun) -> JobRun:
    """The run for a list of runs, where nobody looks for one mail."""
    return run.model_copy(update={"looked_at": None})


__all__ = ["MOST", "Looked", "looked_at_by", "without_things"]

"""An entry of a Heinzel's own schedule in the list of changes, and how Undo writes it back (ADR 0206).

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._job_model",
    "heinzel.modules.heinzel._own_journal",
    "heinzel.modules.heinzel._own_models",
    "heinzel.modules.heinzel._own_runs_on",
    "heinzel.modules.heinzel._own_times",
]

from collections.abc import Mapping
from typing import TYPE_CHECKING, Any, Final

from heinzel.modules.heinzel._job_model import in_words
from heinzel.modules.heinzel._own_journal import OwnJournal
from heinzel.modules.heinzel._own_models import OwnEntry, OwnWhen
from heinzel.modules.heinzel._own_records import OWN_DROPPED, OWN_SAVED
from heinzel.modules.heinzel._own_runs_on import with_its_model
from heinzel.modules.heinzel._own_times import CAUGHT_UP, GRACE, in_plain_words, pause_of, sound_of, when_of, where_of

if TYPE_CHECKING:
    from collections.abc import Callable
    from datetime import datetime

    from pydantic import JsonValue

    from heinzel import SessionWriter
    from heinzel.modules.heinzel._job_model import JobModel
    from heinzel.modules.heinzel._job_models import HeinzelJob
    from heinzel.modules.heinzel._session_crud import SessionCrud

OWN_KINDS: Final = frozenset({OWN_SAVED, OWN_DROPPED})


def already_over(when: object, at: "datetime") -> bool:
    """Whether the end had passed at the press of Undo, including the time allowed for a late run."""
    if not isinstance(when, OwnWhen):
        return False
    if when.once is not None:
        return at > when.once + CAUGHT_UP
    return when.until is not None and at > when.until + GRACE


def words_of_entry(
    body: object,
    tells: Mapping[str, str],
    beside: Mapping[str, Any],
    known: "Callable[[HeinzelJob], JobModel | None]",
) -> dict[str, tuple[Any, str]]:
    """Each thing that can be different about an entry: as it is kept, and in words.

    `known`: the choice of a job with the version that came out since.
    """
    entry = with_its_model(body, beside)
    return {
        "title": (entry.what, in_plain_words(entry.what)),
        "task": (entry.prompt, in_plain_words(entry.prompt)),
        "when": (entry.when, when_of(entry.when)),
        "tell": (
            (entry.tell, entry.where, entry.with_sound),
            f"{tells[entry.tell]}{where_of(entry)}{sound_of(entry)}",
        ),
        "skill": (entry.skill, in_plain_words(entry.skill) if entry.skill else ""),
        "runs_on": (entry.runs_on, in_words(known(entry.as_job))),
        "state": (entry.pause or False, pause_of(entry.pause)),
    }


def write_back(  # noqa: PLR0913, PLR0917 - where, which entry, and what it is again
    crud: "SessionCrud",
    writer: "SessionWriter",
    session: str,
    entry_id: str,
    old: Mapping[Any, Any] | None,
    marks: "dict[str, JsonValue]",
) -> None:
    """Write an entry with its old words, or take it out when there was none.

    Its person pressed for it, so it counts as set while they watched. It stays marked as written after a read unless
    these very words stood there once without the mark.

    Raises:
        HeinzelError: If it does not fit beside what stands by now.
    """
    if old is None:
        writer.append(OWN_DROPPED, data={"entry_id": entry_id, **marks})
        return
    journal = OwnJournal(crud)
    records = crud.repository.control_read(session).events
    saved = [each for each in records if each.kind == OWN_SAVED and each.data.get("entry_id") == entry_id]
    stood = [each for event in saved if (each := journal.read(session, event)) is not None]
    words, (tell, where, with_sound) = (old["title"], old["task"]), old["tell"]
    clean = any((each.what, each.prompt) == words and not each.after_reading for each in stood)
    entry = OwnEntry(
        entry_id=entry_id,
        what=old["title"],
        prompt=old["task"],
        when=old["when"],
        tell=tell,
        where=where,
        with_sound=with_sound,
        skill=old.get("skill"),
        runs_on=old.get("runs_on"),
        ends_when=stood[-1].ends_when if stood else None,
        pause=old["state"] or None,
        after_reading=not clean,
    )
    journal.write_entry(writer, session, entry, marks)


__all__ = ["OWN_KINDS", "already_over", "words_of_entry", "write_back"]

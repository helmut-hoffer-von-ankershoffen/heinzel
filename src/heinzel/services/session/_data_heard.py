"""What one read of the person's data could not read, for a turn that must say so itself (ADR 0194).

A Heinzel's run ends in a report nobody watched it write. That a calendar or the mail could not be read must stand
there also when the model forgets it, so hz keeps it apart from the answer: a read that failed, and what an answer says
of itself in `problem`, `warnings`, `sources_note`, `left_out` and `since`. Only rights with `note_answer` hear of it.

What a page, a plugin or an MCP server answered is noted too (`note_stranger`, ADR 0197): it may be a stranger's words.

A file of its own, which no published hz has loaded (ADR 0180).
"""

from collections.abc import Iterable, Iterator, Sequence
from datetime import datetime
from typing import Final, cast

from heinzel.spec._private_data import DataKind

_SAYS: Final = ("problem", "warnings", "sources_note")
"""The fields in which an answer says what is missing from it: a text, or a list of texts."""


def _missing(result: object) -> Iterator[str]:
    for field in _SAYS:
        said = getattr(result, field, None)
        if isinstance(said, str):
            yield said
        elif isinstance(said, list | tuple):
            yield from (each for each in cast("Sequence[object]", said) if isinstance(each, str))
    left_out = getattr(result, "left_out", None)
    if isinstance(left_out, int) and left_out > 0:
        yield f"{left_out} more had no room in the list."


def _mails(result: object) -> list[str]:
    """The signs hz gave the mails that an answer shows, one or a list."""
    shown = (result, *cast("Sequence[object]", getattr(result, "mails", None) or ()))
    signs = (getattr(each, "mail", None) for each in shown)
    return [sign for sign in signs if isinstance(sign, str) and sign]


def note_answer(rights: object, call: str, kinds: Iterable[DataKind], result: object, *, cut: bool = False) -> None:
    """Tell `rights` that `call` was answered, and what is missing from the answer.

    `cut`: it was longer than an answer to an AI may be, so its end is missing.
    """
    if (note := getattr(rights, "note_answer", None)) is not None:
        missing = [*_missing(result), *(["The answer was too long, so its end was left out."] if cut else [])]
        since = getattr(result, "since", None)
        since = since if isinstance(since, datetime) else None
        note(call, tuple(kinds), missing, got=not getattr(result, "problem", None), since=since)
    if (listed := getattr(rights, "note_mails", None)) is not None:
        listed(_mails(result))


def note_stranger(rights: object, where: str) -> None:
    """Tell `rights` that the turn heard words from outside hz; rights older than this note hear nothing."""
    if (note := getattr(rights, "note_stranger", None)) is not None:
        note(where)


def note_place(rights: object, place: str) -> None:
    """Tell `rights` that a place answered with what may be the person's own; rights that know no places keep all in."""
    if (note := getattr(rights, "note_place", None)) is not None:
        note(place)
    elif (read := getattr(rights, "note_read", None)) is not None:
        read("place")


def note_failure(rights: object, call: str, kinds: Iterable[DataKind], why: str) -> None:
    """Tell `rights` that `call` read nothing, and why."""
    if (note := getattr(rights, "note_answer", None)) is not None:
        note(call, tuple(kinds), [why], got=False)

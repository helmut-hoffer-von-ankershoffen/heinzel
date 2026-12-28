"""What an answer of hz's own readers names: each mail, entry, issue or document, without a word of its text (ADR 0194).

A Heinzel that worked by itself can be asked weeks later where it had something from. The answer to an AI leaves out
what an AI has no use for, such as a mail's id, so a reader keeps that beside the line (`known_as`).

A file of its own, which no published hz has loaded (ADR 0180).
"""

import contextlib
import json
from dataclasses import dataclass
from datetime import datetime
from typing import Final, cast

from pydantic import BaseModel

from heinzel.spec._text import clean_text, redact_emails

ID: Final = "_id_there"
"""The private attribute that keeps the service's own id of a line."""
_SUBJECTS: Final = ("subject", "title")
_TIMES: Final = ("start", "received_at", "updated_at")
_IDS: Final = (ID, "id", "key", "ref")
_PLACES: Final = ("calendar", "project", "source")
_LONGEST: Final = 200
_AN_ID: Final = 1024


@dataclass(frozen=True, slots=True)
class Thing:
    """One of them."""

    id: str
    """The service's own id; empty when the reader does not say it."""
    place: str
    """The calendar, the project or the connector it stands in; empty when there is only one."""
    subject: str
    at: datetime | None
    """When it begins, came or was changed last."""


def known_as(line: BaseModel, there: str) -> None:
    """Keep the service's own id of `line` beside it; an older class, still in memory, has no place for it."""
    with contextlib.suppress(AttributeError, ValueError):
        setattr(line, ID, there)


def _first(value: BaseModel, names: tuple[str, ...]) -> object:
    """The first that says something as words, a number or a time; a line may hold a model or a list there."""
    said = (getattr(value, name, None) for name in names)
    return next((found for found in said if isinstance(found, str | int | datetime) and found != ""), None)


def _named(value: BaseModel) -> str:
    return str(_first(value, _SUBJECTS) or "")


def _subject(value: BaseModel) -> str:
    """Its name in one line, without an address of a person."""
    return " ".join(redact_emails(clean_text(_named(value))).split())


def _thing(value: object) -> Thing | None:
    """`value` as a thing; None when it has no name, or nothing by which to find it again, as a list of calendars."""
    if not isinstance(value, BaseModel) or not any(name in type(value).model_fields for name in _SUBJECTS):
        return None
    at = _first(value, _TIMES)
    if not isinstance(at, datetime) and _first(value, ("key", "ref")) is None:
        return None
    subject = _subject(value)
    place = " ".join(clean_text(str(_first(value, _PLACES) or "")).split())
    return Thing(
        id=str(_first(value, _IDS) or "")[:_AN_ID],
        place=place[:_LONGEST],
        subject=subject if len(subject) <= _LONGEST else f"{subject[: _LONGEST - 1].rstrip()}…",
        at=at if isinstance(at, datetime) else None,
    )


def things_in(result: object, heard: str | None = None) -> list[tuple[Thing, bool]]:
    """Each thing `result` names, and whether it was heard: `heard` is what is left of an answer that was cut."""
    values: list[object] = [result]
    if isinstance(result, BaseModel):
        for name in type(result).model_fields:
            value: object = getattr(result, name, None)
            values += cast("list[object]", value) if isinstance(value, list) else [value]
    named = [(cast("BaseModel", value), thing) for value in values if (thing := _thing(value)) is not None]
    return [(thing, heard is None or _stands_in(heard, _named(value), _subject(value))) for value, thing in named]


def _stands_in(heard: str, *names: str) -> bool:
    """Whether one of `names` is still there; a thing without a name can't be told, so it is only counted."""
    return any(name and json.dumps(name, ensure_ascii=way) in heard for name in names for way in (False, True))

"""What hz said beside a question stays with that question, letter for letter (ADR 0203, 0221, 0229).

An AI finds a talk in its cache only when everything before the new question is as it was. So a line about the mood or
the surroundings is kept with the question it went out with, and every later turn sends it again unchanged. A new one
stands behind the newest question alone, and only when something is different. The newest such line counts.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._session_bodies",
    "heinzel.modules.heinzel._turn_talk",
]

import contextlib
import re
from collections.abc import Iterable, Sequence
from datetime import datetime
from typing import TYPE_CHECKING, Any, Final, cast

from heinzel import HeinzelError, SessionEvent
from heinzel.modules.heinzel._session_bodies import immutable_body
from heinzel.modules.heinzel._turn_talk import moment_said

if TYPE_CHECKING:
    from pydantic import JsonValue

    from heinzel.modules.heinzel._session_crud import SessionCrud

KIND: Final = "message.beside"
"""The step in the record; the lines are in a body beside it, like the message's own words."""
BESIDE: Final = "beside"
"""Where an entry of the talk carries its lines, until the talk is written out (`apart`)."""

_STAMP: Final = re.compile(r"^\[[^\]]{1,40}\] ")


def beside_key(message: str) -> str:
    """The key of the step that keeps the lines of this message."""
    return f"beside-{message}"


def keep_beside(crud: "SessionCrud", session: str, message: str, lines: Sequence[str]) -> None:
    """Keep what goes out with the message of this key; what had gone out before a restart stays."""
    with crud.repository.control_writer(session) as writer:
        if any(event.key == beside_key(message) for event in crud.repository.control_read(session).events):
            return
        body = immutable_body(writer, BESIDE, cast("JsonValue", list(lines)), control=True)
        writer.append(KIND, key=beside_key(message), data=body.model_dump(mode="json"))


def kept_beside(
    crud: "SessionCrud", session: str, events: Iterable[SessionEvent], message: str | None
) -> dict[str, list[str]]:
    """What went out with this message, for its entry in the talk; nothing when nothing did, or it is no longer kept."""
    if message is None or (kept := next((e for e in events if e.key == beside_key(message)), None)) is None:
        return {}
    lines = lines_of(crud, session, kept)
    return {BESIDE: lines} if lines else {}


def lines_of(crud: "SessionCrud", session: str, kept: SessionEvent) -> list[str]:
    """The lines of one such step; none when they are no longer kept."""
    with contextlib.suppress(HeinzelError, OSError):
        if isinstance(lines := crud.read_body(session, kept), list):
            return [str(each) for each in lines]
    return []


def with_time(line: str, now: datetime) -> str:
    """The line with the time it was true at, for it stays in the talk and must never be taken for the present."""
    return f"[{moment_said(now)}] {line}"


def told_before(entries: Iterable[dict[str, Any]], begins: str) -> list[str]:
    """The lines that begin so and still stand in the talk, the oldest first, without their times."""
    lines = (_STAMP.sub("", line) for each in entries for line in each.get(BESIDE, ()))
    return [line for line in lines if line.startswith(begins)]


def as_said(lines: Iterable[str]) -> list[dict[str, str]]:
    """The lines as hz says them."""
    return [{"role": "system", "text": line} for line in lines]


def apart(entries: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    """The talk written out: each message, and behind it what hz said with it."""
    said = list[dict[str, Any]]()
    for each in entries:
        said += [{name: value for name, value in each.items() if name != BESIDE}, *as_said(each.get(BESIDE, ()))]
    return said

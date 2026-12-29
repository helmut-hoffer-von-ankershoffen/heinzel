"""What hz last read for the pages of Heinzels, and what it has said of it (ADR 0238).

A value comes every hour, so it stands in a file of its own beside the journal, which is read whole at each look. The
file is hz's memory, not a record: without it everything is read anew at the next time. What was made, agreed and
taken back stands in the journal alone.

A file of its own, which no published hz has loaded (ADR 0180).
"""

import contextlib
import os
import secrets
from collections.abc import Callable, Collection
from datetime import UTC, datetime
from pathlib import Path
from typing import Final

from pydantic import AwareDatetime, Field, ValidationError

from heinzel.modules.heinzel._artifact_models import Held
from heinzel.spec._model import BaseModel

_FOLDER: Final = ("heinzel", "pages")


class Remembered(Held):
    """One value, and what hz has to know of it."""

    digest: str = Field(default="", description="Of which call it is.")
    whole: bool = Field(default=True, description="False while the answer says that something is still missing.")
    looked: AwareDatetime | None = Field(default=None, description="When hz looked last, also when it failed.")
    private: bool = Field(default=False, description="Whether it is the person's own data.")
    foreign: bool = Field(default=False, description="Whether somebody else's words may stand in it.")
    failures: int = Field(default=0, ge=0, description="How many looks failed one after another.")
    failed_since: AwareDatetime | None = Field(default=None, description="When the first of them was.")


class Memory(BaseModel):
    """What hz knows of one page."""

    slot: AwareDatetime | None = Field(default=None, description="The last time that was taken, by one process.")
    values: dict[str, Remembered] = Field(default_factory=dict[str, Remembered])
    spoken: dict[str, str] = Field(default_factory=dict[str, str], description="Of each number: what was said last.")
    timed: list[str] = Field(default_factory=list[str], description="Rules of an older hz whose time is right.")


def _path(state_dir: Path, artifact_id: str) -> Path:
    return state_dir.joinpath(*_FOLDER, f"{artifact_id}.json")


def recall(state_dir: Path, artifact_id: str) -> Memory:
    """What hz knows of this page; nothing when the file isn't there or is damaged."""
    try:
        return Memory.model_validate_json(_path(state_dir, artifact_id).read_text(encoding="utf-8"))
    except (OSError, ValidationError, ValueError):
        return Memory()


def remember(state_dir: Path, artifact_id: str, memory: Memory) -> None:
    """Keep it, readable for this account alone. Whoever calls holds the journal of the Heinzel open for writing."""
    path = _path(state_dir, artifact_id)
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    beside = path.with_name(f".{path.name}-{secrets.token_hex(4)}")
    try:
        opened = os.open(beside, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
        with os.fdopen(opened, "w", encoding="utf-8") as out:
            out.write(memory.model_dump_json())
        beside.replace(path)
    finally:
        with contextlib.suppress(OSError):
            beside.unlink()


def forget(state_dir: Path, there: Collection[str], before: datetime) -> None:
    """Take away the values of pages that are gone since long; Undo of a younger one still finds them."""
    with contextlib.suppress(OSError):
        for each in state_dir.joinpath(*_FOLDER).glob("*.json"):
            if each.stem not in there and datetime.fromtimestamp(each.stat().st_mtime, UTC) < before:
                each.unlink()


def keep_only(state_dir: Path, there: Callable[[], Collection[str]]) -> None:
    """Take away the values of all other pages now, also half-written ones: a Heinzel was deleted for good.

    `there` is asked after the files were listed, so the value of a page that was made meanwhile stays.

    Raises:
        OSError: If one can't be removed now.
    """
    folder = state_dir.joinpath(*_FOLDER)
    if not folder.is_dir():
        return
    found = [each for each in folder.iterdir() if ".json" in each.name]
    pages = there() if found else ()
    for each in found:
        if each.name.lstrip(".").partition(".json")[0] not in pages:
            each.unlink(missing_ok=True)


def failed(before: Remembered | None, digest: str, why: str, now: datetime) -> Remembered:
    """The value after a look that brought nothing: its last rows stay, with their time."""
    if before is None or before.digest != digest:
        before = Remembered(digest=digest)
    return before.model_copy(
        update={
            "state": "failed",
            "looked": now,
            "failed_why": why,
            "failures": before.failures + 1,
            "failed_since": before.failed_since or now,
        }
    )


__all__ = ["Memory", "Remembered", "failed", "forget", "keep_only", "recall", "remember"]

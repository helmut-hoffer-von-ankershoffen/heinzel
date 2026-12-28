"""What a card on a device remembers of its buttons: numbers and ticks, and nothing else (ADR 0249).

One folder for each Heinzel, one file for each card: no version, nothing to undo, and no word of anybody. Whoever writes
holds the journal of the Heinzel open, so two presses at once both count, and nobody writes for one that was deleted.

A file of its own, which no published hz has loaded (ADR 0180).
"""

import contextlib
import os
import re
import secrets
import shutil
from collections.abc import Collection, Mapping
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Final

from pydantic import AwareDatetime, Field, ValidationError

from heinzel import HeinzelError
from heinzel.modules.heinzel._native_fill import Press, Remembered, pressed
from heinzel.modules.heinzel._native_models import Memory
from heinzel.spec._model import BaseModel

_FOLDER: Final = ("heinzel", "cards")
MAX_PRESSES: Final = 60
"""So many presses of one card count in a minute at most."""
_KNOWN: Final = 400
"""So many presses hz knows again."""
_MINUTE: Final = timedelta(minutes=1)
_LARGEST: Final = 262_144
_NAME: Final = re.compile(r"[A-Za-z0-9_-]{1,80}")


class Cell(BaseModel):
    """One number, or the rows that are ticked off."""

    value: float | list[str] = 0
    day: date | None = Field(default=None, description="The day it was last changed.")
    at: AwareDatetime | None = Field(default=None, description="When a button last changed it.")


class Pressed(BaseModel):
    """One press that counted."""

    press: str
    key: str
    at: AwareDatetime


class CardMemory(BaseModel):
    """What hz knows of one card."""

    cells: dict[str, Cell] = Field(default_factory=dict[str, Cell])
    presses: list[Pressed] = Field(default_factory=list[Pressed])
    looked: AwareDatetime | None = Field(default=None, description="When a button last made hz read again.")


def _path(state_dir: Path, session: str, artifact_id: str) -> Path:
    return state_dir.joinpath(*_FOLDER, session, f"{artifact_id}.json")


def seen_file(state_dir: Path, session: str, artifact_id: str) -> Path:
    """The empty file whose time says when a device last asked for this card."""
    return _path(state_dir, session, artifact_id).with_suffix(".seen")


def remembered(state_dir: Path, session: str, artifact_id: str) -> CardMemory:
    """What this card remembers; nothing when the file isn't there or is damaged."""
    try:
        return CardMemory.model_validate_json(_path(state_dir, session, artifact_id).read_text(encoding="utf-8"))
    except (OSError, ValidationError, ValueError):
        return CardMemory()


def keep_memory(state_dir: Path, session: str, artifact_id: str, memory: CardMemory) -> None:
    """Keep it, readable for this account alone. Whoever calls holds the journal of the Heinzel open for writing."""
    path = _path(state_dir, session, artifact_id)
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


def forget_cards(state_dir: Path, there: Collection[str], before: datetime) -> None:
    """Take away what cards remember that are gone since long; Undo of a younger one still finds it."""
    with contextlib.suppress(OSError):
        for each in state_dir.joinpath(*_FOLDER).glob("*/*.*"):
            if each.stem not in there and datetime.fromtimestamp(each.stat().st_mtime, UTC) < before:
                each.unlink()


def kept_of(state_dir: Path, session: str, artifact_id: str) -> bytes | None:
    """What stands there, for the move to another Mac; None when this card remembers nothing.

    Raises:
        HeinzelError: If it is there and can't be read.
    """
    try:
        raw = _path(state_dir, session, artifact_id).read_bytes()
        CardMemory.model_validate_json(raw)
    except FileNotFoundError:
        return None
    except (OSError, ValueError):
        msg = f"What the buttons of {artifact_id} counted can't be read"
        raise HeinzelError(msg) from None
    return raw


def put_back(state_dir: Path, session: str, artifact_id: str, raw: bytes) -> None:
    """Keep what came with a move, checked like the words of a stranger.

    Raises:
        HeinzelError: If it is no memory of a card, or can't be written.
    """
    msg = "What came for the buttons of a widget is not right"
    if len(raw) > _LARGEST or not all(_NAME.fullmatch(each) for each in (session, artifact_id)):
        raise HeinzelError(msg)
    try:
        keep_memory(state_dir, session, artifact_id, CardMemory.model_validate_json(raw))
    except (OSError, ValueError):
        raise HeinzelError(msg) from None


def forget_all(state_dir: Path, session: str) -> None:
    """Take away what every card of a deleted Heinzel remembers, also what a crash left; again is harmless.

    Raises:
        OSError: If something of it stays.
    """
    with contextlib.suppress(FileNotFoundError):
        shutil.rmtree(state_dir.joinpath(*_FOLDER, session))


def _over(cell: Cell, said: Memory, now: datetime) -> bool:
    """Whether the day or the week this number belongs to is over."""
    if said.anew == "never" or cell.day is None:
        return False
    today = now.astimezone().date()
    if said.anew == "day":
        return cell.day < today
    return cell.day.isocalendar()[:2] < today.isocalendar()[:2]


def cells_at(memory: CardMemory, said: Mapping[str, Memory], now: datetime) -> dict[str, Remembered]:
    """What the card shows of its memory at this moment, inside the bounds its design has by now."""
    found = dict[str, Remembered]()
    for name, each in said.items():
        cell = memory.cells.get(name)
        if cell is None or _over(cell, each, now):
            continue
        value = cell.value
        found[name] = value if isinstance(value, list) else min(max(value, each.low), each.high)
    return found


def anew_at(memory: CardMemory, said: Mapping[str, Memory], now: datetime) -> datetime | None:
    """The next midnight at which a number begins again; None when none does."""
    if not any(each.anew != "never" and name in cells_at(memory, said, now) for name, each in said.items()):
        return None
    here = now.astimezone()
    return (here.replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=1, hours=1)).replace(hour=0)


def is_new(memory: CardMemory, press: str) -> Pressed | None:
    """The press that counted already under this id."""
    return next((each for each in memory.presses if each.press == press), None)


def is_too_often(memory: CardMemory, now: datetime) -> bool:
    """Whether this card was pressed as often in the last minute as counts."""
    return sum(now - each.at < _MINUTE for each in memory.presses) >= MAX_PRESSES


def after_press(  # noqa: PLR0913 - the memory before, the button, and which press it is
    memory: CardMemory, said: Mapping[str, Memory], press: Press, name: str, now: datetime, *, looks: bool = False
) -> CardMemory:
    """The memory after one press that counts; `name`: its id, `looks`: whether hz reads again for it."""
    presses = [*memory.presses, Pressed(press=name, key=press.key, at=now)][-_KNOWN:]
    if press.do == "look":
        return memory.model_copy(update={"presses": presses, "looked": now if looks else memory.looked})
    held = cells_at(memory, said, now).get(press.to, said[press.to].start)
    value = pressed(press, held, lambda low, high: low + secrets.randbelow(high - low + 1))
    cell = Cell(value=value, day=now.astimezone().date(), at=now)
    return memory.model_copy(update={"cells": memory.cells | {press.to: cell}, "presses": presses})


def said_of(memory: CardMemory, said: Mapping[str, Memory], now: datetime | None = None) -> str:
    """The numbers of a card for its Heinzel, as data."""
    now, parts = now or datetime.now(UTC), list[str]()
    for name, value in cells_at(memory, said, now).items():
        at = memory.cells[name].at
        when = f", last pressed {at.astimezone():%a %H:%M}" if at else ""
        parts.append(f"{name}: {len(value)} ticked{when}" if isinstance(value, list) else f"{name}: {value:g}{when}")
    return "; ".join(parts)


__all__ = [
    "CardMemory",
    "after_press",
    "anew_at",
    "cells_at",
    "forget_all",
    "forget_cards",
    "is_new",
    "is_too_often",
    "keep_memory",
    "kept_of",
    "put_back",
    "remembered",
    "said_of",
    "seen_file",
]

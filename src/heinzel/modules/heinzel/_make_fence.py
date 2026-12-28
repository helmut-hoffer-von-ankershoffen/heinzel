"""Has pictures and files made by a process of its own, behind the fence of `_thing_fence` (ADR 0236).

It is the same fence as for files from outside: no network, no folder of the person, nothing it could write to. What it
gives back is held to a size and to its form. Of a picture hz takes only the parts that draw it, so no note goes along.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel",
]

import base64
import binascii
import json
from collections.abc import Sequence
from dataclasses import asdict
from pathlib import Path
from typing import Any, Final, Literal, NamedTuple

from pydantic import Field, ValidationError

from heinzel.modules.heinzel import _making
from heinzel.modules.heinzel._make_words import Part
from heinzel.modules.heinzel._thing_fence import (
    KINDS,
    Opens,
    UnreadableError,
    can_open,
    plain_jpeg,
    plain_png,
    turn_to_open,
)
from heinzel.modules.heinzel._thing_fence import command as fenced
from heinzel.services.core._bounded_process import run_bounded_process
from heinzel.spec._model import BaseModel

SECONDS: Final = 60.0
MOST_ANSWER: Final = 80 * 1024 * 1024
_WRONG: Final = {
    "locked": "it is locked with a password",
    "too-large": "it has too many pixels",
    "other-kind": "it is not what its first bytes say",
    "too-long": "it has too many pages",
    "crop-empty": "nothing of the picture is in that `box`",
}


class Drawn(NamedTuple):
    """A picture hz worked on."""

    raw: bytes
    small: bytes
    """The same small, as a JPEG, to look at."""
    width: int
    height: int
    before: tuple[int, int]
    said: list[str]
    """What hz found out itself on the way."""


class _Said(BaseModel):
    problem: str = ""
    file: str = ""
    small: str = ""
    before: tuple[int, int] = (0, 0)
    said: list[str] = Field(default=[], max_length=40)
    pages: int = 0


def work_on(
    files: Sequence[tuple[bytes, Opens]],
    steps: list[dict[str, Any]],
    form: Literal["jpeg", "png"],
    *,
    seen: int,
    edge: int,
) -> Drawn:
    """Do `steps` with the first of these pictures; the others may be put beside it.

    `seen`: the longer side of the picture in which the places of the steps are. `edge`: that of the small one.

    Raises:
        UnreadableError: If one can't be opened, or a step can't be done.
    """
    asked: dict[str, Any] = {
        "steps": steps,
        "form": form,
        "seen": seen,
        "edge": edge,
        "kinds": [[KINDS[kind]] for _, kind in files],
    }
    said = _ask(asked, [raw for raw, _ in files])
    try:
        raw, width, height = (plain_png if form == "png" else plain_jpeg)(base64.b64decode(said.file, validate=True))
        small, _, _ = plain_jpeg(base64.b64decode(said.small, validate=True))
    except (binascii.Error, ValueError):
        raise UnreadableError(_broken()) from None
    return Drawn(raw, small, width, height, said.before, said.said)


def pdf_file(parts: Sequence[Part]) -> tuple[bytes, int]:
    """A PDF of A4 pages with these parts of a text, and how many pages it has.

    Raises:
        UnreadableError: If it can't be made.
    """
    said = _ask({"parts": [asdict(part) for part in parts]}, [])
    try:
        raw = base64.b64decode(said.file, validate=True)
    except (binascii.Error, ValueError):
        raw = b""
    if not raw.startswith(b"%PDF-"):
        raise UnreadableError(_broken())
    return raw, said.pages


def drawing(svg: str, size: tuple[float, float], edge: int) -> bytes:
    """A drawing as a PNG with `edge` pixels on its longer side.

    Raises:
        UnreadableError: If it can't be drawn.
    """
    said = _ask({"svg": svg, "wide": size[0], "high": size[1], "edge": edge}, [])
    try:
        return plain_png(base64.b64decode(said.file, validate=True))[0]
    except (binascii.Error, ValueError):
        raise UnreadableError(_broken()) from None


def _broken() -> str:
    return "it is broken, or made in a way hz doesn't know"


def _ask(asked: dict[str, Any], files: Sequence[bytes]) -> _Said:
    if not can_open():
        msg = "hz works on pictures and documents only on a Mac so far"
        raise UnreadableError(msg)
    whole = json.dumps(asked | {"files": [base64.b64encode(each).decode("ascii") for each in files]})
    with turn_to_open:
        done = run_bounded_process(
            fenced(Path(_making.__file__).with_name("start.py")),
            input=whole,
            cwd=Path("/"),
            env={"LANG": "C.UTF-8", "PYTHONIOENCODING": "utf-8"},
            timeout=SECONDS,
            limit=MOST_ANSWER,
        )
    if done.timed_out:
        msg = "it took too long"
        raise UnreadableError(msg)
    if done.returncode != 0 or done.truncated:
        raise UnreadableError(_broken())
    try:
        said = _Said.model_validate_json(done.stdout)
    except ValidationError:
        raise UnreadableError(_broken()) from None
    if said.problem == "outside":
        msg = f"a place lies outside: the picture you saw is {said.before[0]} wide and {said.before[1]} high"
        raise UnreadableError(msg)
    if said.problem:
        raise UnreadableError(_WRONG.get(said.problem, _broken()))
    return said


__all__ = ["Drawn", "drawing", "pdf_file", "work_on"]

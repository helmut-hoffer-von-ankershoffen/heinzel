"""What a Heinzel may say with each tool of the notes (ADR 0218).

A file of its own, which no published hz has loaded (ADR 0180).
"""

from typing import Literal

from pydantic import ConfigDict, Field

from heinzel.modules.heinzel._note_models import MAX_TAGS
from heinzel.spec._model import BaseModel


class _Said(BaseModel):
    model_config = ConfigDict(extra="forbid")


class AskedPlace(_Said):
    """A place in a text, and what shall stand there."""

    replace: str = Field(min_length=1, max_length=10_000)
    by: str = Field(max_length=40_000)


class AskedWrite(_Said):
    """What `note_write` takes."""

    note: str = Field(default="", max_length=200)
    title: str = Field(default="", max_length=300)
    text: str | None = None
    add: str = ""
    changes: list[AskedPlace] = Field(default_factory=list[AskedPlace], max_length=20)
    tags: list[str] | None = Field(default=None, max_length=MAX_TAGS)
    source: str = Field(default="", max_length=500)
    undo: bool = False
    another: bool = False
    your_person_said: str = Field(default="", max_length=1_000)


class AskedRead(_Said):
    """What `note_read` takes."""

    note: str = Field(min_length=1, max_length=200)
    part: int = Field(default=1, ge=1)


class AskedSearch(_Said):
    """What `note_search` takes."""

    words: str = Field(default="", max_length=400)
    tag: str = Field(default="", max_length=60)
    near: str = Field(default="", max_length=200)
    steps: int = Field(default=1, ge=1, le=2)
    page: int = Field(default=1, ge=1)
    trash: bool = False


class AskedDelete(_Said):
    """What `note_delete` takes."""

    note: str = Field(min_length=1, max_length=200)


class AskedJoin(_Said):
    """What `tag_join` takes."""

    old: str = Field(min_length=1, max_length=60)
    new: str = Field(default="", max_length=60)
    undo: bool = False


class AskedFollow(_Said):
    """What `tag_follow` takes."""

    tag: str = Field(min_length=1, max_length=60)
    stop: bool = False
    at_once: bool | None = None
    tell: Literal["collected", "at once", "alert"] | None = None
    with_sound: bool | None = None
    who: list[str] = Field(default_factory=list[str], max_length=40)


class AskedNothing(_Said):
    """What a tool without words takes."""


__all__ = ["AskedDelete", "AskedFollow", "AskedJoin", "AskedNothing", "AskedRead", "AskedSearch", "AskedWrite"]

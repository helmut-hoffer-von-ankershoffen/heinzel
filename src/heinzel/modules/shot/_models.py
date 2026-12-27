"""What `hz shot` is asked for and what it answers."""

from dataclasses import dataclass
from pathlib import Path

from pydantic import Field

from heinzel.spec._model import BaseModel

PHONE = 600
"""A narrower page is shown as on a phone: with a finger, not a mouse."""


@dataclass(frozen=True, slots=True)
class Look:
    """How the page is looked at."""

    width: int = 1280
    height: int | None = None
    """None for the whole page."""
    dark: bool = False
    language: str = "en"
    pane: str | None = None
    """The footer pane that is open, as `module:view`."""

    @property
    def phone(self) -> bool:
        """Whether a finger points at the page, not a mouse."""
        return self.width < PHONE


@dataclass(frozen=True, slots=True)
class Taken:
    """A picture and what there is to say about it."""

    png: bytes
    height: int
    scale: int
    notes: tuple[str, ...] = ()


class Shot(BaseModel):
    """The picture of a page."""

    file: Path = Field(description="Where the picture is; only you can read the file.")
    page: str = Field(description="The page's path inside hz.")
    width: int = Field(description="The page's width in points.")
    height: int = Field(description="Its height in points: the whole page unless one was given.")
    scale: int = Field(description="Pixels of the picture per point.")
    dark: bool = Field(description="Whether the page was dark.")
    notes: list[str] = Field(
        default_factory=list[str],
        description="What may differ from the page you see: a request to change something that was refused, a page "
        "still loading, a page too long for one picture.",
    )

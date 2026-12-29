"""A picture from the web as an answer shows it (ADR 0257). Records only, no effects.

A file of its own, which no published hz has loaded (ADR 0180).
"""

from typing import Final

from pydantic import Field

from heinzel.spec._model import BaseModel
from heinzel.spec._outside_files import ID

MOST: Final = 20
"""How many pictures one answer shows."""
MOST_OF_ONE: Final = 6
"""And how many of them are of one thing."""


class WebPicture(BaseModel):
    """Where a picture is from, as hz keeps it beside the picture."""

    file: str = Field(description="Its short id.", pattern=ID)
    width: int = Field(ge=1, description="Its width in pixels.")
    height: int = Field(ge=1, description="Its height in pixels.")
    source: str = Field(description="The page it is from.")
    words: str = Field(default="", description="What its site says it shows.")
    by: str = Field(default="", description="Who made it, if its site says so.")
    licence: str = Field(default="", description="Its licence, if its site says so.")


class PictureView(WebPicture):
    """A picture of an answer, for its person."""

    picture: str = Field(default="", description="The picture as a JPEG in base64, as hz drew it.")
    bytes: int = Field(ge=0, description="How large it is.")


__all__ = ["MOST", "MOST_OF_ONE", "PictureView", "WebPicture"]

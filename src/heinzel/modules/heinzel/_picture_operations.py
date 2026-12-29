"""Shows a picture from the web that stands in an answer (ADR 0257).

It comes from this hz alone, to its signed-in person: the page never asks the site it is from.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._job_operations",
    "heinzel.modules.heinzel._picture_journal",
    "heinzel.modules.heinzel._picture_models",
    "heinzel.modules.heinzel._session_crud",
    "heinzel.modules.heinzel._session_models",
    "heinzel.modules.heinzel._thing_models",
]

import base64
from typing import Annotated, Final

from pydantic import Field

from heinzel import CurrentUser, HeinzelError, Module
from heinzel.modules.heinzel._job_operations import owner_only
from heinzel.modules.heinzel._picture_journal import WebPictures
from heinzel.modules.heinzel._picture_models import PictureView
from heinzel.modules.heinzel._session_crud import SessionCrud
from heinzel.modules.heinzel._session_models import SessionId
from heinzel.modules.heinzel._thing_models import ThingId

HEADS: Final = frozenset({"web"})
"""The app only: a terminal has the words and the link in its place."""


def register_picture_operations(module: Module) -> None:
    """Declare how the app gets a picture of an answer."""

    @module.operation(private=True, heads=HEADS, audience="everyday")
    def web_picture(
        current: CurrentUser,
        service: SessionCrud,
        session_id: Annotated[SessionId, Field(description="The Heinzel whose chat it is.")],
        file: ThingId,
    ) -> PictureView:
        """Show a picture from the web that a Heinzel put into its answer, and where it is from.

        Raises:
            HeinzelError: If it was taken away, or somebody else asks.
        """
        try:
            owner_only(current)
        except HeinzelError:
            msg = "Only you see the pictures in your chats, and no agent does it for you"
            raise HeinzelError(msg) from None
        journal = WebPictures(service, session_id)
        about = journal.known().get(file)
        if about is None:
            msg = "There is no such picture in this chat"
            raise HeinzelError(msg)
        raw = journal.raw(journal.get(file))
        return PictureView(**about.model_dump(), picture=base64.b64encode(raw).decode("ascii"), bytes=len(raw))


__all__ = ["register_picture_operations"]

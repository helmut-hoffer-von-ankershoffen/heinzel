"""Going back in time in a chat: when something was said, where words stand, and what a section is called (ADR 0234).

For the person at the app, at a terminal or over the API. A Heinzel looks up what was said with tools of its own
(ADR 0222), so no agent is offered the search or the headings; `chat-times` tells less than `session` does.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._chat_find",
    "heinzel.modules.heinzel._chat_headings",
    "heinzel.modules.heinzel._chat_naming",
    "heinzel.modules.heinzel._chat_times",
    "heinzel.modules.heinzel._session_crud",
    "heinzel.modules.heinzel._transcript",
]

from typing import Annotated

from pydantic import AwareDatetime, Field

from heinzel import HeinzelError, Module
from heinzel.modules.heinzel._chat_find import ChatFound, ChatQuestion, find
from heinzel.modules.heinzel._chat_headings import LONGEST, keep_headings
from heinzel.modules.heinzel._chat_naming import NAMING
from heinzel.modules.heinzel._chat_times import ChatSection, ChatTimes, times_of
from heinzel.modules.heinzel._session_crud import SessionCrud
from heinzel.modules.heinzel._session_models import SessionId, SessionSnapshot
from heinzel.services.ai._local_mind import LocalMind

Identity = Annotated[SessionId, Field(description="The stable personal session id returned by new-chat or sessions.")]
Zone = Annotated[str, Field(description="The time zone the days are counted in, e.g. Europe/Berlin.", max_length=128)]


def register_session_page(module: Module) -> None:
    """Declare the read a chat is opened with, at its end or around any place in it."""

    @module.operation(private=True, audience="everyday")
    def session(  # noqa: PLR0913, PLR0917 - flat query of one read: which chat, and one of three ways to a page
        service: SessionCrud,
        session_id: Identity,
        cursor: Annotated[
            str | None, Field(description="A page's earlier_cursor or next_cursor; none: the newest.", max_length=1024)
        ] = None,
        limit: Annotated[int, Field(description="The most messages returned in this page.", ge=1, le=200)] = 50,
        place: Annotated[int | None, Field(description="Open around the message of this number instead.", ge=1)] = None,
        at: Annotated[
            AwareDatetime | None, Field(description="Open around the first message said from this moment on instead.")
        ] = None,
    ) -> SessionSnapshot:
        """Open one durable Heinzel at its newest messages, or at an older page, even during an active turn."""
        return service.snapshot(session_id, cursor=cursor, limit=limit, around=at if place is None else place)


def register_chat_time_operations(module: Module) -> None:
    """Declare the two reads and the one small write."""

    @module.operation(private=True, heads={"cli", "web", "api-private"}, audience="everyday")
    def chat_times(service: SessionCrud, mind: LocalMind, session_id: Identity, zone: Zone = "UTC") -> ChatTimes:
        """Show on which days and in which sections something was said in a chat, without its messages."""
        times = times_of(service, session_id, zone)
        times.naming = NAMING.begin(service, mind, times)
        return times

    @module.operation(private=True, read_only=False, heads={"web", "api-private"}, audience="everyday", agents="never")
    def chat_find(service: SessionCrud, question: ChatQuestion) -> ChatFound:
        """Find where words stand in one chat or in all of them."""
        # By POST though it changes nothing: so no word of the person stands in an address.
        return find(service, question)

    @module.operation(
        private=True, read_only=False, heads={"cli", "web", "api-private"}, audience="everyday", agents="never"
    )
    def chat_heading(
        service: SessionCrud,
        session_id: Identity,
        place: Annotated[int, Field(description="The number of the section's first message.", ge=1)],
        title: Annotated[
            str, Field(description="What the section shall be called; empty: as hz called it.", max_length=LONGEST)
        ] = "",
        zone: Zone = "UTC",
    ) -> ChatSection:
        """Give a section of a chat a heading of your own, or take yours away."""

        def named() -> ChatSection:
            section = next((each for each in times_of(service, session_id, zone).sections if each.place == place), None)
            if section is None:
                msg = "No section of this chat begins there"
                raise HeinzelError(msg)
            return section

        named()
        keep_headings(service, session_id, {place: title}, "person")
        if not title.strip():
            NAMING.again(session_id, place)
        return named()

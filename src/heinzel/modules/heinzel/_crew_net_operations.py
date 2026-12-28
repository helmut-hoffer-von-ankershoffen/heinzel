"""What the person sees of their crew: who talks with whom, their words, and the topics of one (ADR 0231).

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._crew_net",
    "heinzel.modules.heinzel._job_operations",
    "heinzel.modules.heinzel._session_crud",
    "heinzel.modules.heinzel._session_models",
    "heinzel.modules.heinzel._topic_operations",
]

from typing import TYPE_CHECKING, Annotated

from pydantic import Field

from heinzel import CurrentUser, HeinzelError, Kernel, Module
from heinzel.modules.heinzel._crew_net import CrewBook, CrewNet, TopicsOf
from heinzel.modules.heinzel._job_operations import HEADS
from heinzel.modules.heinzel._message_models import HeinzelMessages
from heinzel.modules.heinzel._session_crud import SessionCrud
from heinzel.modules.heinzel._session_models import RequestId, SessionId
from heinzel.modules.heinzel._topic_operations import MOST, person_only

if TYPE_CHECKING:
    from rich.console import RenderableType

Days = Annotated[
    int | None, Field(ge=1, le=60, description="How many days, today included; empty: all that was ever written.")
]
Where = Annotated[str, Field(max_length=128, description="The workspace that one lives in; empty: this one.")]


def _render_messages(result: HeinzelMessages) -> "RenderableType":
    from heinzel.modules.heinzel._message_render import render_messages  # noqa: PLC0415 - only a terminal needs it

    return render_messages(result)


def register_crew_net_operations(module: Module) -> None:
    """Declare them."""

    @module.operation(private=True, heads=HEADS, audience="everyday")
    def crew_net(
        service: SessionCrud,
        current: CurrentUser,
        kernel: Kernel,
        days: Days = None,
        session_id: Annotated[SessionId | None, Field(description="Only the lines of this Heinzel.")] = None,
    ) -> CrewNet:
        """Show who of your Heinzels talks with whom, in which topics, and how much."""
        person_only(current)
        return CrewBook(kernel, service).net(days, session_id)

    @module.operation(private=True, heads=HEADS, audience="everyday", render=_render_messages)
    def crew_talk(  # noqa: PLR0913, PLR0917 - services and typed parameters
        service: SessionCrud,
        current: CurrentUser,
        kernel: Kernel,
        one: Annotated[SessionId, Field(description="A Heinzel.")],
        one_in: Where = "",
        other: Annotated[SessionId | None, Field(description="The Heinzel it talks with.")] = None,
        other_in: Where = "",
        topic: Annotated[str, Field(max_length=60, description="Or the topic it writes to.")] = "",
        days: Days = None,
        before: Annotated[RequestId | None, Field(description="Only messages older than this one.")] = None,
        limit: Annotated[int, Field(ge=1, le=MOST, description="At most so many, the newest.")] = MOST,
    ) -> HeinzelMessages:
        """Read what two Heinzels wrote to each other, or what one wrote into a topic.

        Raises:
            HeinzelError: If it is not said with whom or where, or there is no message `before`.
        """
        person_only(current)
        if (other is None) == (not topic):
            msg = "Name another Heinzel or a topic, one of them"
            raise HeinzelError(msg)
        there = (other_in, other) if other is not None else None
        return CrewBook(kernel, service).talk((one_in, one), there, topic, days=days, before=before, limit=limit)

    @module.operation(private=True, heads=HEADS, audience="everyday")
    def topics_of(
        service: SessionCrud,
        current: CurrentUser,
        kernel: Kernel,
        session_id: Annotated[SessionId, Field(description="Which Heinzel.")],
    ) -> TopicsOf:
        """List the topics a Heinzel follows and those it writes to."""
        person_only(current)
        return CrewBook(kernel, service).topics_of(session_id)


__all__ = ["register_crew_net_operations"]

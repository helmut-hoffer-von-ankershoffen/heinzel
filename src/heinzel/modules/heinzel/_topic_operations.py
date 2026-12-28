"""What the person does with the topics: see them, read one, write into it, and say who follows it (ADR 0231).

Only the person, at the app, at a terminal or over the API. Their Heinzels have tools of their own for it.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._change_models",
    "heinzel.modules.heinzel._job_operations",
    "heinzel.modules.heinzel._job_reader",
    "heinzel.modules.heinzel._job_records",
    "heinzel.modules.heinzel._job_times",
    "heinzel.modules.heinzel._message_journal",
    "heinzel.modules.heinzel._message_wakes",
    "heinzel.modules.heinzel._session_crud",
    "heinzel.modules.heinzel._session_models",
    "heinzel.modules.heinzel._topics",
]

from typing import TYPE_CHECKING, Annotated

from pydantic import Field

from heinzel import CurrentUser, HeinzelError, Kernel, Module
from heinzel.modules.heinzel._change_models import THE_PERSON
from heinzel.modules.heinzel._job_operations import HEADS
from heinzel.modules.heinzel._job_reader import is_the_owner
from heinzel.modules.heinzel._job_records import PRESSES
from heinzel.modules.heinzel._job_times import zone_name
from heinzel.modules.heinzel._message_journal import MessageJournal
from heinzel.modules.heinzel._message_models import MAX_TEXT, HeinzelMessage, HeinzelMessages
from heinzel.modules.heinzel._message_wakes import MessageWakes
from heinzel.modules.heinzel._session_crud import SessionCrud, is_retired
from heinzel.modules.heinzel._session_models import RequestId, SessionId
from heinzel.modules.heinzel._topic_models import HeinzelTopics
from heinzel.modules.heinzel._topics import Topics

if TYPE_CHECKING:
    from rich.console import RenderableType

MOST = 200
Topic = Annotated[str, Field(min_length=1, max_length=60, description="The topic, a tag; with or without #.")]


def _render_messages(result: HeinzelMessages) -> "RenderableType":
    from heinzel.modules.heinzel._message_render import render_messages  # noqa: PLC0415 - only a terminal needs it

    return render_messages(result)


def _render_topics(result: HeinzelTopics) -> "RenderableType":
    from heinzel.modules.heinzel._message_render import render_topics  # noqa: PLC0415 - as above

    return render_topics(result)


def person_only(current: CurrentUser) -> None:
    """Hold to the person whose hz it is.

    Raises:
        HeinzelError: If somebody else asks, or an agent.
    """
    if not is_the_owner(current):
        msg = "Only you see and use the topics here, in the app or at a terminal"
        raise HeinzelError(msg)


def register_topic_operations(module: Module) -> None:
    """Declare them."""

    @module.operation(private=True, heads=HEADS, audience="everyday", render=_render_topics)
    def topics(current: CurrentUser, kernel: Kernel) -> HeinzelTopics:
        """List the topics of your Heinzels: who follows each, and how much was said there."""
        person_only(current)
        return Topics(kernel).all()

    @module.operation(private=True, heads=HEADS, audience="everyday", render=_render_messages)
    def topic(  # noqa: PLR0913, PLR0917 - services and typed parameters
        service: SessionCrud,
        current: CurrentUser,
        kernel: Kernel,
        topic: Topic,
        words: Annotated[str, Field(max_length=200, description="Only messages with all of these words.")] = "",
        before: Annotated[RequestId | None, Field(description="Only messages older than this one.")] = None,
        limit: Annotated[int, Field(ge=1, le=MOST, description="At most so many, the newest.")] = MOST,
    ) -> HeinzelMessages:
        """Read what was said in a topic, word for word, from its first day on.

        Raises:
            HeinzelError: If there is no message `before`.
        """
        person_only(current)
        every, journal = Topics(kernel), MessageJournal(service)
        names, facts = every.called(every.named(topic)), journal.facts(everything=True)
        found = facts.in_topics(names)
        if before is not None:
            if before not in facts.written:
                msg = "There is no message with that id"
                raise HeinzelError(msg)
            found = facts.older(found, before)
        if wanted := words.casefold().split():
            read = [(each, journal.message(facts, each).text.casefold()) for each in found]
            found = [each for each, text in read if all(word in text for word in wanted)]
        messages = [journal.message(facts, each) for each in found[-limit:]]
        return HeinzelMessages(messages=messages, more=len(found) > limit, zone=zone_name())

    @module.operation(private=True, read_only=False, heads=HEADS, audience="everyday", agents="never")
    def topic_write(  # noqa: PLR0913, PLR0917 - services and typed parameters
        service: SessionCrud,
        current: CurrentUser,
        kernel: Kernel,
        topic: Topic,
        text: Annotated[str, Field(min_length=1, max_length=MAX_TEXT, description="What you want to say there.")],
        request_id: Annotated[
            RequestId | None, Field(description="An id of your own; the same again writes nothing new.")
        ] = None,
    ) -> HeinzelMessage:
        """Write into a topic: every Heinzel that follows it hears of it."""
        person_only(current)
        every = Topics(kernel)
        named = every.named(topic)
        message = MessageJournal(service).write(
            None,
            [who for who, _ in every.followers([named])],
            text,
            # A script with a token may read as they do, but what it sends may be anybody's words.
            own_word=service.repository.authentication in PRESSES | {"cli"},
            key=f"msg-you-{request_id}" if request_id is not None else "",
            topics=[named],
        )
        kernel.resolve(MessageWakes).posted(message)
        return message

    @module.operation(private=True, read_only=False, heads=HEADS, audience="everyday", agents="never")
    def topic_follow(  # noqa: PLR0913, PLR0917 - services and typed parameters
        service: SessionCrud,
        current: CurrentUser,
        kernel: Kernel,
        topic: Topic,
        session_id: Annotated[SessionId | None, Field(description="Which Heinzel; empty: you yourself.")] = None,
        stop: Annotated[bool, Field(description="Whether to stop following it, and the alerts for it.")] = False,
        at_once: Annotated[
            bool | None,
            Field(
                description="Whether each message wakes the Heinzel at once; otherwise it hears within ten minutes. "
                "Empty leaves it as it is."
            ),
        ] = None,
    ) -> HeinzelTopics:
        """Let a Heinzel follow a topic, or follow it yourself: then you get a notice for each message there.

        Raises:
            HeinzelError: If that Heinzel is retired.
        """
        person_only(current)
        every = Topics(kernel)
        if session_id is None:
            every.you_follow(topic, stop=stop)
        else:
            if is_retired(service.repository.control_read(session_id).events):
                msg = "This Heinzel is retired"
                raise HeinzelError(msg)
            every.follow(session_id, topic, stop=stop, at_once=at_once, ends_alert=THE_PERSON if stop else None)
        return Topics(kernel).all()


__all__ = ["MOST", "person_only", "register_topic_operations"]

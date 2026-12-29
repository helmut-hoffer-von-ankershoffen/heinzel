"""Who reads the report of a job's run in a Heinzel's chat: its person, and no agent (ADR 0194).

A report may hold what the Heinzel read of the person's data, and words a stranger wrote there. The person said yes to
the Heinzel, not to every agent that can open its chat over MCP. So an agent hears that there was a run, and nothing of
what it says.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._came_through",
    "heinzel.modules.heinzel._chat_answered",
    "heinzel.modules.heinzel._job_records",
    "heinzel.modules.heinzel._made_files",
    "heinzel.modules.heinzel._picture_text",
    "heinzel.modules.heinzel._rule_marks",
    "heinzel.modules.heinzel._thing_journal",
    "heinzel.modules.heinzel._turn_did",
]

from typing import TYPE_CHECKING, Final

from heinzel.modules.heinzel._came_through import said_through
from heinzel.modules.heinzel._chat_answered import answered
from heinzel.modules.heinzel._job_records import PRESSES, READERS, with_runs
from heinzel.modules.heinzel._made_files import with_made
from heinzel.modules.heinzel._picture_text import in_words
from heinzel.modules.heinzel._rule_marks import without_ruled
from heinzel.modules.heinzel._thing_journal import ThingJournal
from heinzel.modules.heinzel._turn_did import with_did
from heinzel.services.ai._callers import caller_or_none
from heinzel.services.core._writes_from import writes_from
from heinzel.spec._place import with_the_message

if TYPE_CHECKING:
    from collections.abc import Sequence

    from heinzel import CurrentUser, SessionEvent
    from heinzel.modules.heinzel._session_crud import SessionCrud
    from heinzel.modules.heinzel._session_models import SessionMessage

KEPT: Final = "This is the report of a job's run. Only its person reads it, in the app or at a terminal."


def is_the_person(authentication: str) -> bool:
    """Whether this call comes from the person's own hands: no agent, and no token of one."""
    caller = caller_or_none()
    return authentication in READERS and (caller is None or caller.kind == "person")


def sent_by(crud: "SessionCrud | None" = None) -> dict[str, str | int]:
    """What the record of a message says of an agent that sent it in its person's place; for the person, the screen.

    With `crud` also of the other workspace it was written in (ADR 0243).
    """
    caller, through = caller_or_none(), said_through(crud.repository) if crud is not None else {}
    if caller is not None and caller.agent:
        return {**through, "sent_by": caller.kind}
    return {**through, **writes_from(), **with_the_message()}


def is_the_owner(current: "CurrentUser") -> bool:
    """Whether the owner of this hz asks, as a person."""
    context = current.context()
    return context.principal == current.owner() and is_the_person(context.authentication)


def for_who_asks(crud: "SessionCrud", events: "list[SessionEvent]", *, agent: bool = False) -> "list[SessionEvent]":
    """The records as whoever asks may know them: for an agent there was no run of a task on a trigger (ADR 0264).

    `agent`: they go into the prompt of one, whoever opened its chat. hz's own service reads all of them.
    """
    authentication, caller = crud.repository.authentication, caller_or_none()
    own = authentication == "daemon" and (caller is None or not caller.agent)
    return events if not agent and (own or is_the_person(authentication)) else without_ruled(events)


def hides_a_run(crud: "SessionCrud", session: str) -> bool:
    """Whether something happened here that whoever asks may not know of (`for_who_asks`)."""
    events = crud.repository.control_read(session).events
    return len(for_who_asks(crud, events)) != len(events)


def as_seen(crud: "SessionCrud", messages: "Sequence[SessionMessage]") -> "list[SessionMessage]":
    """The messages as they are for the app, which draws the pictures of an answer; elsewhere with words for them."""
    return [*messages] if crud.repository.authentication in PRESSES else [_in_words(each) for each in messages]


def for_its_reader(
    crud: "SessionCrud", session: str, events: "Sequence[SessionEvent]", page: "Sequence[SessionEvent]"
) -> "list[SessionMessage]":
    """The messages of `page` as whoever asks may read them."""
    read = with_runs([crud.read_message(session, event) for event in page], events, crud.clock())
    read = answered(read, events)
    if any(message.attachment_ids for message in read):
        along = ThingJournal(crud, session).beside([message.attachment_ids for message in read], events)
        read = [each.model_copy(update={"things": its}) for each, its in zip(read, along, strict=True)]
    read = as_seen(crud, read)
    if not is_the_person(crud.repository.authentication):
        return [_kept(message.model_copy(update={"pointed": []})) for message in read]
    return with_did(crud, session, events, with_made(crud, session, events, read))


def for_who_waited(crud: "SessionCrud", session: str, answer: "SessionMessage") -> "SessionMessage":
    """An answer as the window that waited for it gets it: its steps stay where they stood while it was written."""
    if not is_the_person(crud.repository.authentication):
        return answer
    return with_did(crud, session, crud.repository.control_read(session).events, [answer])[0]


def _in_words(message: "SessionMessage") -> "SessionMessage":
    return message.model_copy(update={"text": in_words(message.text)}) if message.role == "assistant" else message


def for_an_agent(
    crud: "SessionCrud", session: str, events: "Sequence[SessionEvent]", page: "Sequence[SessionEvent]"
) -> "list[SessionMessage]":
    """The messages of `page` for the prompt of an agent, whoever opened its chat."""
    return [
        _kept(_in_words(message))
        for message in with_runs([crud.read_message(session, event) for event in page], events, crud.clock())
    ]


def _kept(message: "SessionMessage") -> "SessionMessage":
    if message.job_run is None or message.role == "user":
        return message
    return message.model_copy(update={"text": KEPT, "blocks": []})

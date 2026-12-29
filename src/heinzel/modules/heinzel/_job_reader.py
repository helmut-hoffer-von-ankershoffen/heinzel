"""Who reads the report of a job's run in a Heinzel's chat: its person, and no agent (ADR 0194).

A report may hold what the Heinzel read of the person's data, and words a stranger wrote there. The person said yes to
the Heinzel, not to every agent that can open its chat over MCP. So an agent hears that there was a run, and nothing of
what it says.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._chat_answered",
    "heinzel.modules.heinzel._job_records",
    "heinzel.modules.heinzel._made_files",
    "heinzel.modules.heinzel._rule_marks",
    "heinzel.modules.heinzel._thing_journal",
]

from typing import TYPE_CHECKING, Final

from heinzel.modules.heinzel._chat_answered import answered
from heinzel.modules.heinzel._job_records import READERS, with_runs
from heinzel.modules.heinzel._made_files import with_made
from heinzel.modules.heinzel._rule_marks import without_ruled
from heinzel.modules.heinzel._thing_journal import ThingJournal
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


def sent_by() -> dict[str, str | int]:
    """What the record of a message says of an agent that sent it in its person's place; for the person, the screen."""
    caller = caller_or_none()
    return {"sent_by": caller.kind} if caller is not None and caller.agent else {**writes_from(), **with_the_message()}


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


def for_its_reader(
    crud: "SessionCrud", session: str, events: "Sequence[SessionEvent]", page: "Sequence[SessionEvent]"
) -> "list[SessionMessage]":
    """The messages of `page` as whoever asks may read them."""
    read = with_runs([crud.read_message(session, event) for event in page], events, crud.clock())
    read = answered(read, events)
    if any(message.attachment_ids for message in read):
        along = ThingJournal(crud, session).beside([message.attachment_ids for message in read], events)
        read = [each.model_copy(update={"things": its}) for each, its in zip(read, along, strict=True)]
    if not is_the_person(crud.repository.authentication):
        return [_kept(message.model_copy(update={"pointed": []})) for message in read]
    return with_made(crud, session, events, read)


def for_an_agent(
    crud: "SessionCrud", session: str, events: "Sequence[SessionEvent]", page: "Sequence[SessionEvent]"
) -> "list[SessionMessage]":
    """The messages of `page` for the prompt of an agent, whoever opened its chat."""
    return [
        _kept(message)
        for message in with_runs([crud.read_message(session, event) for event in page], events, crud.clock())
    ]


def _kept(message: "SessionMessage") -> "SessionMessage":
    if message.job_run is None or message.role == "user":
        return message
    return message.model_copy(update={"text": KEPT, "blocks": []})

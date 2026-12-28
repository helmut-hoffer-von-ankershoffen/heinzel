"""The cards that tasks of outside agents leave in a Heinzel's chat: how many wait, and which go with their task.

A person has to read each, so only so many wait at once (ADR 0247). The very same change is one card, whoever asks for
it, so it takes no place more. A task that was stopped takes its cards along, unless another task waits for the same.

A file of its own, which no published hz has loaded (ADR 0180).
"""

import json
from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import TYPE_CHECKING

from pydantic import JsonValue

from heinzel import HeinzelError, Kernel, ProposedCall
from heinzel.modules.system.runner.chat._models import ChatAction, ChatSession
from heinzel.spec._outside_cards import TASK_RUN, OutsideCards

if TYPE_CHECKING:
    from heinzel.modules.system.runner.chat._store import ChatStore
    from heinzel.spec._run_changes import FromRun


def all_of_it(arguments: Mapping[str, JsonValue]) -> str:
    """Everything a change says, a text included: two changes of tasks are the same only when all of it is."""
    return json.dumps(arguments, sort_keys=True)


def run_id(action: ChatAction) -> str:
    """The run that prepared it, without its job."""
    return action.run.rpartition("/")[2]


def stopped(chat: ChatSession, kernel: Kernel | None) -> Mapping[str, datetime]:
    """The runs whose task was stopped, by their ids, and when; asked only when a card of a task waits here."""
    waits = any(action.status == "pending" and TASK_RUN in action.run for action in chat.actions)
    if not waits or kernel is None or chat.personal_session_id is None or not kernel.provides(OutsideCards):
        return {}
    try:
        return kernel.resolve(OutsideCards).stopped(chat.personal_session_id)
    except HeinzelError:  # nobody can say it, so the person decides
        return {}


def _gave_way(action: ChatAction, beside: Sequence[ChatAction]) -> list[ChatAction]:
    """The older cards this one stands for: each ended in the moment the next one of the very same was made."""
    found, last = list[ChatAction](), [action]
    while last:
        made = {each.proposed for each in last}
        last = [each for each in beside if each.decided in made and each.proposed < each.decided]
        found += last
    return found


def gone_with_its_task(
    action: ChatAction, over: Mapping[str, datetime], beside: Sequence[ChatAction]
) -> list[datetime]:
    """When it went with its task; empty while that goes on, or while another task waits for this card.

    `over` is what `stopped` says. `beside`: the cards of runs, the older ones as they stand now.
    """
    if run_id(action) not in over:
        return []
    ends = [over.get(run_id(each)) for each in (action, *_gave_way(action, beside))]
    known = [each for each in ends if each is not None]
    return [max(action.proposed, *known)] if len(known) == len(ends) else []


def require_room(store: "ChatStore", kernel: Kernel | None, chat: ChatSession, call: ProposedCall) -> None:
    """Go on only when one more change of a task may wait for the person.

    Raises:
        HeinzelError: If so many wait that it may not; the text is for the Heinzel.
    """
    made: FromRun | None = getattr(call, "run", None)
    anew: str = getattr(call, "instead", "")
    if made is None or TASK_RUN not in made.run or anew:
        return  # a text that was written anew takes the place of one that waits
    heinzel = chat.personal_session_id
    if heinzel is None or kernel is None or not kernel.provides(OutsideCards):
        return
    change = json.dumps([call.module, call.operation, all_of_it(call.arguments)])
    waiting = [
        (each.id, action)
        for each in store.heinzel_actions_chats(heinzel)
        for action in each.actions
        if action.status == "pending" and TASK_RUN in action.run
    ]
    # In this chat it takes the place of the same one; a full chat before this one keeps its cards.
    stands = any(
        there == chat.id and json.dumps([action.module, action.operation, all_of_it(action.arguments)]) == change
        for there, action in waiting
    )
    beside = [] if stands else [run_id(action) for _, action in waiting]
    if why := kernel.resolve(OutsideCards).no_room(heinzel, made.run.rpartition("/")[2], change, beside):
        raise HeinzelError(why)


__all__ = ["all_of_it", "gone_with_its_task", "require_room", "run_id", "stopped"]

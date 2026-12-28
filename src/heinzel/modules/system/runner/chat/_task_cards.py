"""The cards that tasks of outside agents leave in a Heinzel's chat: how many wait, and which go with their task.

A person has to read each, so only so many wait at once (ADR 0247). The very same change is one card, whoever asks for
it, and so is a letter that one task writes again: neither takes a place more. A task that was stopped takes its cards
along, unless another task waits for the same.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.system.runner.chat._letter",
    "heinzel.modules.system.runner.chat._waiting",
]

import json
from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import TYPE_CHECKING

from heinzel import HeinzelError, Kernel, ProposedCall
from heinzel.modules.system.runner.chat._letter import but_for_its_text
from heinzel.modules.system.runner.chat._models import ChatAction, ChatSession
from heinzel.modules.system.runner.chat._waiting import REPLACED, STOPPED
from heinzel.spec._outside_cards import TASK_RUN, OutsideCards, TaskOfRun

if TYPE_CHECKING:
    from heinzel.modules.system.runner.chat._store import ChatStore
    from heinzel.spec._run_changes import FromRun


def run_id(action: ChatAction) -> str:
    """The run that prepared it, without its job."""
    return action.run.rpartition("/")[2]


def _change(action: ChatAction) -> str:
    """Everything a change says, a text included: two changes of tasks are the same only when all of it is."""
    return json.dumps([action.module, action.operation, json.dumps(action.arguments, sort_keys=True)])


def _waits(action: ChatAction) -> bool:
    return action.status == "pending" and TASK_RUN in action.run


def _runs(kernel: Kernel, heinzel: str) -> Mapping[str, TaskOfRun] | None:
    """Which task each run of this Heinzel belongs to, by its id; None when the record can't be read."""
    if not kernel.provides(OutsideCards):
        return {}
    try:
        return kernel.resolve(OutsideCards).runs(heinzel)
    except HeinzelError:
        return None


class TaskCards:
    """The cards of tasks in one chat, and which of them somebody still waits for.

    Two tasks want two things, so only the very same change of another task takes the place of a card. Within one task
    a letter that a later run wrote again takes the place of the older one, whatever its text is now.
    """

    def __init__(self, actions: Sequence[ChatAction], runs: Mapping[str, TaskOfRun]) -> None:
        """Look at `actions`, the oldest first; `runs`: the task of each run, as far as it is known."""
        self._cards = [action for action in actions if TASK_RUN in action.run]
        self._runs = runs
        self._newest = {_change(card): card for card in self._cards}

    def _task(self, card: ChatAction) -> str:
        known = self._runs.get(run_id(card))
        return known.task if known is not None else run_id(card)

    def _wishes(self, card: ChatAction) -> list[ChatAction]:
        """The newest card of each task this one stands for: its own, and those that ended when the next was made."""
        found, last = {self._task(card): card}, [card]
        while last:
            made = {each.proposed for each in last}
            last = [each for each in self._cards if each.decided in made and each.proposed < each.decided]
            for each in reversed(last):
                found.setdefault(self._task(each), each)
        return list(found.values())

    def _written_again(self, card: ChatAction, wish: ChatAction) -> datetime | None:
        """When a later run of the task behind `wish` wrote the letter on `card` again, with another text."""
        if not (letter := but_for_its_text(card)):
            return None
        task, change = self._task(wish), _change(card)
        return next(
            (
                each.proposed
                for each in self._cards
                if each.proposed > wish.proposed
                and each.run != wish.run
                and (each.module, each.operation) == (card.module, card.operation)
                and self._task(each) == task
                and but_for_its_text(each) == letter
                and _change(each) != change
            ),
            None,
        )

    def _let_go(self, card: ChatAction, wish: ChatAction) -> tuple[datetime, str] | None:
        """When and why the task behind `wish` stopped waiting for `card`; None while it waits."""
        known, again = self._runs.get(run_id(wish)), self._written_again(card, wish)
        ends = [(again, REPLACED)] if again is not None else []
        if known is not None and known.stopped is not None:
            ends.append((known.stopped, STOPPED))
        return min(ends, default=None)

    def ends(self, card: ChatAction) -> list[tuple[datetime, str]]:
        """When it went, and why; empty while a task waits for it. The older cards stand as they do now."""
        newer, let_go = self._newest[_change(card)], [self._let_go(card, wish) for wish in self._wishes(card)]
        known = [each for each in let_go if each is not None]
        over = [max((card.proposed, STOPPED), *known)] if len(known) == len(let_go) else []
        if newer is card or any(why == REPLACED for _, why in over):
            return over  # what its own task wrote instead stands for it, and not the same text of another
        return [(newer.proposed, REPLACED), *over]

    def note(self, card: ChatAction) -> str:
        """What the person reads about who asked: of a task that still waits for it, if its own does not any more."""
        waits = [wish for wish in self._wishes(card) if self._let_go(card, wish) is None]
        return card.note if not waits or card in waits else waits[0].note

    def took_a_place(self, card: ChatAction) -> bool:
        """Whether an older one ended for it."""
        return any(each.decided == card.proposed and each.result == REPLACED for each in self._cards)


def task_cards(chat: ChatSession, kernel: Kernel | None) -> TaskCards:
    """The cards of tasks in this chat; whose they are is asked only when one waits."""
    heinzel = chat.personal_session_id
    if kernel is None or heinzel is None or not any(map(_waits, chat.actions)):
        return TaskCards(chat.actions, {})
    return TaskCards(chat.actions, _runs(kernel, heinzel) or {})


def require_known_task(kernel: Kernel, heinzel: str, found: ChatAction) -> None:
    """Go on with a press only when hz can tell that the task behind the card still wants it.

    Raises:
        HeinzelError: If the record of the tasks can't be read; the card stays as it is.
    """
    if _waits(found) and _runs(kernel, heinzel) is None:
        msg = (
            "hz can't read the record of the tasks that programs outside gave, so it can't tell whether this one was "
            "stopped or has a newer text. Nothing was done, and the card stays"
        )
        raise HeinzelError(msg)


def require_room(
    store: "ChatStore", kernel: Kernel | None, chat: ChatSession, call: ProposedCall, at: datetime
) -> None:
    """Go on only when one more change of a task may wait for the person from `at` on.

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
    more = ChatAction(
        id="a0",
        tool=call.tool,
        module=call.module,
        operation=call.operation,
        command=call.command,
        arguments=call.arguments,
        run=made.run,
        proposed=at,
    )
    waiting = [
        run_id(action) for each in store.heinzel_actions_chats(heinzel) for action in each.actions if _waits(action)
    ]
    # In this chat it may take the place of one that waits; a full chat before this one keeps its cards.
    then = TaskCards([*chat.actions, more], kernel.resolve(OutsideCards).runs(heinzel))
    beside = [] if any(map(then.ends, filter(_waits, chat.actions))) else waiting
    change = _change(more)
    if why := kernel.resolve(OutsideCards).no_room(heinzel, made.run.rpartition("/")[2], change, beside):
        raise HeinzelError(why)


__all__ = ["TaskCards", "require_known_task", "require_room", "run_id", "task_cards"]

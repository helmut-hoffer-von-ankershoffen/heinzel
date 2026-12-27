"""A press of which nobody knows whether it did its work (ADR 0197).

The answer got lost, or hz ended in the middle. Then the card says so and stays, for a week at most: hz looks itself
where it can, and it is done again only by another press that says "anyway". A press that was cut off is found when the
chat is read: it says it runs, and nobody holds the chat.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.system.runner.chat._answered",
    "heinzel.modules.system.runner.chat._letter",
    "heinzel.modules.system.runner.chat._store",
]

from collections.abc import Callable
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Final, Literal

from heinzel import HeinzelError, Kernel, OperationLet
from heinzel.modules.system.runner.chat._answered import surely_sent
from heinzel.modules.system.runner.chat._letter import ANSWER, letter_of
from heinzel.modules.system.runner.chat._store import now
from heinzel.spec._in_sent import InSent, card_mark
from heinzel.spec._outcomes import nobody_knows

if TYPE_CHECKING:
    from heinzel.modules.system.runner.chat._models import ChatAction, ChatSession
    from heinzel.modules.system.runner.chat._store import ChatStore

_STANDS: Final = timedelta(days=7)
IN_SENT: Final = ("mail", "answer-in-sent")
"""The operation that looks for an answer in the Sent folder."""


def unsure(action: "ChatAction") -> str:
    """What the person reads when nobody knows whether `action` was done."""
    if (action.module, action.operation) == ANSWER:
        if action.in_sent is not None and action.in_sent.sees:  # the card has what hz saw there
            return "hz can't tell whether this was sent."
        return "hz can't tell whether this was sent. Look in your Sent folder before you send again."
    if letter_of(action, []) is not None:
        return "hz can't tell whether this was sent. Look there before you send again."
    return "hz can't tell whether this was done. Look there before you do it again."


def broke_off(
    chat: "ChatSession", action: "ChatAction", error: Exception
) -> tuple[Literal["failed", "uncertain"], str]:
    """How a press ended that broke off with `error`: failed only when hz knows that nothing was done."""
    on_a_card = chat.context is not None and chat.context.kind == "heinzel"
    if nobody_knows(error) or (on_a_card and not isinstance(error, HeinzelError)):
        return "uncertain", unsure(action)
    if isinstance(error, HeinzelError):
        return "failed", str(error)
    return "failed", f"{type(error).__name__}: failed with a bug; the log says why"


def cut_off(chat: "ChatSession", held: Callable[[], bool], at: datetime) -> None:
    """Say of a Heinzel's card that its press was cut off, and let go of what stood long enough.

    `held` tells whether somebody works in the chat now; it is asked only when a card says it is being done.
    """
    if chat.context is None or chat.context.kind != "heinzel":
        return
    running = [each for each in chat.actions if each.status == "running"]
    if running and not held():
        for each in running:
            each.status, each.result = "uncertain", unsure(each)
    for each in chat.actions:
        if each.status == "uncertain" and at >= (each.decided or each.proposed) + _STANDS:
            let_go(each)
        each.can_look = looks_itself(each)


def let_go(action: "ChatAction") -> None:
    """Ask no more about it; how it ended stays unknown."""
    action.settled, action.in_sent = True, None


def open_end(action: "ChatAction") -> bool:
    """Whether the person still has to hear that nobody knows how it ended."""
    return action.status == "uncertain" and not action.settled


def looks_itself(action: "ChatAction") -> bool:
    """Whether hz can look itself how it ended."""
    return open_end(action) and (action.module, action.operation) == ANSWER


def waits(action: "ChatAction") -> bool:
    """Whether its person has something to do about it."""
    return action.status == "pending" or open_end(action)


def left_open(chat: "ChatSession", action: str) -> "ChatAction | None":
    """The card `action` of a Heinzel whose press has no known end, while the caller holds the chat."""
    found = next((each for each in chat.actions if each.id == action), None)
    if found is None or chat.context is None or chat.context.kind != "heinzel":
        return None
    if found.status == "running":  # the caller holds the chat, so nobody is doing it
        found.status, found.result = "uncertain", unsure(found)
    return found if open_end(found) else None


def still_open(left: "ChatAction") -> bool:
    """Whether a card of which nobody knew is as open as before, for doing it again surely did not work."""
    if left.status != "failed":
        return False
    this = "This try was not sent" if letter_of(left, []) is not None else "This try did nothing"
    left.status, left.result = "uncertain", f"{this}. Of the one before, {unsure(left)}"
    return True


def looked_for(kernel: Kernel, store: "ChatStore", chat: "ChatSession", action: "ChatAction") -> bool:
    """Look for an answer to a mail in the Sent folder, by the mark of its card, and keep what was found.

    Raises:
        HeinzelError: If hz can't look there now.
    """
    looks = next((let for record, let in kernel.lets(OperationLet) if (record.qualname, let.name) == IN_SENT), None)
    if looks is None:
        msg = "hz can't look in your mailbox now. Look in your Sent folder yourself"
        raise HeinzelError(msg)
    given = {name: action.arguments.get(name) for name in ("message", "to")}
    pressed, mark = action.decided or action.proposed, card_mark(chat.id, action.id)
    seen: InSent = kernel.invoke(looks, **given, mark=mark, pressed=pressed)
    if not seen.found:
        action.looked, action.in_sent = now(), seen
        return False
    action.in_sent = None
    surely_sent(store, chat, action)
    action.can_look = False
    return True


__all__ = [
    "broke_off",
    "cut_off",
    "left_open",
    "let_go",
    "looked_for",
    "looks_itself",
    "open_end",
    "still_open",
    "unsure",
    "waits",
]

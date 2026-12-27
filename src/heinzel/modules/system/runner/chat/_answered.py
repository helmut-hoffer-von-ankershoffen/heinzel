"""Which mail got an answer by a press, and when: one list for all of a person's Heinzels (ADR 0197).

Two Heinzels, or two runs at the same moment, may each write an answer to one mail. Both may wait; but once one of them
was pressed, the other card says so, with that answer and its time, and goes out only by a press that knows it. The
press writes itself down before anything leaves, so two presses at once can't both be the first. A press that surely
sent nothing takes its line back; one of which nobody knows keeps it.

What is kept is hz's sign of the mail, the card and the time: no address and no word.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.system.runner.chat._letter",
    "heinzel.modules.system.runner.chat._store",
]

import contextlib
import fcntl
import logging
import os
from collections.abc import Generator, Mapping
from datetime import datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Final

from pydantic import Field, JsonValue, TypeAdapter, ValidationError

from heinzel import HeinzelError
from heinzel.modules.system.runner.chat._letter import ANSWER
from heinzel.modules.system.runner.chat._store import write_private
from heinzel.services.core._durable_state import StateUnreadableError, read_text
from heinzel.services.core._logging import get_logger, log_event
from heinzel.spec._in_sent import card_mark
from heinzel.spec._mail_signs import mail_sign
from heinzel.spec._model import BaseModel
from heinzel.spec._unseen import show_unseen

if TYPE_CHECKING:
    from heinzel.modules.system.runner.chat._models import ChatAction, ChatSession
    from heinzel.modules.system.runner.chat._store import ChatStore

log = get_logger("cards")

_FILE: Final = ".answers.json"
"""Beside the chats; a name with a dot is never taken for one."""
_LOCK: Final = ".answers.lock"
_KEPT: Final = timedelta(days=60)
"""Longer than any card waits, and than a mail can be answered at all."""


class FirstAnswer(BaseModel):
    """The answer a mail got before this one."""

    at: datetime = Field(description="When it was pressed.")
    text: str = Field(default="", description="What it says; empty when hz does not have it any more.")
    sure: bool = Field(description="Whether it surely went out; else nobody knows.")


class _Line(BaseModel):
    card: str
    at: datetime
    sure: bool = False


_LINES: Final = TypeAdapter(dict[str, _Line])


def is_an_answer(action: "ChatAction") -> bool:
    """Whether a press on it answers a mail."""
    return (action.module, action.operation) == ANSWER


def goes_with(chat: "ChatSession", action: "ChatAction") -> "dict[str, JsonValue]":
    """What a press hands over: the arguments, and for an answer to a mail the mark by which hz finds it again."""
    return {**action.arguments, **({"mark": card_mark(chat.id, action.id)} if is_an_answer(action) else {})}


def _sign(action: "ChatAction") -> str:
    return mail_sign(str(action.arguments.get("message")))


def _read(root: Path) -> dict[str, _Line]:
    """The list.

    Raises:
        HeinzelError: If there is one and it can't be read.
    """
    try:
        return _LINES.validate_json(read_text(root / _FILE, "The list of answered mails") or "{}")
    except (StateUnreadableError, ValidationError):
        msg = "hz can't read which of your mails were answered, so nothing was sent"
        raise HeinzelError(msg) from None


@contextlib.contextmanager
def _alone(root: Path) -> Generator[None]:
    """One writer at a time, in every process.

    Yields:
        Nothing.
    """
    with os.fdopen(os.open(root / _LOCK, os.O_WRONLY | os.O_CREAT, 0o600), "w") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        yield


def _write(store: "ChatStore", lines: Mapping[str, _Line], at: datetime) -> None:
    kept = {sign: line for sign, line in lines.items() if at - line.at < _KEPT}
    write_private(store.root / _FILE, _LINES.dump_json(kept).decode())


@contextlib.contextmanager
def answered_once(store: "ChatStore", chat: "ChatSession", action: "ChatAction", *, again: bool) -> Generator[None]:
    """Around a press: write down that the mail gets an answer now, and afterwards whether it did.

    Yields:
        Nothing; for anything but an answer to a mail it does nothing.

    Raises:
        HeinzelError: If the mail got one already and the press does not know it (`again`), or knows another one.
    """
    if not is_an_answer(action):
        yield
        return
    root, sign, card = store.root, _sign(action), f"{chat.id}/{action.id}"
    at = action.decided or action.proposed
    with _alone(root):
        lines = _read(root)
        before = lines.get(sign)
        if before is not None and before.card == card:  # its own press, which ended before anything was handed over
            before = None
        if before is not None and not (again and action.before is not None and action.before.at == before.at):
            when = f"{before.at.astimezone():%Y-%m-%d, %H:%M}"
            first = f"got an answer at {when}" if before.sure else f"may have got an answer at {when}; hz can't tell"
            msg = f"This mail {first}. This one was not sent. The card says so now"
            raise HeinzelError(msg)
        _write(store, {**lines, sign: _Line(card=card, at=at)}, at)
    try:
        yield
    finally:
        _ended(store, sign, _Line(card=card, at=at, sure=action.status == "done"), before, action)


def _ended(store: "ChatStore", sign: str, line: _Line, before: _Line | None, action: "ChatAction") -> None:
    """Keep the line, or take it back when nothing was sent.

    The mail left by now or did not, and the card says which, so a list that can't be kept makes no error of it. The
    line from before the sending stays then: other cards say that the mail may have an answer.
    """
    try:
        with _alone(store.root):
            lines = _read(store.root)
            if action.status in {"done", "uncertain", "running"}:
                lines[sign] = line
            elif before is not None:
                lines[sign] = before
            else:
                lines.pop(sign, None)
            _write(store, lines, line.at)
    except (HeinzelError, OSError) as exc:
        log_event(log, "heinzel.answer.unkept", level=logging.WARNING, error_type=type(exc).__name__)


def answers(store: "ChatStore", session: str, action: str) -> bool:
    """Whether the card `action` of a chat answers a mail."""
    return any(each.id == action and is_an_answer(each) for each in store.load(session).actions)


def surely_sent(store: "ChatStore", chat: "ChatSession", action: "ChatAction") -> None:
    """Note that an answer nobody was sure of did go out; hz saw it, so a list that can't be kept changes nothing."""
    line = _Line(card=f"{chat.id}/{action.id}", at=action.decided or action.proposed, sure=True)
    _ended(store, _sign(action), line, None, action)


def name_answers(store: "ChatStore", chat: "ChatSession") -> None:
    """Name each answer by its card, and give one that can be pressed the answer its mail got before."""
    answers = [each for each in chat.actions if is_an_answer(each)]
    for each in answers:  # no command sends one: only a press on its card
        each.command = f"the answer on card {chat.id}/{each.id}"
    waiting = [each for each in answers if each.status in {"pending", "running", "uncertain"} and not each.settled]
    if not waiting:
        return
    try:
        lines = _read(store.root)
    except HeinzelError:  # the card can be read all the same; the press says it
        return
    for action in waiting:
        line, own = lines.get(_sign(action)), f"{chat.id}/{action.id}"
        other = line if line is not None and line.card != own else None
        action.before = FirstAnswer(at=other.at, text=_text(store, other.card), sure=other.sure) if other else None


def _text(store: "ChatStore", card: str) -> str:
    """What stands on a card of any Heinzel; empty when it is gone."""
    chat, _, ident = card.partition("/")
    with contextlib.suppress(OSError, ValueError):
        found = next((each for each in store.proposals(chat) if each.id == ident), None)
        return show_unseen(str(found.arguments.get("text", ""))) if found is not None else ""
    return ""


__all__ = ["FirstAnswer", "answered_once", "answers", "goes_with", "is_an_answer", "name_answers", "surely_sent"]

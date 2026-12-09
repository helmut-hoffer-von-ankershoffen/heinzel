"""The self channel: the bound chat adapter's direct messages to the user, for hz's notices and questions (ADR 0160).

A chat adapter may serve `Chat.notify_self` and `Chat.ask_self` besides, or instead of, `messages` and `post`. When the
user switches it on, hz also sends its notices there and also asks there what a Heinzel asks in the app. It is an extra
place, never a replacement: the app shows everything as before, and nothing sent here is lost from it.

`SelfChat` is hz's own trusted view of that adapter, as `Kernel.ai_models` is for the AI engine: it is not a requester's
handle, and modules never get one. It bounds what goes out (one-line context, at most `SELF_OPTIONS` short options,
text cleaned of control and invisible characters, mention syntax made inert) and checks what comes back: an answer's
option must be one that was offered, and every string is cleaned. What the user wrote is still untrusted input, like
anything typed in a head.

`heinzel.kernel.session._self_chat` stays the published path and is this very module: every class and function keeps it
as its `__module__`, a setting made at either path (a test's `monkeypatch`) is seen by both, and a module loaded fresh
beneath a process that held the published module serves that resident namespace.
"""

import logging
import os
import threading
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Literal, cast

from heinzel.services import _resident
from heinzel.services.core._logging import log_event
from heinzel.services.session import _self_chat_text as _text
from heinzel.services.session._self_chat_ledger import MAX_LEDGER as _MAX_LEDGER
from heinzel.services.session._self_chat_ledger import SelfChatLedger as _SelfChatLedger
from heinzel.spec._chat import (
    SELF_CONTEXT_LENGTH,
    SELF_OPTION_LENGTH,
    SELF_OPTIONS,
    Chat,
    PostedMessage,
    SelfAnswer,
    SelfMessage,
)
from heinzel.spec._errors import HeinzelError, NotSupportedError
from heinzel.spec._text import clean_text

_PUBLISHED_MODULE = "heinzel.kernel.session._self_chat"

SelfChatLedger = _SelfChatLedger
MAX_LEDGER = _MAX_LEDGER

CAPABILITY = "chat"
SelfUse = Literal["notifications", "questions"]
"""What the self channel carries, each switched on by itself: hz's notices, and a Heinzel's questions."""
METHOD: dict[SelfUse, str] = {"notifications": "notify_self", "questions": "ask_self"}
"""The `Chat` method each use needs."""
MAX_SELF_TEXT = 3000
"""Longest text hz sends in one self message; longer text is cut with an ellipsis and the app keeps the whole."""
MAX_ANSWER = 32000
"""Longest typed answer taken from chat: what the app's composer lets you send to a Heinzel."""
STATE = "self-chat"
"""The folder under the state directory where what went to chat is kept."""
MAX_TIMEOUT = 3600.0
"""Longest a question waits in chat, in seconds."""
NOTIFY_WAIT = 15.0
"""Longest hz waits for one `notify_self`: a chat that doesn't answer by then costs only that message."""
INERT_AT = "\uff20"
"""The full-width at sign that stands in for `@` in mention syntax: it reads the same and pings nobody."""

logger = logging.getLogger(_PUBLISHED_MODULE)

_BUSY: dict[str, threading.Thread] = {}
"""The call still running per chat adapter, so a hung adapter holds at most one thread (see `bounded`)."""
_BUSY_LOCK = threading.Lock()


@dataclass(frozen=True, slots=True)
class SelfChat:
    """The bound chat adapter's self channel, as far as it serves one; built only for hz's trusted callers."""

    adapter: str
    """The adapter's name, such as `slack`: what settings show as the chat that will be used."""
    notifies: bool
    """Whether it serves `notify_self`."""
    asks: bool
    """Whether it serves `ask_self`."""
    build: Callable[[], object]
    """The adapter itself, built on first use."""
    people: bool = False
    """Whether it serves `message_person` (ADR 0185): one core-composed line to one person, found by email."""

    def serves(self, use: SelfUse) -> bool:
        """Whether it can carry `use`."""
        return self.notifies if use == "notifications" else self.asks

    def notify(self, text: str, *, thread: str | None = None, context: str | None = None) -> SelfMessage:
        """Send `text` to the user's own direct messages; what was sent, with the thread to reply in.

        Raises:
            NotSupportedError: If the adapter doesn't serve `notify_self`.
            HeinzelError: If the adapter's answer isn't a `SelfMessage`, or it doesn't answer in `NOTIFY_WAIT`.
        """
        if not self.notifies:
            raise NotSupportedError(CAPABILITY, "notify_self")
        adapter = cast("Chat", self.build())
        message, handle, label = self_text(text), _handle(thread), self_context(context)
        sent = bounded(lambda: adapter.notify_self(message, thread=handle, context=label), NOTIFY_WAIT, self.adapter)
        if not isinstance(sent, SelfMessage):
            msg = f"The chat adapter {self.adapter} answered notify_self with something other than a SelfMessage."
            raise HeinzelError(msg)
        return SelfMessage(id=clean_text(sent.id), thread=clean_text(sent.thread), url=sent.url)

    def message_person(self, email: str, text: str, *, wait: float = NOTIFY_WAIT) -> PostedMessage | None:
        """Send one line hz composed to the workspace member with address `email`; None when nobody has it (ADR 0185).

        Waits at most `wait` seconds. Trusted core callers only: the text is hz's own, cleaned and made inert here.

        Raises:
            NotSupportedError: If the adapter doesn't serve `message_person`.
            HeinzelError: If the adapter refuses, doesn't answer in time, or answers with something else.
        """
        if not self.people:
            raise NotSupportedError(CAPABILITY, "message_person")
        adapter = cast("Chat", self.build())
        message = self_text(text)
        sent = bounded(lambda: adapter.message_person(email.strip(), message), wait, self.adapter)
        if sent is not None and not isinstance(sent, PostedMessage):
            msg = f"The chat adapter {self.adapter} answered message_person with something other than a PostedMessage."
            raise HeinzelError(msg)
        return sent

    def ask(  # noqa: PLR0913 - the question and its keyword-only knobs, as `Chat.ask_self` takes them
        self,
        question: str,
        *,
        options: Sequence[str] = (),
        timeout: float,
        thread: str | None = None,
        context: str | None = None,
        cancel: threading.Event | None = None,
    ) -> SelfAnswer:
        """Ask in the user's own direct messages and wait, in the caller's thread; never call it on an event loop.

        Returns the answer with `option` checked against `options`: an option that wasn't offered is refused.

        Raises:
            NotSupportedError: If the adapter doesn't serve `ask_self`.
            HeinzelError: If the options or timeout are out of bounds, or the answer isn't a valid `SelfAnswer`.
        """
        if not self.asks:
            raise NotSupportedError(CAPABILITY, "ask_self")
        offered = self_options(options)
        if not 1 <= timeout <= MAX_TIMEOUT:
            msg = f"A question waits in chat between 1 and {MAX_TIMEOUT:.0f} seconds."
            raise HeinzelError(msg)
        adapter = cast("Chat", self.build())
        answer: object = adapter.ask_self(
            self_text(question),
            options=offered,
            timeout=timeout,
            thread=_handle(thread),
            context=self_context(context),
            cancel=cancel,
        )
        return checked_answer(answer, offered, self.adapter)


def checked_answer(answer: object, offered: Sequence[str], adapter: str) -> SelfAnswer:
    """`answer` cleaned: a chosen option is exactly the offered label and nothing else; a typed reply is bounded.

    Raises:
        HeinzelError: If it isn't a `SelfAnswer`, names an option that wasn't offered, or is too long.
    """
    if not isinstance(answer, SelfAnswer):
        msg = f"The chat adapter {adapter} answered ask_self with something other than a SelfAnswer."
        raise HeinzelError(msg)
    if answer.timed_out:
        return SelfAnswer(thread=_cleaned(answer.thread), timed_out=True)
    if answer.option is not None and answer.option not in offered:
        msg = f"The chat adapter {adapter} answered with an option that wasn't offered."
        raise HeinzelError(msg)
    if answer.option is not None:
        return SelfAnswer(thread=_cleaned(answer.thread), text=answer.option, option=answer.option)
    text = clean_text(answer.text).strip()
    if len(text) > MAX_ANSWER:
        msg = f"The chat answer is longer than the {MAX_ANSWER} characters a message to a Heinzel may have."
        raise HeinzelError(msg)
    return SelfAnswer(thread=_cleaned(answer.thread), text=text)


def self_text(text: str) -> str:
    """Validate self-channel text."""
    return _text.self_text(text, limit=MAX_SELF_TEXT, clean_text=clean_text, inert_mentions=inert_mentions)


def self_context(context: str | None) -> str | None:
    """Bound context using the adapter contract."""
    return _text.self_context(context, limit=SELF_CONTEXT_LENGTH, clean_text=clean_text, inert_mentions=inert_mentions)


def self_options(options: Sequence[str]) -> tuple[str, ...]:
    """Validate labels using the adapter contract."""
    return _text.self_options(
        options, count=SELF_OPTIONS, length=SELF_OPTION_LENGTH, clean_text=clean_text, inert_mentions=inert_mentions
    )


def inert_mentions(text: str) -> str:
    """Make mentions inert using the historical public replacement character."""
    return _text.inert_mentions(text, inert_at=INERT_AT)


def _handle(thread: str | None) -> str | None:
    return None if thread is None else (clean_text(thread).strip() or None)


def _cleaned(value: str | None) -> str | None:
    return None if value is None else clean_text(value)


def bounded(call: Callable[[], object], seconds: float, adapter: str) -> object:
    """`call()` in a worker thread, waited for at most `seconds`; a hung adapter keeps only that daemon thread.

    At most one call per adapter is in flight: while an earlier one still runs, a new call is skipped, not started,
    so an adapter that hangs for good holds one thread, not one per message.

    Raises:
        HeinzelError: If an earlier call to `adapter` still runs, or this one doesn't return in time.
        Exception: Whatever `call` raised.
    """
    outcome: list[object] = []
    failure: list[BaseException] = []

    def run() -> None:
        try:
            outcome.append(call())
        except BaseException as exc:  # noqa: BLE001 - handed to the caller below
            failure.append(exc)
        finally:
            with _BUSY_LOCK:
                if _BUSY.get(adapter) is threading.current_thread():
                    del _BUSY[adapter]

    with _BUSY_LOCK:
        running = _BUSY.get(adapter)
        if running is not None and running.is_alive():
            log_event(logger, "self_chat.call.skipped", level=logging.WARNING, adapter=adapter, reason="busy")
            msg = f"The chat adapter {adapter} is still busy with an earlier message; this one was skipped."
            raise HeinzelError(msg)
        worker = threading.Thread(target=run, name="hz-self-chat-call", daemon=True)
        _BUSY[adapter] = worker
        worker.start()
    worker.join(seconds)
    if failure:
        raise failure[0]
    if not outcome:
        msg = f"The chat adapter {adapter} didn't answer within {seconds:.0f} seconds."
        raise HeinzelError(msg)
    return outcome[0]


def process_alive(pid: str) -> bool:
    """Whether the process `pid` still runs; an entry that isn't a process id counts as ended."""
    if not pid.isdigit():
        return False
    try:
        os.kill(int(pid), 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


# The published path re-exports these names.
__all__ = [
    "CAPABILITY",
    "INERT_AT",
    "MAX_ANSWER",
    "MAX_LEDGER",
    "MAX_SELF_TEXT",
    "MAX_TIMEOUT",
    "METHOD",
    "NOTIFY_WAIT",
    "SELF_CONTEXT_LENGTH",
    "SELF_OPTIONS",
    "SELF_OPTION_LENGTH",
    "STATE",
    "_BUSY",
    "_BUSY_LOCK",
    "Chat",
    "HeinzelError",
    "NotSupportedError",
    "SelfAnswer",
    "SelfChat",
    "SelfChatLedger",
    "SelfMessage",
    "SelfUse",
    "bounded",
    "checked_answer",
    "clean_text",
    "inert_mentions",
    "log_event",
    "logger",
    "process_alive",
    "self_context",
    "self_options",
    "self_text",
]

_resident.publish(globals(), _PUBLISHED_MODULE)

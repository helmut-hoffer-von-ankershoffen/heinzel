"""Notices also in chat: the self channel as an extra place a notice reaches you, when you switch it on (ADR 0160).

What pops up in the app (or natively) is also sent to your own direct messages through the bound chat adapter's
`notify_self`: the same notices, at the same time, under the same policy (kinds, quiet mode, working hours, the rate
limit). It never replaces the app: the list keeps every notice, and a failure here never stops one from popping up.

Each notice is sent once. It is claimed in a small ledger under a lock before the adapter is called, so the web
app's process and the daemon's tick never both send it; a failed send is logged, not retried, and a claim whose process
ended mid-send (a tick that finished first) is taken over by the next sender. A Heinzel's notices
share one thread per Heinzel chat, forgotten once that chat no longer exists. Only notices that became due within
`WINDOW` are sent, so switching it on doesn't replay a backlog.
"""

import logging
import os
import time
from collections.abc import Callable
from datetime import datetime, timedelta
from pathlib import Path

from heinzel import Notice, NoticeKind, clean_text
from heinzel.kernel._logging import get_logger, log_event
from heinzel.kernel.session._self_chat import SelfChat, SelfChatLedger, process_alive
from heinzel.services.core._durable_state import StateUnreadableError, refused_once

_EVENTS = get_logger("system.notify")
SENDING = "sending:"
"""A notice claimed by the process whose id follows; if that process ended mid-send, the next sender takes it over."""
FAILED = "failed"
"""A notice the adapter refused: logged, not retried."""
MARK_TRIES = 3
"""How often the mark "sent" is tried when the ledger refuses, a moment apart, before it is kept in memory."""
MARK_PAUSE = 0.2
WINDOW = timedelta(hours=1)
"""Only notices that became due this recently go to chat."""
KIND_LABEL: dict[NoticeKind, str] = {
    NoticeKind.DRAFT: "Draft",
    NoticeKind.FAILED: "Failed run",
    NoticeKind.DOCTOR: "Health",
    NoticeKind.RELEASE: "Release",
    NoticeKind.PLUGIN: "Plugin notice",
    NoticeKind.TEST: "Test",
    NoticeKind.HEINZEL: "Heinzel",
    NoticeKind.CALENDAR: "Calendar",
}
"""The context label of a notice no Heinzel sent: where it comes from, in a word or two."""


def notice_ledger(directory: Path) -> SelfChatLedger:
    """Which notices went to chat (`sent`), and the thread of each Heinzel chat (`threads`)."""
    return SelfChatLedger(directory, "notices", ("sent", "threads"))


CHAT_ROUTE = "/heinzel?chat="
"""How a Heinzel chat's notices are routed in the web app; the rest of the route is the chat's id."""


def forget_chats(ledger: SelfChatLedger, listed: Callable[[], set[str]]) -> int:
    """Drop the threads of Heinzel chats `listed()` (those that exist) no longer lists; other threads stay.

    Only threads kept before the chats are listed can go, so a chat another process creates meanwhile keeps its own;
    nothing is written when nothing goes. How many went.
    """
    if not ledger.path.exists():
        return 0
    with ledger.locked() as state:
        kept = {k for k in state["threads"] if k.startswith(CHAT_ROUTE)}
    if not kept:
        return 0
    chats = listed()
    gone = {k for k in kept if k[len(CHAT_ROUTE) :] not in chats}
    if gone:
        with ledger.locked() as state:
            for key in gone:
                state["threads"].pop(key, None)
    return len(gone)


_UNMARKED: dict[tuple[Path, str], tuple[str, str | None, str | None]] = {}
"""Notices that went out (or failed) but could not be marked: written with the next send, and until then not sent."""


def _mark(ledger: SelfChatLedger, notice_id: str, value: str, thread: tuple[str | None, str | None]) -> None:
    """Mark the notice in the ledger; if the ledger keeps refusing, remember the mark in this process."""
    key = (ledger.path, notice_id)
    for attempt in range(MARK_TRIES):
        try:
            with ledger.locked() as state:
                state["sent"][notice_id] = value
                if thread[0] and thread[1]:
                    state["threads"].setdefault(thread[0], thread[1])
        except StateUnreadableError as refused:
            if attempt + 1 == MARK_TRIES:
                _UNMARKED[key] = (value, *thread)
                refused_once(refused, ledger.path)
            else:
                time.sleep(MARK_PAUSE)
        else:
            _UNMARKED.pop(key, None)
            return


def _flush_marks(ledger: SelfChatLedger) -> None:
    """Write the marks an earlier send could not."""
    for (path, notice_id), (value, key, thread) in list(_UNMARKED.items()):
        if path == ledger.path:
            _mark(ledger, notice_id, value, (key, thread))


def chat_text(notice: Notice, url: str | None) -> str:
    """A notice as one chat message: its title, its body, and where to open it in the app or a terminal."""
    lines = [f"*{notice.title}*"]
    if notice.body:
        lines.append(notice.body)
    lines.append(f"Open in Heinzel: {url}" if url else f"In a terminal: `{notice.command}`")
    return "\n".join(lines)


def chat_context(notice: Notice) -> str:
    """Who the notice comes from: the Heinzel that sent it, else its kind."""
    return notice.helper.name if notice.helper is not None else KIND_LABEL.get(notice.kind, "Heinzel")


def send(
    notices: list[Notice],
    channel: SelfChat,
    ledger: SelfChatLedger,
    now: datetime,
    url: Callable[[Notice], str | None],
) -> int:
    """Send the notices that are due, recent and not sent yet; how many went out. Never raises for a send.

    Each is claimed in the ledger before the adapter is called; after the first failure the rest wait for the next
    call, as the adapter would most likely refuse them too.
    """
    sent = 0
    _flush_marks(ledger)
    mine = SENDING + str(os.getpid())
    for notice in notices:
        if not (notice.popup and notice.resolved_at is None and now - WINDOW <= notice.due <= now):
            continue
        if notice.expires is not None and now >= notice.expires:
            continue
        if (ledger.path, notice.id) in _UNMARKED:
            continue  # it went out, and its mark waits for the ledger
        thread_key = notice.route if notice.helper is not None else None
        with ledger.locked() as state:
            claim = state["sent"].get(notice.id)
            if claim is not None and not (claim.startswith(SENDING) and not process_alive(claim[len(SENDING) :])):
                continue  # sent, failed, or being sent by a process that still runs
            state["sent"][notice.id] = mine
            thread = state["threads"].get(thread_key) if thread_key else None
        try:
            message = channel.notify(chat_text(notice, url(notice)), thread=thread, context=chat_context(notice))
        except Exception as exc:  # noqa: BLE001 - isolation boundary: chat never costs a notice
            _mark(ledger, notice.id, FAILED, (None, None))
            log_event(
                _EVENTS,
                "notify.chat.failed",
                level=logging.WARNING,
                notice_id=notice.id,
                adapter=channel.adapter,
                problem=type(exc).__name__,
                detail=" ".join(clean_text(str(exc)).split())[:200],
            )
            return sent
        _mark(ledger, notice.id, now.isoformat(), (thread_key, message.thread if thread is None else None))
        sent += 1
    return sent

"""A notice that is due now pops up now: the process that recorded it shows it (ADR 0043).

A process that would be started for it takes seconds, and ten or more on a busy computer. The one that recorded the
notice already runs, and as the background service is at work, it may pop up. What it can't show, because an app that
was open a moment ago may do it or because the computer didn't let it, the service's job for notices takes over at once.
A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.system.notify._text",
]

import logging
import threading
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Final

from heinzel import Delivery, NoticeKind, clean_text
from heinzel.kernel._logging import broke, log_event
from heinzel.modules.system.notify._gathered import Gathered
from heinzel.modules.system.notify._text import event_route, silent, with_command
from heinzel.services.core import _start_now

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

    from heinzel import Notice
    from heinzel.modules.system.notify._channels import DaemonState
    from heinzel.modules.system.notify._models import NotifySettings
    from heinzel.modules.system.notify._native import Native
    from heinzel.modules.system.notify._push_support import Background

logger = logging.getLogger(__name__)
JOB: Final = "system.notify:notices"
"""The background service's job that shows what waits (`_waiting`)."""
END_WITHIN: Final = 10.0
"""Seconds a process that is about to end waits for what it sends to chat, and as long for your devices."""
ASK_AGAIN: Final = timedelta(hours=1)
"""A computer that refused a pop-up is asked again this much later, not for every notice."""
MAX_LOG_PROBLEM: Final = 280


class AtOnce(Gathered):
    """The part of the notification service that pops notices up on this computer."""

    if TYPE_CHECKING:
        settings: NotifySettings
        daemon: Callable[[], DaemonState | None]
        _ui_url: Callable[[str], str | None]
        _chat_thread: Background
        _push_thread: Background

        @property
        def notifier(self) -> Native: ...
        def kick_chat(self) -> None: ...
        def kick_push(self) -> None: ...
        def due(self) -> list[Notice]: ...
        def deliver(self, ids: Sequence[str], by: Delivery) -> list[Notice]: ...
        def is_watched(self) -> bool: ...
        def _calendar_permitted(self, by: Delivery | None = None) -> bool: ...
        def _release(self, notices: Sequence[Notice]) -> None: ...

    def at_once(self, kind: NoticeKind | None = None) -> None:
        """Show what is due now, after a notice of `kind` was recorded; never waits for it and never raises.

        A meeting's reminder is popped up by who records it, and a test by who asked for it.
        """
        self.kick_chat()
        self.kick_push()
        if kind in {NoticeKind.CALENDAR, NoticeKind.TEST}:
            return
        state, now = self.store.directory.parent, self._clock()
        if _start_now.at_work(state, now) is None:  # nobody pops up anything now; a service that starts will
            _start_now.ask(state, JOB, now)
            return
        # A process that ends waits for this thread, or its notice would be marked as shown and never seen. Said aloud,
        # as a job runs in a daemon thread, and a thread takes that over from the one that starts it.
        threading.Thread(target=self._show_here, name="hz-notify-pop-up", daemon=False).start()

    def refused_since(self) -> datetime | None:
        """Since when the computer refuses pop-ups, as macOS does until you allow them; None after an hour."""
        refused = self.store.native_refused_at()
        return refused if refused is not None and self._clock() - ASK_AGAIN < refused <= self._clock() else None

    def _show_here(self) -> None:
        try:
            if self.refused_since() is None:
                self.post_due(trying=True)
            if self.settings.native and self.due():
                _start_now.ask(self.store.directory.parent, JOB, self._clock())
        except Exception as exc:  # noqa: BLE001 - isolation boundary: a pop-up never costs the work that recorded it
            log_event(logger, "notify.at_once.failed", level=logging.WARNING, problem=broke(exc))
        for sender in (self._chat_thread, self._push_thread):  # cut off, a message goes twice or not at all
            sender.finish(END_WITHIN)

    def calm(self, notices: "list[Notice]") -> "list[Notice]":
        """The notices for an open app: without their sound when quiet mode was switched on since they were recorded."""
        return [n.model_copy(update={"with_sound": False}) for n in notices] if self.settings.quiet else notices

    def _asked_for_a_sound(self, notice: "Notice") -> bool:
        """Whether its person wants a sound with this one; an older hz in memory knows no such."""
        return getattr(notice, "with_sound", False) is True

    def _sounds(self, notice: "Notice") -> bool:
        """Whether it makes a sound here: for the switch for all or for its own wish, and never in quiet mode."""
        wanted = self.settings.sound or self._asked_for_a_sound(notice)
        return wanted and not self.settings.quiet and not silent(notice)

    def post_due(self, *, trying: bool = False) -> int:
        """Pop up what is due, unless an app shows notices; how many went.

        With `trying` a refusal is not noted: another process may have no desktop where the service's job has one.
        """
        if not self.settings.native or self.is_watched() or self.notifier.name is None:
            return 0
        due = [notice.id for notice in self.due()]
        if not due or ((daemon := self.daemon()) is not None and daemon.paused):  # it may pause while doctor looks
            return 0
        posted = 0
        for ident in due:
            # Claimed before it pops up, under the store's lock, so a web app can't show it meanwhile; one at a time, so
            # the end of this process (an update, a shutdown) costs the pop-up of none that was not yet its turn.
            for notice in self.deliver([ident], Delivery.DAEMON):
                url = self._ui_url(event_route(notice)) if self.notifier.clicks else None
                body = notice.body if url is not None else with_command(notice.body, notice.command)
                if notice.kind is NoticeKind.CALENDAR and (
                    not self._calendar_permitted(Delivery.DAEMON)
                    or (notice.expires is not None and self._clock() >= notice.expires)
                ):
                    self._release([notice])
                    continue
                problem = self.notifier.post(
                    notice.title,
                    body,
                    url=url,
                    helper=notice.helper,
                    sound=self._sounds(notice),
                    ident=notice.id,
                    thread=notice.route,
                )
                if problem is None or not trying:
                    self.store.native_result(self._clock(), problem)
                if problem is not None:
                    log_event(
                        logger,
                        "notify.native.post",
                        level=logging.WARNING,
                        outcome="error",
                        notice_id=notice.id,
                        problem=" ".join(clean_text(problem).split())[:MAX_LOG_PROBLEM],
                    )
                    self._release([notice])
                    return posted  # the next would fail the same way; they wait for the next time
                posted += 1
        return posted

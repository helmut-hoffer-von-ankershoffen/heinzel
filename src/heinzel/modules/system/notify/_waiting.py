"""The background service's look at the notices that wait: it shows them, then says until when nothing is due.

A notice that is due now is popped up by the process that recorded it (`_at_once`). This job shows the others: what
that process could not show, for which it asks the service to start this job at once, what comes due later, and once an
hour what doctor finds and a newer release. The service asks it every five minutes and starts it only when the list
changed or something is due: a process that looked every few minutes would cost more than most jobs (ADR 0043, 0169).
"""

__lazy_modules__ = [
    "heinzel.modules.system.notify",
]

import logging
import time
from datetime import timedelta
from typing import TYPE_CHECKING

from heinzel import JobInactive, NothingDue
from heinzel.modules.system.notify import _policy as policy
from heinzel.modules.system.notify._at_once import ASK_AGAIN, AtOnce

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

    from heinzel.modules.system.notify._push import Pusher

logger = logging.getLogger(__name__)

SEND_FOR = 60.0
"""Seconds the job waits for what goes to chat and to devices before its process ends."""
WAIT_STEP = 0.5
"""Seconds between two looks whether an app still shows notices."""
WAIT_STEPS = 24
"""How often it looks at most: a little longer than an app that said nothing more counts as open."""
LOOK_EVERY = timedelta(hours=1)
"""How often the daemon runs doctor to look for problems no one asked about."""
LOOK_AGAIN = timedelta(minutes=1)
"""How soon it looks again at a problem it found for the first time: what is over by then is told nobody."""


class Waiting(AtOnce):
    """The part of the notification service that the background service's job for notices runs."""

    pause: "Callable[[float], None]" = staticmethod(time.sleep)
    """How it waits for an app; tests replace it."""

    pusher: "Pusher"

    watcher: "Callable[[], int] | None"
    """Looks for what no one asked about and records it; None where nobody looks."""

    if TYPE_CHECKING:

        def post_native(self) -> int: ...

    def look(self) -> int:
        """Run the watcher once an hour (doctor's findings, a newer release); how many notices it reported.

        A minute after it found something for the first time it runs again: only what is still there is told. Its
        failure is logged, never raised: it must not stop due notices from popping up.
        """
        if self.watcher is None:
            return 0
        now = self._clock()
        last = self.store.looked_at()
        every = LOOK_AGAIN if self.store.first_seen() else LOOK_EVERY
        if last is not None and now - every < last <= now:
            return 0
        self.store.looked(now)
        try:
            return self.watcher()
        except Exception:
            logger.exception("looking for doctor's findings failed")
            return 0

    def stood(self, problems: "Sequence[str]") -> set[str]:
        """Those of `problems` that an earlier look found too; a look counts from when it began (`look`)."""
        return self.store.stood(self.store.looked_at() or self._clock(), problems, LOOK_AGAIN)

    def _wait_for_app(self) -> None:
        """While something is due, wait until an app that said it shows notices says so again, or didn't for too long.

        One that was just closed says nothing more, and without this wait its notice would wait for the next slot.
        """
        before = self.store.watched_at()
        for _ in range(WAIT_STEPS):
            if not self.is_watched() or self.store.watched_at() != before or not self.due():
                return
            self.pause(WAIT_STEP)

    def show_waiting(self) -> int | JobInactive | NothingDue:
        """Pop up what is due; how many went, or why none did and until when that holds."""
        store, posted, refused = self.store, 0, self.refused_since()
        if refused is None:
            self._wait_for_app()
            posted = self.post_native()
        else:  # not asked again for every notice; chat and your devices get theirs
            self.kick_chat()
            self.kick_push()
        now = self._clock()
        for sender in (self._chat_thread, self._push_thread):
            sender.finish(SEND_FOR)
        if posted:
            return posted  # the list is another one now: the next run sees what is left
        if refused is None and self.settings.native and self.notifier.name is not None and self.due():
            if store.native_problem() is not None and not self.is_watched():
                return JobInactive(reason="The computer did not show them; the next run tries again.")
            return JobInactive(reason="An open app shows them, or the background service is paused.")
        notices = store.read()
        moments = [notice.due for notice in notices if notice.popup and notice.due > now]
        shown = [at for notice in notices if (at := notice.delivered_at) and now - policy.RATE_WINDOW < at <= now]
        waits = any(n.popup and n.delivered_by is None and n.resolved_at is None and n.due <= now for n in notices)
        if shown and waits:
            moments.append(min(shown) + policy.RATE_WINDOW)  # the hour's limit holds them back until then
        if refused is not None:
            moments.append(refused + ASK_AGAIN)
        elif (looked := store.looked_at()) is not None:
            moments.append(looked + (LOOK_AGAIN if store.first_seen() else LOOK_EVERY))
        if (again := self.pusher.again_at(now)) is not None:
            moments.append(again)
        why = (
            "No notice waits." if refused is None else "The computer refuses Heinzel's notifications; doctor says why."
        )
        return NothingDue(
            result=JobInactive(reason=why), until=min(moments, default=None), unless=(store.path, store.native_path)
        )

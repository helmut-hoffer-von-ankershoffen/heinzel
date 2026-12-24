"""The background service's look at the notices that wait: it shows them, then says until when nothing is due.

The resident service runs no tick, and only a tick, and the meeting reminders, showed notices (ADR 0043, 0169). This
job starts when the list changed, when a notice comes due, and once an hour for doctor's findings and a newer release:
a process that looked every few minutes would cost more than most jobs.
"""

__lazy_modules__ = [
    "heinzel.modules.system.notify",
]

from datetime import timedelta
from typing import TYPE_CHECKING

from heinzel import JobInactive, NothingDue
from heinzel.modules.system.notify import _policy as policy
from heinzel.modules.system.notify._gathered import Gathered

if TYPE_CHECKING:
    from heinzel import Notice
    from heinzel.modules.system.notify._models import NotifySettings
    from heinzel.modules.system.notify._native import Native
    from heinzel.modules.system.notify._push_support import Background

SEND_FOR = 60.0
"""Seconds the job waits for what goes to chat and to devices before its process ends."""
LOOK_EVERY = timedelta(hours=1)
"""How often the daemon runs doctor to look for problems no one asked about."""


class Waiting(Gathered):
    """The part of the notification service that the background service's job for notices runs."""

    _chat_thread: "Background"
    _push_thread: "Background"

    if TYPE_CHECKING:
        settings: NotifySettings

        @property
        def notifier(self) -> Native: ...
        def post_native(self) -> int: ...
        def kick_chat(self) -> None: ...
        def kick_push(self) -> None: ...
        def due(self) -> list[Notice]: ...
        def is_watched(self) -> bool: ...

    def show_waiting(self) -> int | JobInactive | NothingDue:
        """Pop up what is due; how many went, or why none did and until when that holds."""
        store, now, posted = self.store, self._clock(), 0
        refused = store.native_refused_at()
        refusing = refused is not None and now - LOOK_EVERY < refused <= now  # as macOS does until you allow it
        if refusing:  # asked again once an hour, not for every notice; chat and your devices get theirs
            self.kick_chat()
            self.kick_push()
        else:
            posted = self.post_native()
        for sender in (self._chat_thread, self._push_thread):
            sender.finish(SEND_FOR)
        if posted:
            return posted  # the list is another one now: the next run sees what is left
        if not refusing and self.settings.native and self.notifier.name is not None and self.due():
            if store.native_problem() is not None and not self.is_watched():
                return JobInactive(reason="The computer did not show them; the next run tries again.")
            return JobInactive(reason="An open app shows them, or the background service is paused.")
        notices = store.read()
        moments = [notice.due for notice in notices if notice.popup and notice.due > now]
        shown = [at for notice in notices if (at := notice.delivered_at) and now - policy.RATE_WINDOW < at <= now]
        waits = any(n.popup and n.delivered_by is None and n.resolved_at is None and n.due <= now for n in notices)
        if shown and waits:
            moments.append(min(shown) + policy.RATE_WINDOW)  # the hour's limit holds them back until then
        if (looked := refused if refusing else store.looked_at()) is not None:
            moments.append(looked + LOOK_EVERY)
        why = "The computer refuses Heinzel's notifications; doctor says why." if refusing else "No notice waits."
        return NothingDue(
            result=JobInactive(reason=why), until=min(moments, default=None), unless=(store.path, store.native_path)
        )

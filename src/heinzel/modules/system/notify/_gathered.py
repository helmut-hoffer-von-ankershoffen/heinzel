"""One pop-up for the notices that came during a pause of the background service."""

__lazy_modules__ = [
    "heinzel.modules.system.notify",
]

import logging
from collections.abc import Callable
from datetime import datetime
from typing import TYPE_CHECKING

from heinzel import Notice, NoticeKind
from heinzel.kernel._logging import broke, log_event
from heinzel.modules.system.notify import _resolve
from heinzel.modules.system.notify._consent import Consent

if TYPE_CHECKING:
    from heinzel.modules.system.notify._store import Store

logger = logging.getLogger(__name__)
HELD = "it came during a pause of the background service"
"""Why such a notice is in the list only."""


class Gathered(Consent):
    """The part of the notification service that keeps the end of a pause from popping up everything at once."""

    store: "Store"
    _clock: Callable[[], datetime]

    def gather(self, since: datetime) -> int:
        """As `Notifications.gather`: only the newest pops up; one alone, an urgent one and a reminder stay as is.

        So does one that ends or resolves by itself: it may never pop up, and it would take the others with it.
        """
        now = self._clock()

        def mark(notices: list[Notice]) -> int:
            waiting = [
                index
                for index, notice in enumerate(notices)
                if notice.popup
                and notice.delivered_by is None
                and notice.resolved_at is None
                and not notice.urgent
                and notice.kind is not NoticeKind.CALENDAR
                and notice.expires is None
                and _resolve.condition(notice) is None
                and since <= notice.at
                and notice.due <= now
            ]
            for index in waiting[:-1]:
                notices[index] = notices[index].model_copy(update={"popup": False, "held": HELD})
            if more := len(waiting[:-1]):
                newest = notices[waiting[-1]]
                notices[waiting[-1]] = newest.model_copy(
                    update={"body": f"{newest.body} {more} more came during the pause.".lstrip()}
                )
            return more

        try:
            return self.store.change(now, mark)
        except OSError as exc:
            log_event(logger, "notify.store.gather_failed", level=logging.WARNING, problem=broke(exc))
            return 0

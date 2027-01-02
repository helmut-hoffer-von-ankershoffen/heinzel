"""Where a notice comes: on the phone, here, or both, and what is pushed to the devices (ADR 0176, 0206).

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.system.notify._push_claims",
    "heinzel.modules.system.notify._text",
]

import logging
from typing import TYPE_CHECKING

from heinzel import Delivery, HeinzelError, NoticeKind
from heinzel.kernel._logging import get_logger, log_event
from heinzel.modules.system.notify._push_claims import seen
from heinzel.modules.system.notify._text import event_route

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence
    from datetime import datetime

    from heinzel import Notice
    from heinzel.modules.system.notify._models import NotifySettings
    from heinzel.modules.system.notify._push import PushDevice, Pusher
    from heinzel.modules.system.notify._push_payload import GrantOffer
    from heinzel.modules.system.notify._store import Store

_EVENTS = get_logger("system.notify")


class Places:
    """The part of the notification service that knows the person's other devices."""

    if TYPE_CHECKING:
        pusher: Pusher
        store: Store
        push_feature: Callable[[], bool]
        _clock: Callable[[], datetime]
        _refresh_chat_settings: Callable[[], NotifySettings] | None
        _refresh_settings: Callable[[], NotifySettings]

        def offer(self, notice: Notice, device: PushDevice) -> GrantOffer | None: ...
        def is_watched(self) -> bool: ...
        def sync_push(self) -> None: ...
        def deliver(self, ids: Sequence[str], by: Delivery) -> list[Notice]: ...

    def _push_settings(self) -> "NotifySettings | None":
        """The settings if pushes may go out now (feature and switch on, not quiet); None otherwise. Never raises."""
        try:
            if not self.push_feature():
                return None
            settings = (self._refresh_chat_settings or self._refresh_settings)()
        except Exception as exc:  # noqa: BLE001 - isolation boundary: a push never costs a notice
            log_event(_EVENTS, "notify.push.unavailable", level=logging.WARNING, problem=type(exc).__name__)
            return None
        return settings if settings.enabled and settings.push and not settings.quiet else None

    def post_push(self) -> int:
        """Push the due notices to the registered devices, and clear the ones shown since; how many pushes went.

        First brings the relay's routes in line with the setting: registered when on, removed when off.
        """
        self.sync_push()
        settings = self._push_settings()
        if settings is None:
            return 0
        try:
            notices = sorted(self.store.read(), key=lambda notice: notice.id)
        except (OSError, ValueError):
            return 0
        self.pusher.clear(notices, seen, self._clock())
        if self.is_watched():  # the open web app shows them, but not on the phone, where a person may want them
            notices = [notice for notice in notices if notice.where in {"phone", "both"}]
        pushed, to_mac = self.pusher.send(notices, settings.pushes, event_route, self._clock(), self.offer)
        if to_mac:
            self.deliver(to_mac, Delivery.DAEMON)  # the Mac app showed it: the daemon's notifier doesn't again
        return pushed

    def reaches_a_phone(self) -> bool | None:
        """Whether a Heinzel's notice can go to an iPhone or iPad as things are set now."""
        try:
            if not self.push_feature():
                return False
            settings = (self._refresh_chat_settings or self._refresh_settings)()
            wants = settings.wants(NoticeKind.HEINZEL) and settings.pushes(NoticeKind.HEINZEL)
            return wants and self.pusher.has_a_phone()
        except (HeinzelError, OSError, ValueError):
            return None

    def is_for_the_phone(self, notice: "Notice") -> bool:
        """Whether it is left to the phone alone; when no push has gone or can go now, it comes here."""
        if notice.where != "phone" or (settings := self._push_settings()) is None:
            return False
        return self.pusher.leaves_to_phone(notice, settings.pushes, self._clock())

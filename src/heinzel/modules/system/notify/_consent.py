"""Whether the person's settings, as they are now, want a kind of notice."""

import logging
from typing import TYPE_CHECKING

from heinzel.kernel._logging import log_event

if TYPE_CHECKING:
    from collections.abc import Callable

    from heinzel import NoticeKind
    from heinzel.modules.system.notify._models import NotifySettings
    from heinzel.modules.system.notify._policy import Hours

logger = logging.getLogger(__name__)


class Consent:
    """The part of the notification service that answers what is wanted, read from the files at every question."""

    settings: "NotifySettings"
    hours: "Hours"
    _refresh_settings: "Callable[[], NotifySettings]"
    _refresh_hours: "Callable[[], Hours]"

    def enabled(self, kind: "NoticeKind") -> bool:
        """Read current user consent; configuration failures fail closed."""
        try:
            self.settings = self._refresh_settings()
            self.hours = self._refresh_hours()
            return self.settings.wants(kind)
        except Exception:  # noqa: BLE001 - unreadable consent cannot authorize a background read
            logger.warning("notification settings unavailable")
            return False

    def quiet_now(self) -> bool | None:
        """Whether the person silenced popups, or None when their settings are unreadable."""
        try:
            return self._refresh_settings().quiet
        except Exception:  # noqa: BLE001 - unreadable consent makes no promise
            return None

    def switched_off(self, kind: "NoticeKind") -> bool:
        """As `Notifications.switched_off`: settings that can't be read now may say yes once they can."""
        try:
            return not self._refresh_settings().wants(kind)
        except Exception as exc:  # noqa: BLE001 - whatever kept them from being read may be over in a moment
            log_event(logger, "notify.settings.unreadable", level=logging.WARNING, problem=type(exc).__name__)
            return False

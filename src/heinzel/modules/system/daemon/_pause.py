"""The background service's local kill switch: `hz system daemon pause` and `resume` (ADR 0020, 0169)."""

__lazy_modules__ = [
    "heinzel.modules.system.daemon._models",
    "heinzel.modules.system.daemon._runtime",
]

import logging
from datetime import datetime
from typing import TYPE_CHECKING

from heinzel import HeinzelError, Notifications
from heinzel.kernel._logging import broke, log_event
from heinzel.modules.system.daemon._models import Toggled
from heinzel.modules.system.daemon._runtime import lock, write_private

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from heinzel import Kernel

logger = logging.getLogger(__name__)


class Pausing:
    """`pause`, `resume` and `paused` of DaemonService: a file in its state folder, which every process sees."""

    if TYPE_CHECKING:
        state_dir: Path
        _kernel: Kernel
        _clock: Callable[[], datetime]

        def _handover_pending(self) -> bool: ...
        def _nudged[T](self, answer: T) -> T: ...

    @property
    def paused(self) -> bool:
        """Whether the local kill switch is on."""
        return (self.state_dir / "paused").exists()

    def pause(self) -> Toggled:
        """Turn the local kill switch on: no job starts until `resume`, and the resident ones end."""
        if not self.paused:  # a second pause keeps when the first began
            write_private(self.state_dir / "paused", self._clock().isoformat())
        return self._nudged(Toggled(paused=True))

    def resume(self) -> Toggled:
        """Turn the local kill switch off under the lifecycle lock.

        Raises:
            HeinzelError: If the lifecycle is busy or requires recovery.
        """
        with lock(self.state_dir / "lifecycle.lock") as acquired:
            if not acquired or self._handover_pending():
                msg = "The daemon lifecycle is changing or requires recovery."
                raise HeinzelError(msg)
            self._gather_notices()
            (self.state_dir / "paused").unlink(missing_ok=True)
        return self._nudged(Toggled(paused=False))

    def _gather_notices(self) -> None:
        """Let the notices that came during the pause pop up as one; a failure only costs that."""
        try:
            since = (self.state_dir / "paused").read_text(encoding="utf-8")
            if since and self._kernel.provides(Notifications):  # an hz from before 24 December 2026 wrote no time
                self._kernel.resolve(Notifications).gather(datetime.fromisoformat(since))
        except FileNotFoundError:
            return
        except Exception as exc:  # noqa: BLE001 - isolation boundary: notices never keep the service paused
            log_event(logger, "daemon.pause.notices_not_gathered", level=logging.WARNING, error=broke(exc))

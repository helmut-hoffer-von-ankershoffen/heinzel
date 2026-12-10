"""The threads and the feature switch beside the push ledger (ADR 0176)."""

__lazy_modules__ = [
    "heinzel.modules.system.notify._push",
]

import threading
from collections.abc import Callable
from pathlib import Path

from heinzel import Config, HeinzelError, Settings
from heinzel.kernel import KERNEL_SECTION, feature_enabled
from heinzel.modules.system.notify._push import FEATURE


class Background:
    """Runs a job in a thread, one at a time; a call while it runs makes it run once more."""

    def __init__(self) -> None:
        """Nothing runs until `kick`."""
        self._busy = threading.Lock()
        self._again = threading.Event()

    def kick(self, job: Callable[[], object]) -> None:
        """Run `job` in the background, never waiting for it."""
        self._again.set()
        if not self._busy.acquire(blocking=False):
            return

        def run() -> None:
            try:
                while self._again.is_set():
                    self._again.clear()
                    job()
            finally:
                self._busy.release()

        threading.Thread(target=run, name="hz-notify-push", daemon=True).start()


def user_feature() -> bool:
    """Whether the person's own files switch `push_notices` on; a project's hz.toml can't. Off when unreadable."""
    try:
        settings = Config.load(Path.home()).settings(Settings, KERNEL_SECTION)
    except (HeinzelError, OSError, ValueError):
        return False
    return feature_enabled(settings, FEATURE)

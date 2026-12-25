"""The threads that send to chat and to devices, and the feature switch beside the push ledger (ADR 0160, 0176)."""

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

    def __init__(self, name: str = "hz-notify-push") -> None:
        """Nothing runs until `kick`; `name` is the thread's, which hz up to 0.9.98 left to this class."""
        self._name = name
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

        threading.Thread(target=run, name=self._name, daemon=True).start()

    def finish(self, seconds: float) -> bool:
        """Wait for what was kicked, as a process that ends next must: cut off, a message goes twice or not at all."""
        if done := self._busy.acquire(timeout=seconds):
            self._busy.release()
        return done


def user_feature() -> bool:
    """Whether the person's own files switch `push_notices` on; a project's hz.toml can't. Off when unreadable."""
    try:
        settings = Config.load(Path.home()).settings(Settings, KERNEL_SECTION)
    except (HeinzelError, OSError, ValueError):
        return False
    return feature_enabled(settings, FEATURE)

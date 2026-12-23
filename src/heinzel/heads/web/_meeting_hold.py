"""Whether a meeting countdown is on screen, so that neither the Mac app nor this server is restarted under it.

The countdown, its pop-up and its Join button belong to the app. hz knows when they show: it serves the same countdown
object to the app (`_attention`). From ten minutes before a meeting starts or ends until the countdown is over or
answered, an automatic update waits, and so does a restart nobody asked for.
"""

import threading
from collections.abc import Callable
from functools import partial
from typing import TYPE_CHECKING

from heinzel._adapter_system import SYSTEM_CLOCK
from heinzel.heads.web._attention import countdown

if TYPE_CHECKING:
    from heinzel.kernel import _head_view
    from heinzel.services.core._attention_models import AttentionRead

AHEAD = 10 * 60
"""Seconds before a start or an end from which the app stays."""
AFTER = 15 * 60
"""Seconds after a start or an end until which its countdown can still be on screen. hz ends each one itself before
that; the limit is for what was read last when the calendar can't be read any more."""
GIVE_UP = 120.0
"""Seconds after which a first look that never came back counts as failed."""
LOOK_AGAIN = 20.0
"""Seconds for which one look at the calendar answers the page, which asks every two seconds."""
LONGEST = 2 * 60 * 60.0
"""Seconds of holding after which only what `counts` at that moment still holds: on a day of short meetings that nobody
answers, one countdown follows the other until the evening."""
UNASKED = 45 * 60.0
"""Seconds without a question after which holding begins anew."""
LAST_STEP = 2 * 60
"""Seconds after its target at which a countdown takes its last step. What stays up then only says how late it is."""


def on_screen(read: "AttentionRead", now: float) -> bool:
    """Whether the countdown in `read` is on screen at `now`, or will be within `AHEAD`.

    An answered one (joined, declined, ended), one the person skipped and a meeting far from its steps don't count.
    """
    item = read.object
    if item is None or item.done is not None or item.skip:
        return False
    steps = [step for step in (item.target, item.next_start, item.runs_until) if step is not None]
    return any(step - AHEAD <= now < step + AFTER for step in steps)


def counts(read: "AttentionRead", now: float) -> bool:
    """Whether a countdown counts or an invitation's card is up at `now`: the least that holds a restart off."""
    item = read.object
    if item is None or item.done is not None or item.skip:
        return read.invitation is not None
    steps = [step for step in (item.target, item.next_start, item.runs_until) if step is not None]
    return any(step - AHEAD <= now < step + LAST_STEP for step in steps)


class MeetingHold:
    """Asks hz for the countdown at most every `LOOK_AGAIN` seconds, and never lets a slow calendar block a page."""

    def __init__(self, read: Callable[[], "AttentionRead | None"]) -> None:
        """`read` answers with the countdown, None where there is none; it may raise and may take long."""
        self._read = read
        self._lock = threading.Lock()
        self._looking: threading.Thread | None = None
        self._began = 0.0
        self._looked: float | None = None
        self._known = False
        self._sure = False
        """Whether the last look came back with an answer."""
        self._last: AttentionRead | None = None
        self._holds_since: float | None = None
        self._asked = 0.0

    def __call__(self, wait: float = 1.0) -> bool:
        """Whether the app must stay now, waiting at most `wait` seconds for a new look.

        A look that is not back yet, or failed, leaves what was known before: its times still hold. Before the first
        answer nobody knows, so the app stays; a look that fails or takes longer than `GIVE_UP` ends that, so a broken
        calendar never blocks updates. After `LONGEST` of holding, the next minute in which nothing `counts` ends it.
        """
        now = SYSTEM_CLOCK.monotonic()
        if not self._holds(wait):
            self._holds_since = None
            return False
        if self._holds_since is None or now - self._asked >= UNASKED:
            self._holds_since = now
        self._asked = now
        long = self._known and self._last is not None and now - self._holds_since >= LONGEST
        return not long or self._last is None or counts(self._last, SYSTEM_CLOCK.now().timestamp())

    def _holds(self, wait: float) -> bool:
        """The same without the limit."""
        with self._lock:
            now = SYSTEM_CLOCK.monotonic()
            if self._looking is None and (self._looked is None or now - self._looked >= LOOK_AGAIN):
                self._began = now
                self._looking = threading.Thread(target=self._look, name="hz-meeting-hold", daemon=True)
                self._looking.start()
            looking = self._looking
        if looking is not None:
            looking.join(wait)
        if not self._known:
            return SYSTEM_CLOCK.monotonic() - self._began < GIVE_UP
        return self._last is not None and on_screen(self._last, SYSTEM_CLOCK.now().timestamp())

    def none_near(self, wait: float = 8.0) -> bool:
        """Whether hz knows that no meeting runs or starts soon, for a restart no page asked for.

        Unlike the hold, which no broken calendar may keep up for good, it takes what it can't read for a meeting.
        """
        held, read = self._holds(wait), self._last
        if held or not self._sure or read is None or read.unread is not None or read.running is not None:
            return False
        now = SYSTEM_CLOCK.now().timestamp()
        return all(now < item.start - AHEAD for item in (read.coming, read.asked) if item is not None)

    def _look(self) -> None:
        self._sure = False
        try:
            self._last = self._read()
            self._sure = True
        except Exception:  # noqa: BLE001, S110 - whatever the calendar's adapter raises: the last answer stands
            pass
        finally:
            with self._lock:
                self._known = True
                self._looked = SYSTEM_CLOCK.monotonic()
                self._looking = None


def meeting_hold(kernel: "_head_view.HeadKernel") -> MeetingHold:
    """The hold for this server's owner; never one while the countdown is switched off."""
    return MeetingHold(partial(countdown, kernel))

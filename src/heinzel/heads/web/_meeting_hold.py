"""Whether a meeting countdown is on screen, so that neither the Mac app nor this server is restarted under it.

The countdown, its pop-up and its Join button belong to the app. hz knows when they show: it serves the same countdown
object to the app (`_attention`). From ten minutes before a meeting starts or ends until the countdown is over or
answered, an automatic update waits, and so does a restart nobody asked for. Someone who comes back to a Mac that slept
is asked about afresh: what the calendar said before the sleep lets neither go.
"""

import math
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
OUTDATED = 45 * 60.0
"""Seconds after which an old answer says nothing any more: it names the next meeting an hour ahead, and `AHEAD` of a
meeting the app stays."""

LONGEST = 2 * 60 * 60.0
"""Seconds of holding after which only what `counts` at that moment still holds: on a day of short meetings that nobody
answers, one countdown follows the other until the evening."""
UNASKED = 45 * 60.0
"""Seconds without a question after which holding begins anew."""
LAST_STEP = 2 * 60
"""Seconds after its target at which a countdown takes its last step. What stays up then only says how late it is."""


def on_screen(read: "AttentionRead", now: float, looked: float | None = None) -> bool:
    """Whether the countdown in `read` is on screen at `now`, or will be within `AHEAD`.

    An answered one (joined, declined, ended), one the person skipped and a meeting far from its steps don't count.
    A longer way there counts from the time to leave until the start. `looked` is when `read` was made: a meeting it
    named as the next or running one had no countdown yet if that was earlier than `AHEAD` of it.
    """
    item = read.object
    own = [] if item is None else [step for step in (item.target, item.next_start, item.runs_until) if step is not None]
    named = [read.coming.start if read.coming else None, read.running.end if read.running else None]
    later = [step for step in named if step is not None and looked is not None and looked < step - AHEAD]
    steps = [step for step in later if step not in own]
    if item is not None and item.done is None and not item.skip:
        if item.go_at is not None and item.next_start is not None and item.go_at - AHEAD <= now < item.next_start:
            return True
        steps += own
    return any(step - AHEAD <= now < step + AFTER for step in steps)


def counts(read: "AttentionRead", now: float) -> bool:
    """Whether a countdown counts or an invitation's card is up at `now`: the least that holds a restart off."""
    item = read.object
    if item is None or item.done is not None or item.skip:
        return read.invitation is not None
    steps = [step for step in (item.target, item.next_start, item.runs_until) if step is not None]
    return any(step - AHEAD <= now < step + LAST_STEP for step in steps)


class _Mark:
    """A moment on both clocks: the monotonic one stands still while the Mac sleeps, the other one can be set."""

    def __init__(self) -> None:
        self._monotonic, self._wall = SYSTEM_CLOCK.monotonic(), SYSTEM_CLOCK.now().timestamp()

    def age(self) -> float:
        """Seconds since then, with those the Mac slept; a clock that was set makes it older, never younger."""
        now = _Mark()
        return max(now._monotonic - self._monotonic, abs(now._wall - self._wall))


class MeetingHold:
    """Asks hz for the countdown at most every `LOOK_AGAIN` seconds, and never lets a slow calendar block a page."""

    def __init__(self, read: Callable[[], "AttentionRead | None"]) -> None:
        """`read` answers with the countdown, None where there is none; it may raise and may take long."""
        self._read = read
        self._lock = threading.Lock()
        self._looking: threading.Thread | None = None
        self._began = 0.0
        self._looked: _Mark | None = None
        self._known = False
        self._last: tuple[AttentionRead | None, float] = None, 0.0
        """The last answer, and when its look began."""
        self._holds_since: _Mark | None = None
        self._asked: _Mark | None = None

    def __call__(self, wait: float = 1.0) -> bool:
        """Whether the app must stay now, waiting at most `wait` seconds for a new look.

        A look that is not back yet, or failed, leaves what was known before: its times still hold. Before the first
        answer nobody knows, so the app stays, and so it is again once that answer is `OUTDATED`, as after a night's
        sleep. A look that fails or takes longer than `GIVE_UP` ends that, so a broken calendar never blocks updates.
        After `LONGEST` of holding, the next minute in which nothing `counts` ends it.
        """
        if not self._holds(wait):
            self._holds_since = None
            return False
        if self._holds_since is None or self._asked is None or self._asked.age() >= UNASKED:
            self._holds_since = _Mark()
        self._asked = _Mark()
        last, _ = self._last
        long = self._known and last is not None and self._holds_since.age() >= LONGEST
        return not long or last is None or counts(last, SYSTEM_CLOCK.now().timestamp())

    def _holds(self, wait: float) -> bool:
        """The same without the limit."""
        with self._lock:
            age = math.inf if self._looked is None else self._looked.age()
            if self._known and age >= OUTDATED:
                self._known, self._began = False, SYSTEM_CLOCK.monotonic()
            if self._looking is None and age >= LOOK_AGAIN:
                self._began = SYSTEM_CLOCK.monotonic()
                self._looking = threading.Thread(target=self._look, name="hz-meeting-hold", daemon=True)
                self._looking.start()
            looking = self._looking
        if looking is not None:
            looking.join(wait)
        last, looked = self._last
        if last is not None and on_screen(last, SYSTEM_CLOCK.now().timestamp(), looked):
            return True
        return not self._known and SYSTEM_CLOCK.monotonic() - self._began < GIVE_UP

    def _look(self) -> None:
        began = SYSTEM_CLOCK.now().timestamp()
        try:
            self._last = self._read(), began
        except Exception:  # noqa: BLE001, S110 - whatever the calendar's adapter raises: the last answer stands
            pass
        finally:
            with self._lock:
                self._known = True
                self._looked = _Mark()
                self._looking = None


def meeting_hold(kernel: "_head_view.HeadKernel") -> MeetingHold:
    """The hold for this server's owner; never one while the countdown is switched off."""
    return MeetingHold(partial(countdown, kernel))

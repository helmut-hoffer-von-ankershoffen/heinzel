"""Login probes, run once for everyone who asks within a few seconds.

`claude auth status` and `codex login status` each start a CLI (a Node.js start, seconds on a busy machine). The
doctor, the AI access list and the settings sections all ask for them in one page load, so asked one by one they
queued up: the doctor view stayed on "Loading" for 20 seconds and more. One probe per key now serves every caller
within `TTL` seconds, and callers that arrive while it runs wait for that one run instead of starting their own.
"""

import threading
import time
from collections.abc import Callable
from typing import cast

TTL = 15.0
"""How long an answer is reused, in seconds: long enough for one page load, short enough that a sign-in shows soon."""

_lock = threading.Lock()
_keyed: dict[str, threading.Lock] = {}
_answers: dict[str, tuple[float, object]] = {}


def remembered[R](key: str, probe: Callable[[], R], *, clock: Callable[[], float] = time.monotonic) -> R:
    """The answer of `probe` for `key`: the one still fresh, or a new run that concurrent callers share."""
    with _lock:
        gate = _keyed.setdefault(key, threading.Lock())
    with gate:  # one run per key; the others wait here and then find its answer
        found = _answers.get(key)
        if found is not None and clock() - found[0] < TTL:
            return cast("R", found[1])
        answer = probe()
        _answers[key] = (clock(), answer)
        return answer


def forget() -> None:
    """Drop every remembered answer, after a sign-in or sign-out and between tests."""
    with _lock:
        _answers.clear()

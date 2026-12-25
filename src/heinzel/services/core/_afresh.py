"""Whether a person asked for this answer afresh: they pulled the page down or pressed Refresh.

A source that keeps its last answer for a while reads anew then. The web app says so in a header of its own.
`Cache-Control: no-cache` cannot tell it: a browser adds that to every read it keeps nothing of, such as each poll.
"""

import contextlib
import time
from collections.abc import Generator
from contextvars import ContextVar

HEADER = "x-heinzel-afresh"

_asked_at: ContextVar[float | None] = ContextVar("hz_asked_afresh", default=None)


@contextlib.contextmanager
def asking_afresh(asked: bool) -> Generator[None]:
    """Answer one call as asked for afresh just now, or not.

    Yields:
        Nothing; what held before holds again when the call completes.
    """
    token = _asked_at.set(time.monotonic() if asked else None)
    try:
        yield
    finally:
        _asked_at.reset(token)


def asked_afresh(*, since: float | None = None) -> bool:
    """Whether a person asked for a new answer, so a kept one won't do: they pulled the page down or pressed Refresh.

    A plugin that keeps an answer for a while asks this before it gives the kept one:

        if kept and time.monotonic() - kept.at < 240 and not asked_afresh(since=kept.at):
            return kept.answer

    False for the reads a page makes by itself, and outside the app: on the command line, in a job, for an agent. It
    holds for the call that is answered now, not in threads it starts.

    Args:
        since: The `time.monotonic()` at which the kept answer was read. An answer read after the person asked is new
            enough, so whoever asked meanwhile shares it. None: whether they asked at all.
    """
    at = _asked_at.get()
    return at is not None and (since is None or since < at)

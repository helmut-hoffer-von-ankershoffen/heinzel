"""Whether a person asked for this answer afresh: they pulled the page down or pressed Refresh.

A source that keeps its last answer for a moment reads anew then. The web app says so in a header of its own.
`Cache-Control: no-cache` cannot tell it: a browser adds that to every read it keeps nothing of, such as each poll.
"""

import contextlib
from collections.abc import Generator
from contextvars import ContextVar

HEADER = "x-heinzel-afresh"

_afresh: ContextVar[bool] = ContextVar("hz_asked_afresh", default=False)


@contextlib.contextmanager
def asking_afresh(asked: bool) -> Generator[None]:
    """Answer one call as asked for afresh, or not.

    Yields:
        Nothing; what held before holds again when the call completes.
    """
    token = _afresh.set(asked)
    try:
        yield
    finally:
        _afresh.reset(token)


def asked_afresh() -> bool:
    """Whether a person asked for a new answer just now, so a kept one won't do."""
    return _afresh.get()

"""Why a message got no answer, kept for whoever looks at its chat next.

The page that sent the message hears why it failed. Another tab, or the same chat on another device, reads only the
recorded turn, and a turn that never began has no record of a reason. So the process that answers keeps the sentence.
It is no part of the journal: it is gone when hz starts again, and then the chat says only that there was no answer.

A file of its own, which no published hz has loaded (ADR 0180).
"""

import threading
from collections import OrderedDict
from collections.abc import Generator
from contextlib import contextmanager
from typing import Final

from heinzel import HeinzelError

MOST: Final = 200
"""The latest ones; an older message says only that it was not answered."""

_lock = threading.Lock()
_kept: OrderedDict[tuple[str, str], str] = OrderedDict()


@contextmanager
def why_kept(session: str, request: str) -> Generator[None]:
    """Keep why this answer fails, in hz's own words; one that comes takes the reason of an earlier try away.

    Raises:
        HeinzelError: As the answer does.
    """
    with _lock:
        _kept.pop((session, request), None)
    try:
        yield
    except HeinzelError as failed:
        if not getattr(failed, "busy", False):  # something else works in this chat: its turn comes, nothing failed
            with _lock:
                _kept[session, request] = str(failed)
                while len(_kept) > MOST:
                    _kept.popitem(last=False)
        raise


def why_unanswered(session: str, request: str) -> str:
    """The sentence kept for this message; empty when there is none. The caller has checked whose chat it is."""
    with _lock:
        return _kept.get((session, request), "")

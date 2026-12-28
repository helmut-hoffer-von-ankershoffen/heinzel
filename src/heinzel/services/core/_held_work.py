"""Work that goes on after the call that began it: whoever updates or ends this process has to know of it.

A head that must know while work runs sets `WORK` for the call (the web head's automatic updates, ADR 0116). Work on a
thread of its own takes it along: the head counts it like the call itself, and a server that stops waits for it, within
the seconds a stop or a restart has. The work itself learns from `Progress.ending` that it should come to an end.

A file of its own, which no published hz has loaded (ADR 0180).
"""

import contextvars
import threading
from collections.abc import Callable
from typing import Final

WORK: contextvars.ContextVar[tuple[Callable[[], None], Callable[[], None]] | None] = contextvars.ContextVar(
    "hz_stream_work", default=None
)
"""Called with the start and the end of work, in its worker thread, which can outlive the request that began it."""
_lock: Final = threading.Lock()
_running: Final = set[threading.Thread]()


def hold() -> Callable[[], None]:
    """Tell the head that work starts (`WORK`); the function that says it ended."""
    held = WORK.get()
    if held is None:
        return lambda: None
    held[0]()
    return held[1]


def go_on(work: Callable[[], None], name: str) -> threading.Thread | None:
    """Run `work` on a thread of its own, in the context of this call; it is held from now on until it ends.

    None when this process can't begin another thread: nothing runs then, and nothing is held.
    """
    context, release = contextvars.copy_context(), hold()

    def over() -> None:
        release()
        with _lock:
            _running.discard(thread)

    def run() -> None:
        try:
            context.run(work)
        finally:
            over()

    # Not a daemon: Python itself waits for it when the process ends in any other way.
    thread = threading.Thread(target=run, name=name)
    with _lock:
        _running.add(thread)
    try:
        thread.start()
    except RuntimeError:
        over()
        return None
    return thread


def running() -> bool:
    """Whether any of it still runs."""
    with _lock:
        return bool(_running)


def wait() -> None:
    """Wait for all of it; whoever stops the process has a deadline of its own."""
    with _lock:
        threads = list(_running)
    for thread in threads:
        thread.join()

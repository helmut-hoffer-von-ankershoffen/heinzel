"""Marks of the running work that go along into the threads and thread pool tasks it starts.

A context variable ends at a thread: a new one starts with an empty context, and a pool's worker runs whatever is
submitted. So work that something is forbidden to (a click's capabilities, a chat's settings and installs) would lose
that by handing it to a thread. What `follow` names goes along: `Thread.start` gives the new thread the marks of the
context that starts it, for its whole life (a `Timer` is a thread); `ThreadPoolExecutor.submit` gives each task, and
`Future.add_done_callback` each callback, the marks of the context that hands it over, None included. A pool that does
not run its tasks as plain calls on its threads (an `InterpreterPoolExecutor`) is left alone: its work runs in another
interpreter. Work without a mark pays one context variable read per mark and thread start, and one small call per task.

Two ways are not followed: a pool's initializer, since a worker thread itself is never marked, whoever started it, and
work left in a queue for a thread that runs already.
"""

import threading
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from contextvars import ContextVar
from functools import partial
from typing import Any

type Marks = list[tuple[ContextVar[Any], Any]]

_followed: list[ContextVar[Any]] = globals().get("_followed") or []
"""The variables that go along; kept across a reload of this module, as is `_submitting`."""
_submitting: ContextVar[bool] = globals().get("_submitting") or ContextVar("hz_pool_submitting", default=False)
"""True while a thread pool takes a task in this context: the worker it may start then is not marked."""


def follow(variable: ContextVar[Any]) -> None:
    """Take `variable` along from now on; its default must be None, which is no mark."""
    if variable not in _followed:
        _followed.append(variable)


def _marks() -> Marks:
    """The marks of this context, None included."""
    return [(variable, variable.get()) for variable in _followed]


def _carried[**P, R](marks: Marks, call: Callable[P, R], /, *args: P.args, **kwargs: P.kwargs) -> R:
    """Run `call` under the marks of the context that handed it over, whatever the running thread carries itself."""
    tokens = [(variable, variable.set(mark)) for variable, mark in marks]
    try:
        return call(*args, **kwargs)
    finally:
        for variable, token in tokens:
            variable.reset(token)


def _wire() -> None:
    """Wire it into `Thread.start`, `ThreadPoolExecutor.submit` and `Future.add_done_callback`, once per process."""
    start, submit, add = threading.Thread.start, ThreadPoolExecutor.submit, Future[Any].add_done_callback
    if getattr(start, "hz_marks_follow", False):
        return

    plain = ThreadPoolExecutor.prepare_context.__func__  # type: ignore[attr-defined]  # a classmethod's function

    def marked_start(thread: threading.Thread) -> None:
        marks = [(variable, mark) for variable, mark in _marks() if mark is not None]
        if marks and not _submitting.get():
            setattr(thread, "run", partial(_carried, marks, thread.run))  # noqa: B010 - the instance, not the class
        start(thread)

    def marked_submit(pool: ThreadPoolExecutor, fn: Callable[..., Any], /, *args: Any, **kwargs: Any) -> Any:  # noqa: ANN401 - forwards a task
        token = _submitting.set(True)  # the only thread a pool starts in here is its own worker
        try:
            if getattr(type(pool).prepare_context, "__func__", None) is not plain:
                return submit(pool, fn, *args, **kwargs)
            return submit(pool, _carried, _marks(), fn, *args, **kwargs)
        finally:
            _submitting.reset(token)

    def marked_add(future: Future[Any], fn: Callable[[Future[Any]], object]) -> None:
        marks = _marks()
        add(future, lambda done: _carried(marks, fn, done))

    setattr(marked_start, "hz_marks_follow", True)  # noqa: B010 - a marker on the function
    setattr(threading.Thread, "start", marked_start)  # noqa: B010 - replaces the method for every thread
    setattr(ThreadPoolExecutor, "submit", marked_submit)  # noqa: B010 - replaces the method for every pool
    setattr(Future, "add_done_callback", marked_add)  # noqa: B010 - replaces the method for every future


_wire()

__all__ = ["follow"]

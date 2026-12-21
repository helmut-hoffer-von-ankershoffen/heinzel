"""The label sites' one entry to process activity sampling (ADR 0184).

A connector call, an operation, a job and a head request say what runs on the current thread; the supervisor credits a
job child's CPU time. They call the functions here, which forward to the installed recorder. Until the sampler installs
one, and whenever the kill switch `[hz] activity_sampling` is off, the recorder does nothing and costs one call.

    from heinzel.services.core import _activity_recorder as activity

    with activity.label("connector", "github", plugin="heinzel-github"):
        ...
"""

import inspect
import threading
from collections.abc import AsyncIterator, Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import AbstractContextManager, nullcontext
from contextvars import ContextVar
from functools import partial
from typing import TYPE_CHECKING, Any

from pydantic_core import to_jsonable_python

from heinzel.services.install._receipt_pins import CORE_DISTRIBUTION
from heinzel.spec._activity import ActivityRecorder, BucketKey, BucketKind, HeadName
from heinzel.spec._errors import HeinzelError

if TYPE_CHECKING:
    from heinzel.spec._lets import OperationLet

__all__ = ["NullRecorder", "clicked", "credit", "head", "install", "label", "operation", "recorder", "running"]

_NOTHING: AbstractContextManager[None] = nullcontext()
"""One shared context that does nothing; `nullcontext` may be entered again and again, also on several threads."""


class NullRecorder:
    """Records nothing: the recorder before the sampler starts and when sampling is switched off."""

    def label(self, kind: BucketKind, name: str, plugin: str | None = None) -> AbstractContextManager[None]:
        """Nothing to charge."""
        del kind, name, plugin
        return _NOTHING

    def head(self, name: HeadName) -> AbstractContextManager[None]:
        """Nothing to charge."""
        del name
        return _NOTHING

    def credit(self, bucket: BucketKey, cpu_seconds: float) -> None:
        """Nothing to add."""
        del bucket, cpu_seconds


_recorder: ActivityRecorder = NullRecorder()


def recorder() -> ActivityRecorder:
    """The recorder in use."""
    return _recorder


def install(new: ActivityRecorder) -> ActivityRecorder:
    """Use `new` from now on and return the one it replaces, so a test or a stopping sampler can put it back."""
    global _recorder
    previous, _recorder = _recorder, new
    return previous


def label(kind: BucketKind, name: str, plugin: str | None = None) -> AbstractContextManager[None]:
    """Charge the current thread's CPU time to this bucket while the block runs; an inner label wins."""
    return _recorder.label(kind, name, plugin)


def head(name: HeadName) -> AbstractContextManager[None]:
    """Charge the current thread's CPU time to this head while the block runs."""
    return _recorder.head(name)


def credit(bucket: BucketKey, cpu_seconds: float) -> None:
    """Add CPU time measured elsewhere, such as a job's child process tree, to `bucket` now."""
    _recorder.credit(bucket, cpu_seconds)


_owners: dict[str, tuple[str, str | None]] = {}
"""`distribution:module` owners as an operation bucket's name and plugin, parsed once each."""

_click: ContextVar[str | None] = globals().get("_click") or ContextVar("hz_click_operation", default=None)
"""The name of the click operation this context runs for or descends from, else None (ADR 0186).

Kept across a reload of this module, so a thread marked before it resets the variable it set.
"""
_submitting: ContextVar[bool] = globals().get("_submitting") or ContextVar("hz_pool_submitting", default=False)
"""True while a thread pool takes a task in this context: the worker it may start then is not marked."""


def clicked() -> str | None:
    """Why a capability may not be used here, or None: this context runs a click or descends from one.

    The mark lives in the context alone, so work that descends from no click is never refused, whatever else runs.
    A thread started from a marked context and a task submitted to a thread pool from one carry it for good, also
    after the click returned (`_inherit`).
    """
    mark = _click.get()
    return f"{mark} runs on a click, so it" if mark else None


def operation(owner: str | None) -> AbstractContextManager[None]:
    """Charge the current thread's CPU time to the module that owns the running operation or job.

    `owner` is `distribution:module`, as the kernel records each operation's and job's function; a core module has no
    plugin. `Kernel.call` runs this on every call, so it costs a dict lookup before the label's own two. It never
    touches the click mark: a run inside a click, or on a thread a click started, stays a click's.
    """
    return _label(owner)


def _carried[**P, R](mark: str | None, call: Callable[P, R], /, *args: P.args, **kwargs: P.kwargs) -> R:
    """Run `call` under the mark of the context that handed it over, whatever the running thread carries itself."""
    token = _click.set(mark)
    try:
        return call(*args, **kwargs)
    finally:
        _click.reset(token)


def _inherit() -> None:
    """Make the click mark follow the work a click starts: new threads and thread pool tasks, once per process.

    A new thread starts with an empty context and a pool worker runs whatever is submitted, so without this a click
    would lose its mark by starting a thread. `Thread.start` from a marked context marks the new thread for its whole
    life (a `Timer` is a thread); `ThreadPoolExecutor.submit` gives each task the mark of the context that submitted
    it, None included. A pool's worker thread itself is never marked, so its initializer and the callbacks of its
    futures run unmarked, whoever started it. A pool that does not run its tasks as plain calls on its threads (an
    `InterpreterPoolExecutor`) is left alone: its work runs in another interpreter. A caller with no mark pays one
    context variable read per thread start and one small call per task.
    """
    start, submit = threading.Thread.start, ThreadPoolExecutor.submit
    if getattr(start, "hz_click_inherits", False):
        return

    plain = ThreadPoolExecutor.prepare_context.__func__  # type: ignore[attr-defined]  # a classmethod's function

    def marked_start(thread: threading.Thread) -> None:
        if (mark := _click.get()) is not None and not _submitting.get():
            setattr(thread, "run", partial(_carried, mark, thread.run))  # noqa: B010 - the instance, not the class
        start(thread)

    def marked_submit(pool: ThreadPoolExecutor, fn: Callable[..., Any], /, *args: Any, **kwargs: Any) -> Any:  # noqa: ANN401 - forwards a task
        token = _submitting.set(True)  # the only thread a pool starts in here is its own worker
        try:
            if getattr(type(pool).prepare_context, "__func__", None) is not plain:
                return submit(pool, fn, *args, **kwargs)
            return submit(pool, _carried, _click.get(), fn, *args, **kwargs)
        finally:
            _submitting.reset(token)

    setattr(marked_start, "hz_click_inherits", True)  # noqa: B010 - a marker on the function
    setattr(threading.Thread, "start", marked_start)  # noqa: B010 - replaces the method for every thread
    setattr(ThreadPoolExecutor, "submit", marked_submit)  # noqa: B010 - replaces the method for every pool


_inherit()


def _label(owner: str | None) -> AbstractContextManager[None]:
    if owner is None:
        return _NOTHING
    parsed = _owners.get(owner)
    if parsed is None:
        distribution, _, module = owner.partition(":")
        parsed = _owners[owner] = (module or owner, None if distribution == CORE_DISTRIBUTION else distribution)
    return _recorder.label("operation", *parsed)


def running[R](operation: "OperationLet", call: Callable[[], R]) -> R:
    """Run `call` for `operation`; a click (ADR 0186) is marked while it runs and may use no capability.

    A click's result is turned into plain data inside the mark, so nothing lazy that it carries runs after: a
    generator, iterator or awaitable is refused.

    Raises:
        HeinzelError: If a click operation returns something lazy or not plain data.
    """
    if operation.consent != "click":
        return call()
    token = _click.set(operation.name)
    try:
        result = call()
        if isinstance(result, Iterator | AsyncIterator) or inspect.isawaitable(result):
            msg = f"{operation.name} runs on a click and returned something lazy; return plain data"
            raise HeinzelError(msg)
        try:
            return to_jsonable_python(result)  # type: ignore[no-any-return]
        except ValueError as error:
            msg = f"{operation.name} runs on a click and returned something that is not plain data"
            raise HeinzelError(msg) from error
    finally:
        _click.reset(token)

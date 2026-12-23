"""The label sites' one entry to process activity sampling (ADR 0184).

A connector call, an operation, a job and a head request say what runs on the current thread; the supervisor credits a
job child's CPU time. They call the functions here, which forward to the installed recorder. Until the sampler installs
one, and whenever the kill switch `[hz] activity_sampling` is off, the recorder does nothing and costs one call.

    from heinzel.services.core import _activity_recorder as activity

    with activity.label("connector", "github", plugin="heinzel-github"):
        ...
"""

import inspect
from collections.abc import AsyncIterator, Callable, Iterator
from contextlib import AbstractContextManager, nullcontext
from contextvars import ContextVar
from typing import TYPE_CHECKING

from pydantic_core import to_jsonable_python

from heinzel.services.core._followed_marks import follow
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
follow(_click)


def clicked() -> str | None:
    """Why a capability may not be used here, or None: this context runs a click or descends from one.

    The mark lives in the context alone, so work that descends from no click is never refused, whatever else runs.
    A thread started from a marked context and a task submitted to a thread pool from one carry it for good, also
    after the click returned (`_followed_marks`).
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

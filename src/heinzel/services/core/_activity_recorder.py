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
from collections.abc import AsyncIterator, Callable, Generator, Iterator
from contextlib import AbstractContextManager, contextmanager, nullcontext
from contextvars import ContextVar
from typing import TYPE_CHECKING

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

_FREE = ""
"""The mark of a run that is no click: `Kernel.call` sets it, so work with no mark at all is known as a stray."""
_click: ContextVar[str | None] = ContextVar("hz_click_operation", default=None)
"""None: no run marked here; `_FREE`: a run that is no click; otherwise the name of the click operation running."""
_clicks = 0
_clicks_lock = threading.Lock()


def clicked() -> str | None:
    """Why a capability may not be used here, or None: a click runs in this context, or one runs and this is a stray.

    A stray is work with no mark that a thread or pool started without copying the context; while any click runs in
    the process it fails closed, so that a click can't reach a capability from another thread (ADR 0186).
    """
    mark = _click.get()
    if mark:
        return f"{mark} runs on a click, so it"
    if mark is None and _clicks:
        return "A click is running, and this work is not marked as its own run, so it"
    return None


def operation(owner: str | None) -> AbstractContextManager[None]:
    """Mark a run, and charge the current thread's CPU time to the module that owns the running operation or job.

    `owner` is `distribution:module`, as the kernel records each operation's and job's function; a core module has no
    plugin. `Kernel.call` runs this on every call, so it costs a dict lookup before the label's own two. A run inside
    a click stays a click; any other run is marked free.
    """
    return _marked(_label(owner))


@contextmanager
def _marked(label_: AbstractContextManager[None]) -> Generator[None]:
    token = _click.set(_FREE) if _click.get() is None else None
    try:
        with label_:
            yield
    finally:
        if token is not None:
            _click.reset(token)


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
    global _clicks  # noqa: PLW0603 - a process-wide count of click runs in progress
    token = _click.set(operation.name)
    with _clicks_lock:
        _clicks += 1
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
        with _clicks_lock:
            _clicks -= 1
        _click.reset(token)

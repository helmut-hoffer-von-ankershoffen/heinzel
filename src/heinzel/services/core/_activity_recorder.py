"""The label sites' one entry to process activity sampling (ADR 0184).

A connector call, an operation, a job and a head request say what runs on the current thread; the supervisor credits a
job child's CPU time. They call the functions here, which forward to the installed recorder. Until the sampler installs
one, and whenever the kill switch `[hz] activity_sampling` is off, the recorder does nothing and costs one call.

    from heinzel.services.core import _activity_recorder as activity

    with activity.label("connector", "github", plugin="heinzel-github"):
        ...
"""

from contextlib import AbstractContextManager, nullcontext

from heinzel.spec._activity import ActivityRecorder, BucketKey, BucketKind, HeadName

__all__ = ["NullRecorder", "credit", "head", "install", "label", "recorder"]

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

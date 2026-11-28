"""Recording what AI runs spent: the `UsageLog` a module provides, when one does (ADR 0057).

`heinzel.kernel.ai._ai` re-exports `record_usage` under its published path; the entry and the log contract are
declarations in `heinzel.spec._ai_access`.
"""

from typing import Protocol

from heinzel.spec._ai_access import UsageEntry, UsageLog

_PUBLISHED_MODULE = "heinzel.kernel.ai._ai"


class _Injector(Protocol):
    """What recording needs of the kernel: whether a type is provided, and its instance."""

    def provides(self, kind: object) -> bool: ...

    def resolve[T](self, kind: type[T]) -> T: ...


def record_usage(kernel: _Injector, entry: UsageEntry) -> None:
    """Record `entry` when a module provides the usage log; nothing happens when none does (the `ai` module is off)."""
    if kernel.provides(UsageLog):
        kernel.resolve(UsageLog).record(entry)


record_usage.__module__ = _PUBLISHED_MODULE

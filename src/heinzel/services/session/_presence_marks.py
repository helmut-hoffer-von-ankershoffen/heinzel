"""Every head notes that hz was used today before it runs an operation for someone (ADR 0081).

The daemon head doesn't: the OS starts its ticks, nobody used hz. What is kept, and that it never costs an
operation, is the `Presence` provider's business; this only makes sure a failure there never reaches the caller.

`heinzel.kernel.session._presence_marks` stays the published path: both functions keep it as their `__module__` and
read `Presence`, `CurrentUser`, `HeinzelError` and `mark_presence` on it when they run. A process that held those
types before a wheel swap therefore keeps resolving its own registrations and catching its own errors, and setting one
there (a test's `monkeypatch`) still applies. This module imports nothing of Heinzel's at load time.
"""

import logging
import sys
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from heinzel.spec import _kernel_view

_PUBLISHED_MODULE = "heinzel.kernel.session._presence_marks"

log = logging.getLogger(_PUBLISHED_MODULE)


def _defaults() -> dict[str, Any]:
    """This tree's names, for when the published path isn't loaded."""
    from heinzel.services.core._identity import CurrentUser  # noqa: PLC0415 - only without the published path
    from heinzel.spec._errors import HeinzelError  # noqa: PLC0415
    from heinzel.spec._session_contracts import Presence  # noqa: PLC0415

    return {"CurrentUser": CurrentUser, "HeinzelError": HeinzelError, "Presence": Presence}


def _published(name: str) -> Any:  # noqa: ANN401 - a type or function the published path holds
    """`name` on the published path when it is loaded, else this tree's: read on every call."""
    published = sys.modules.get(_PUBLISHED_MODULE)
    if published is not None and name in vars(published):
        return vars(published)[name]
    return mark_presence if name == "mark_presence" else _defaults()[name]


def mark_presence(kernel: "_kernel_view.KernelView", module: str) -> None:
    """Tell the kernel's `Presence`, if a module provides one, that an operation of `module` runs now."""
    presence = _published("Presence")
    if not kernel.provides(presence):
        return
    try:
        kernel.resolve(presence).mark(module)
    except Exception:
        log.debug("noting presence failed", exc_info=True)


def mark_authenticated_presence(kernel: "_kernel_view.KernelView", module: str) -> None:
    """Note activity only when a trusted head authenticated the caller, excluding daemon contexts."""
    try:
        identity = kernel.resolve(_published("CurrentUser")).context()
    except _published("HeinzelError"):
        return
    if identity.authentication != "daemon":
        _published("mark_presence")(kernel, module)


mark_presence.__module__ = _PUBLISHED_MODULE
mark_authenticated_presence.__module__ = _PUBLISHED_MODULE

__all__ = ["log", "mark_authenticated_presence", "mark_presence"]

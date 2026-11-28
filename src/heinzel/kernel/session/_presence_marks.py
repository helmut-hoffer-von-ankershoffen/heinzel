"""Every head notes that hz was used today before it runs an operation for someone (ADR 0081).

The daemon head doesn't: the OS starts its ticks, nobody used hz. What is kept, and that it never costs an
operation, is the `Presence` provider's business; this only makes sure a failure there never reaches the caller.
In the kernel so that a Heinzel's direct tools (ADR 0162) note it exactly as the heads do.

This is the published path: both functions live in `heinzel.services.session._presence_marks`, keep this module as
their `__module__` and read `Presence`, `CurrentUser`, `HeinzelError` and `mark_presence` here when they run. These come
from the kernel paths a process held before a wheel swap, so its registrations and errors stay its own.
"""

import logging

from heinzel.kernel._errors import HeinzelError
from heinzel.kernel._identity import CurrentUser
from heinzel.kernel.session._presence import Presence
from heinzel.services.session import _presence_marks as _marks

log = _marks.log
mark_presence = _marks.mark_presence
mark_authenticated_presence = _marks.mark_authenticated_presence

__all__ = [
    "CurrentUser",
    "HeinzelError",
    "Presence",
    "log",
    "logging",
    "mark_authenticated_presence",
    "mark_presence",
]

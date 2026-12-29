"""How a notice goes out with what the service of notices in memory knows of it.

A file of its own, which no published hz has loaded (ADR 0180): `_job_notice` of an older hz, still
in memory after an update, lacks it.
"""

from collections.abc import Callable
from functools import partial
from inspect import signature
from typing import Any

from heinzel import Notifications


def emitter(notifications: Notifications, **more: str | bool | None) -> Callable[..., bool]:
    """How a notice goes out; the service of an older hz still in memory may know no order, no place and no sound."""
    emit = notifications.emit_once
    known = signature(emit).parameters
    said: dict[str, Any] = {name: value for name, value in more.items() if value and name in known}
    return partial(emit, **said)

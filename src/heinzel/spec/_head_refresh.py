"""After an update, each installed long-running head reports whether it now runs the installed version (ADR 0116).

An update replaces the tool folder, but a process that started before it keeps running the code it imported. The
updater asks every head it knows through this port, after the installation change is complete and no mutation is
pending: the head restarts through its own owned path and reports the version its live process loaded. The updater
never claims a head runs the new version without that observation.

`heinzel.kernel._head_refresh` stays the published path and is this very module: every class and function keeps it as
its `__module__`, a setting made at either path (a test's `monkeypatch`) is seen by both, and a module loaded fresh
beneath a process that held the published module serves that resident namespace.
"""

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from pydantic import Field

from heinzel.spec._model import BaseModel
from heinzel.spec._published import publish_namespace as _publish_namespace

HeadName = Literal["daemon", "web", "notifier", "desktop"]
HeadState = Literal["verified", "pending", "failed", "not-installed", "self"]


class HeadRefresh(BaseModel):
    """What one installed head runs after an update; only `verified` is evidence of the target version."""

    head: HeadName = Field(description="The installed head: daemon, web, notifier or desktop.")
    status: HeadState = Field(
        description="verified: its live process reported the target version; pending: requested, not yet observed; "
        "failed: it reported another version or could not restart; not-installed: nothing to refresh; self: the "
        "process that ran the update hosts this head and restarts itself afterwards."
    )
    version: str | None = Field(default=None, description="The version its live process reported, when observed.")
    detail: str = Field(default="", description="What happened, and the command that checks or finishes it.")
    before: str | None = Field(default=None, description="The version it ran before the update, when it was asked.")
    restarted: bool | None = Field(default=None, description="Whether the update restarted it; none if not asked.")
    was_running: bool | None = Field(default=None, description="The desktop app only: whether it was open before.")
    reopened: bool | None = Field(default=None, description="The desktop app only: whether it was quit and reopened.")
    variant: Literal["native", "electron"] | None = Field(
        default=None, description="The desktop app only: native or electron, from its bundle id; none if unknown."
    )


@dataclass(frozen=True, slots=True)
class WebHeadRefresh:
    """Restart the owned persistent web service into the installed version and observe its replacement.

    `refresh(target)` never raises: every outcome is a `HeadRefresh`. Only the module that owns the web service
    provides it; the updater resolves it by type, so neither imports the other.
    """

    refresh: Callable[[str], HeadRefresh]
    recovery_ready: Callable[[Path], bool] | None = None
    recover: Callable[[], object] | None = None
    """Finish a launcher change a sleep or shutdown interrupted, before the update changes anything; it raises with
    the command that finishes it when it can't."""


@dataclass(frozen=True, slots=True)
class NotifierHeadRefresh:
    """Refresh an existing native notifier from the installed Core package without launching it."""

    refresh: Callable[[Path | None], HeadRefresh | None]
    """Pass the new installation's site-packages, or None when already running the installed code."""


# The kernel path stays the home of every class and function (pickles, resident processes).
_publish_namespace(globals(), "heinzel.kernel._head_refresh")

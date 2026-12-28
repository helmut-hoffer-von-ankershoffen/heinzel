"""The `runtime` health check: the owned web backend serves the installed version."""

__lazy_modules__ = ["heinzel.modules.system.lifecycle._web_models"]

from collections.abc import Callable
from pathlib import Path

from packaging.version import InvalidVersion, Version

from heinzel import Check, Status
from heinzel.kernel._desktop_app import DesktopApp
from heinzel.kernel._desktop_update_failure import desktop_update_failure, may_replace_app
from heinzel.kernel._desktop_update_promise import update_on_quit_promised
from heinzel.modules.system.lifecycle._web_models import WebStatus
from heinzel.services.core import _github_limit
from heinzel.services.core._desktop_update_settled import (
    DesktopUpdateSettled,
    app_did_not_start,
    desktop_update_settled,
)
from heinzel.services.install._channels import without_app
from heinzel.services.install._receipt_pins import CorePin

VAIN_TRIES = 3
"""An app update that failed so often in a row doesn't mend itself, though it is still tried once a day."""


def runtime_checks(
    status: Callable[[], WebStatus], installed: str | Path | None, version: str | None = None
) -> list[Check]:
    """The finding: the owned service serves the installed version.

    An hz 0.9.66 that has replaced its files gives its tool folder in that place, and its version after it.
    """
    return [_service(status(), version or str(installed))]


def desktop_app_checks(
    installed: str, app: DesktopApp | None, home: Path, *, automatic: bool = True, pin: CorePin | None = None
) -> list[Check]:
    """The finding when the app stayed behind, or came and did not start; else none.

    It stays behind when its update failed, or when `pin` holds hz. `automatic`: automatic updates are on, and nothing
    holds hz. Off, the app isn't updated by itself either.
    """
    if app is None or app.version is None or without_app(installed):
        return []
    if app.version == installed:
        return _not_started(app_did_not_start(home, installed))
    if not may_replace_app(Path(app.path)):
        return [
            Check(
                name="runtime: desktop app",
                status=Status.DEGRADED,
                detail=f"the desktop app is still {app.version}, not {installed}: another account installed it, "
                "and this one may not replace it",
                fix="Run `hz app install` from that account, or ask an administrator of this Mac",
                cause="The Heinzel app, installed from another account, is out of date",
                remedy="In that account, update it under Settings, Updates",
            )
        ]
    if (settled := desktop_update_settled(home, installed)) is not None:
        return [_settled(app, settled, automatic=automatic)]
    failure = desktop_update_failure(home, installed)
    if failure is None:
        return _held(app, pin, installed, home)
    next_try = _github_limit.clock(failure.next_try)
    again = f" (hz tries again on its own after {next_try})" if automatic else ""
    mends = automatic and failure.tries < VAIN_TRIES
    return [
        Check(
            name="runtime: desktop app",
            status=Status.DEGRADED,
            detail=f"the desktop app is still {app.version}, not {installed}: {failure.reason}{again}",
            fix="Run `hz app install --restart`",
            cause="The Heinzel app couldn't be updated",
            remedy=None if mends else "Update the app under Settings, Updates",
            by_itself=f"Heinzel tries again by itself after {next_try}" if mends else None,
        )
    ]


def _older(app: DesktopApp, installed: str) -> bool:
    try:
        return app.variant is not None and Version(app.version or "") < Version(installed)
    except InvalidVersion:
        return False


def _held(app: DesktopApp, pin: CorePin | None, installed: str, home: Path) -> list[Check]:
    """The app that nothing brings along, because hz is pinned: only automatic updates do that by themselves.

    An open app that an update promised to replace when it is quit is not left behind.
    """
    if pin is None or not _older(app, installed) or update_on_quit_promised(home):
        return []
    why = "installed from a file or folder" if pin.kind == "local" else "pinned"
    stays = f"the desktop app is still {app.version}, not {installed}: this hz is {why}, so nothing updates its app"
    return [
        Check(
            name="runtime: desktop app",
            status=Status.DEGRADED,
            detail=stays,
            fix="Run `hz app install --restart`; once a newer release is out, `hz system update` says how to get it",
            cause="The Heinzel app is older, and nothing updates it by itself",
            remedy="Update the app under Settings, Updates",
        )
    ]


def _not_started(told: str) -> list[Check]:
    """The app of this version is the one here and did not start; no button in Heinzel brings another."""
    if not told:
        return []
    return [
        Check(
            name="runtime: desktop app",
            status=Status.DEGRADED,
            detail=" ".join(told.splitlines()),
            fix="Try it again with `hz app open`",
            cause="The new Heinzel app didn't start on this Mac",
            remedy="Open it again from the Applications folder",
        )
    ]


def _settled(app: DesktopApp, settled: DesktopUpdateSettled, *, automatic: bool) -> Check:
    """The app of this version is not tried again by itself: it did not start here, or needs a newer macOS."""
    stays = f"the desktop app stays at {app.version}: {settled.reason}"
    if settled.macos is not None:
        again = " (it is updated once macOS is)" if automatic else ""
        return Check(name="runtime: desktop app", status=Status.UP, detail=f"{stays}{again}")
    again = " (hz tries its next version by itself)" if automatic else ""
    return Check(
        name="runtime: desktop app",
        status=Status.DEGRADED,
        detail=f"{stays}{again}",
        fix="Try this one again with `hz app install --restart`",
        cause="The new Heinzel app didn't start, so the one before stays",
        remedy="Try it again under Settings, Updates",
    )


def _service(observed: WebStatus, installed: str) -> Check:
    name = "runtime: one backend"
    if not observed.installed:
        return Check(
            name=name,
            status=Status.UP,
            detail="no web service installed; the desktop apps install it on first launch (`hz ui attach`)",
        )
    if not observed.ready:
        return Check(
            name=name,
            status=Status.DEGRADED,
            detail=observed.problem or "the owned web service is installed but not ready",
            fix="Run `hz system doctor fix`"
            if observed.problem and ("migration" in observed.problem or "transition" in observed.problem)
            else "Inspect it: `hz ui status`; `hz ui attach` starts it",
            cause="Heinzel's web service isn't ready",
        )
    if observed.version != installed:
        return Check(
            name=name,
            status=Status.DEGRADED,
            detail=f"the web service serves {observed.version}, but {installed} is installed",
            fix="Run `hz system doctor fix` (or `hz ui restart`) to restart it into the installed version",
            cause="Heinzel was updated, but an older version is still running",
        )
    return Check(name=name, status=Status.UP, detail=f"pid {observed.pid} on port {observed.port} serves {installed}")

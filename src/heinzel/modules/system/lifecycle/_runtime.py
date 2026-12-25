"""The `runtime` health check: the owned web backend serves the installed version."""

__lazy_modules__ = ["heinzel.modules.system.lifecycle._web_models"]

from collections.abc import Callable
from pathlib import Path

from heinzel import Check, Status
from heinzel.kernel._desktop_app import DesktopApp
from heinzel.kernel._desktop_update_failure import desktop_update_failure, may_replace_app
from heinzel.modules.system.lifecycle._web_models import WebStatus
from heinzel.services.core import _github_limit
from heinzel.services.core._desktop_update_settled import app_did_not_start, desktop_update_settled
from heinzel.services.install._channels import without_app


def runtime_checks(
    status: Callable[[], WebStatus], installed: str | Path | None, version: str | None = None
) -> list[Check]:
    """The finding: the owned service serves the installed version.

    An hz 0.9.66 that has replaced its files gives its tool folder in that place, and its version after it.
    """
    return [_service(status(), version or str(installed))]


def desktop_app_checks(installed: str, app: DesktopApp | None, home: Path) -> list[Check]:
    """The finding when the app stayed behind because its update failed, or came and did not start; else none."""
    if app is None or app.version is None or without_app(installed):
        return []
    if app.version == installed:
        told = " ".join(app_did_not_start(home, installed).splitlines())
        fix = "Try it again with `hz app open`"
        return [Check(name="runtime: desktop app", status=Status.DEGRADED, detail=told, fix=fix)] if told else []
    if not may_replace_app(Path(app.path)):
        return [
            Check(
                name="runtime: desktop app",
                status=Status.DEGRADED,
                detail=f"the desktop app is still {app.version}, not {installed}: another account installed it, "
                "and this one may not replace it",
                fix="Run `hz app install` from that account, or ask an administrator of this Mac",
            )
        ]
    if (settled := desktop_update_settled(home, installed)) is not None:
        again = "hz tries its next version by itself" if settled.macos is None else "it is updated once macOS is"
        return [
            Check(
                name="runtime: desktop app",
                status=Status.DEGRADED if settled.macos is None else Status.UP,
                detail=f"the desktop app stays at {app.version}: {settled.reason} ({again})",
                fix="Try this one again with `hz app install --restart`" if settled.macos is None else "",
            )
        ]
    failure = desktop_update_failure(home, installed)
    if failure is None:
        return []
    again = f"hz tries again on its own after {_github_limit.clock(failure.next_try)}"
    return [
        Check(
            name="runtime: desktop app",
            status=Status.DEGRADED,
            detail=f"the desktop app is still {app.version}, not {installed}: {failure.reason} ({again})",
            fix="Run `hz app install --restart`",
        )
    ]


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
        )
    if observed.version != installed:
        return Check(
            name=name,
            status=Status.DEGRADED,
            detail=f"the web service serves {observed.version}, but {installed} is installed",
            fix="Run `hz system doctor fix` (or `hz ui restart`) to restart it into the installed version",
        )
    return Check(name=name, status=Status.UP, detail=f"pid {observed.pid} on port {observed.port} serves {installed}")

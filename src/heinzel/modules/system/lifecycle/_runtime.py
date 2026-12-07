"""The `runtime` health check: the owned web backend serves the installed version."""

__lazy_modules__ = ["heinzel.modules.system.lifecycle._web_models"]

from collections.abc import Callable

from heinzel import Check, Status
from heinzel.modules.system.lifecycle._web_models import WebStatus


def runtime_checks(status: Callable[[], WebStatus], installed: str) -> list[Check]:
    """The finding: the owned service serves the installed version."""
    return [_service(status(), installed)]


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

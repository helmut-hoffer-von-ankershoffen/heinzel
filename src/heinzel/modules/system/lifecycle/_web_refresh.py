"""After an update: restart the owned web server through its manager, then observe its successor."""

import os
import subprocess
from collections.abc import Callable
from typing import Protocol

from heinzel import HeinzelError
from heinzel.kernel import HeadRefresh
from heinzel.modules.system.lifecycle._web_models import WebRestart, WebStatus


class Refreshable(Protocol):
    """What `refresh_after_update` uses of the web service."""

    _clock: Callable[[], float]
    _sleep: Callable[[float], None]

    def status(self) -> WebStatus: ...
    def restart_job(self) -> WebRestart: ...


def refresh_after_update(service: Refreshable, target: str, *, ready_seconds: float, poll: float) -> HeadRefresh:
    """`WebService.refresh`: only a different ready instance reporting exactly `target` in time counts as verified.

    Never raises: ownership, readiness and restart problems are outcomes.
    """
    before = service.status()
    if not before.installed:
        return HeadRefresh(head="web", status="not-installed")
    if before.ready and before.pid == os.getpid():
        return HeadRefresh(
            head="web", status="self", version=before.version, detail="This web server restarts itself next."
        )
    try:
        retiring = service.restart_job().retiring_instance
    except (OSError, ValueError, HeinzelError, subprocess.SubprocessError) as exc:
        return HeadRefresh(
            head="web",
            status="failed",
            version=before.version,
            detail=f"The web server couldn't restart ({exc}). Finish it with `hz ui restart`, then `hz ui status`.",
        )
    deadline = service._clock() + ready_seconds  # noqa: SLF001 - the service's own test seams
    while True:
        now = service.status()
        if now.ready and now.instance not in {None, retiring}:
            if now.version == target:
                return HeadRefresh(
                    head="web", status="verified", version=target, detail="The web server restarted into it."
                )
            return HeadRefresh(
                head="web",
                status="failed",
                version=now.version,
                detail=f"The web server restarted but runs hz {now.version}, not {target}. Run `hz ui restart`.",
            )
        remaining = deadline - service._clock()  # noqa: SLF001 - the service's own test seams
        if remaining <= 0:
            return HeadRefresh(
                head="web",
                status="pending",
                version=before.version,
                detail=f"No restarted web server reported ready within {ready_seconds:g} seconds. Check "
                "`hz ui status`; if it still shows the old version, run `hz ui restart`.",
            )
        service._sleep(min(poll, remaining))  # noqa: SLF001 - the service's own test seams

"""Restarting the owned web server and observing its successor, after an update or `hz ui restart`."""

import os
import subprocess
from collections.abc import Callable
from typing import Protocol

from heinzel import HeinzelError
from heinzel.kernel import HeadRefresh
from heinzel.modules.system.lifecycle._web_models import WebRestart, WebStatus


class Refreshable(Protocol):
    """What `refresh_after_update` uses of the web service."""

    def status(self) -> WebStatus: ...
    def restart_job(self) -> WebRestart: ...
    def ask_to_restart(self) -> str: ...
    def recorded_instance(self) -> str | None: ...


class OwnServerError(HeinzelError):
    """The process that asks is the web server itself: its manager would end it, and its session with it."""


def spare_own(pid: int | None) -> None:
    """Refuse to have the service manager restart the job of process `pid` when that is this process.

    Raises:
        OwnServerError: If it is; nothing was asked of the manager.
    """
    if pid == os.getpid():
        msg = "This process is the web service itself; it restarts in place."
        raise OwnServerError(msg)


RESTARTED_SECONDS = 45.0
"""How long `restart` waits for the successor: the old server's restart deadline (30 s) and the new one's boot."""


def confirm_restart(
    service: Refreshable,
    pid: int,
    retiring: str,
    *,
    wait: tuple[float, Callable[[], float], Callable[[float], None]],
) -> WebRestart:
    """`hz ui restart` after the server accepted: done once an instance other than `retiring` reports ready.

    The process id says nothing here: a server replaces itself in place, so only the instance changes. A server that
    accepted and stayed (one from before the restart deadline, with a hung call) is replaced by the service manager.
    `wait` is the poll interval, the clock and the sleep.
    """

    def answer(message: str) -> WebRestart:
        return WebRestart(requested=True, retiring_instance=retiring, message=message)

    if pid == os.getpid():  # the server itself asks: it can't wait for its own successor
        return answer("Restart requested. Use `hz ui status` to verify a different ready instance.")
    poll, clock, sleep = wait
    deadline = clock() + RESTARTED_SECONDS
    while True:
        now = service.status()
        if now.ready and now.instance not in {None, retiring}:
            return answer("The web service restarted: a new instance is ready.")
        remaining = deadline - clock()
        if remaining <= 0:
            return service.restart_job().model_copy(update={"retiring_instance": retiring})
        sleep(min(poll, remaining))


_Asked = tuple[str | None, str | None]
"""The retiring instance, and None when the manager restarted it, else why the server itself did not accept ("")."""


def _ask_in_place(service: Refreshable, before: WebStatus, own: HeadRefresh) -> HeadRefresh | _Asked:
    """Ask the running server to replace itself, when only the desktop session may use the service manager.

    A server too busy to answer the first look is known by its runtime record. When neither names it and it did not
    accept, nobody could tell it from a successor, so nothing is waited for and nothing counts as verified.
    """
    old = before.instance or service.recorded_instance()
    try:
        return service.ask_to_restart(), ""
    except OwnServerError:
        return own
    except (OSError, ValueError, KeyError, HeinzelError, subprocess.SubprocessError) as exc:
        if not old:
            return HeadRefresh(
                head="web",
                status="failed",
                version=before.version,
                detail=f"The web server couldn't restart ({exc}). Check `hz ui status`.",
            )
        # It may be replacing itself right now, so its successor is waited for either way.
        return old, f" It did not accept a restart from this session ({exc})."


def _restart_other(service: Refreshable, before: WebStatus) -> HeadRefresh | _Asked:
    """Restart the owned web server and name the retiring instance; or the outcome, when nothing was restarted.

    The process running this update is spared also when its own answer is missing right after an install (a busy or
    changed control channel) or the first look at the manager failed: the manager would end this update, and with it
    the session every open window holds (bead bc8p1).
    """
    own = HeadRefresh(head="web", status="self", version=before.version, detail="This web server restarts itself next.")
    if before.pid == os.getpid():
        return own
    try:
        return service.restart_job().retiring_instance, None
    except OwnServerError:
        return own
    except (OSError, ValueError, HeinzelError, subprocess.SubprocessError) as exc:
        if getattr(exc, "outside_desktop_session", False):
            return _ask_in_place(service, before, own)
        return HeadRefresh(
            head="web",
            status="failed",
            version=before.version,
            detail=f"The web server couldn't restart ({exc}). Finish it with `hz ui restart`, then `hz ui status`.",
        )


def refresh_after_update(
    service: Refreshable,
    target: str,
    *,
    wait: tuple[float, float],
    clock: Callable[[], float],
    sleep: Callable[[float], None],
) -> HeadRefresh:
    """`WebService.refresh`: only a different ready instance reporting exactly `target` in time counts as verified.

    `wait` is the readiness bound and the poll interval, in seconds. Never raises: ownership, readiness and restart
    problems are outcomes.
    """
    ready_seconds, poll = wait
    before = service.status()
    if not before.installed:
        return HeadRefresh(head="web", status="not-installed")
    asked = _restart_other(service, before)
    if isinstance(asked, HeadRefresh):
        return asked
    retiring, refused = asked
    if refused is not None:
        ready_seconds = max(ready_seconds, RESTARTED_SECONDS)
    deadline = clock() + ready_seconds
    while True:
        now = service.status()
        if now.ready and now.instance not in {None, retiring}:
            if now.version == target:
                return HeadRefresh(
                    head="web", status="verified", version=target, detail="The web server restarted into it."
                )
            advice = "Run `hz ui restart`." if refused is None else "Check `hz ui status`."
            return HeadRefresh(
                head="web",
                status="failed",
                version=now.version,
                detail=f"The web server restarted but runs hz {now.version}, not {target}. {advice}",
            )
        remaining = deadline - clock()
        if remaining <= 0 and refused is not None:
            return HeadRefresh(
                head="web",
                status="failed" if refused else "pending",
                version=before.version,
                detail=f"The web server still runs hz {before.version or '(unknown)'}: no restarted one reported "
                f"ready within {ready_seconds:g} seconds.{refused} Check `hz ui status`.",
            )
        if remaining <= 0:
            return HeadRefresh(
                head="web",
                status="pending",
                version=before.version,
                detail=f"No restarted web server reported ready within {ready_seconds:g} seconds. Check "
                "`hz ui status`; if it still shows the old version, run `hz ui restart`.",
            )
        sleep(min(poll, remaining))

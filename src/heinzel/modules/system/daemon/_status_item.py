"""The daemon in the web app's status bar: starting, running, paused, failing, stale or not installed (ADR 0056).

A view over `hz system daemon status`, in plain words: a daemon that was just installed says it is starting and when its
first check comes, and only a real version mismatch or a service its manager does not run offers the restart (which
also loads it). Installing and uninstalling change what runs at
every login, so they are operations the app runs after the person confirms the exact call, with the steps shown as
they happen (the CLI and the web app are the heads that install, ADR 0020); pausing, resuming and restarting are
operations the same way.
"""

__lazy_modules__ = [
    "heinzel.modules.system.daemon._idle",
    "heinzel.modules.system.daemon._models",
    "heinzel.modules.system.daemon._resident",
    "heinzel.modules.system.daemon._service",
    "heinzel.modules.system.daemon._units",
]

from datetime import UTC, datetime, timedelta

from heinzel import DetailLine, LiveTime, RunCommand, RunOperation, StatusItem, WidgetAction, __version__
from heinzel.modules.system.daemon._idle import WAITS
from heinzel.modules.system.daemon._models import DaemonStatus
from heinzel.modules.system.daemon._resident import KEEPING_LABELS
from heinzel.modules.system.daemon._service import DEFAULT_INTERVAL
from heinzel.modules.system.daemon._units import PLATFORMS

STALE_INTERVALS = 2
"""A last tick older than this many intervals means the daemon isn't ticking."""

INSTALL = WidgetAction(label="Install", icon="play", effect=RunOperation(operation="install"))
UNINSTALL = WidgetAction(label="Uninstall", icon="circle-alert", effect=RunOperation(operation="uninstall"))
RESTART = WidgetAction(label="Restart background service", icon="zap", effect=RunOperation(operation="restart"))
PAUSE = WidgetAction(label="Pause", icon="timer", effect=RunOperation(operation="pause"))
RESUME = WidgetAction(label="Resume", icon="play", effect=RunOperation(operation="resume"))
LOGS = WidgetAction(label="Logs", icon="file-text", effect=RunCommand(command="hz system daemon logs"))
ALLOW = WidgetAction(label="Allow in the Background", icon="play", effect=RunOperation(operation="allow-background"))
"""The one button while macOS or the organization blocks the service: it opens the exact System Settings page."""
REPAIRED_SHOWN = timedelta(hours=24)
"""How long the quiet line of an automatic repair stays in the status item."""


def _ago(moment: datetime, now: datetime) -> str:
    minutes = int((now - moment).total_seconds() // 60)
    if minutes < 1:
        return "just now"
    if minutes < 120:  # noqa: PLR2004 - two hours read better in minutes
        return f"{minutes} min ago"
    return f"{minutes // 60} h ago"


def _keeping(status: DaemonStatus) -> list[DetailLine]:
    """One line per reason the resident service keeps running, and a warning per overdue task (e9g0)."""
    lines = [
        DetailLine(text=f"Keeps running for {item.label}" + (f" · {item.memory_mb:.0f} MB" if item.memory_mb else ""))
        for item in status.keeping
    ]
    labels = {task.id: task.id for task in status.tasks} | KEEPING_LABELS
    lines.extend(DetailLine(text=f"{labels.get(task, task)} overdue", tone="warn") for task in status.overdue[:5])
    return lines


def _repaired(status: DaemonStatus, now: datetime) -> list[DetailLine]:
    """One quiet line for an automatic repair of the last day, at the local time it happened; never an instruction."""
    at = status.repaired_at
    if at is None or not timedelta(0) <= now - at.astimezone(UTC) <= REPAIRED_SHOWN:
        return []
    return [DetailLine(text=f"Background service repaired at {at.astimezone():%H:%M}")]


def _not_running(status: DaemonStatus) -> StatusItem:
    """Not installed, with its button; or blocked by macOS or the organization, with the one button that allows it."""
    if status.blocked_page is not None:
        return StatusItem(
            text="Background service blocked by macOS",
            tone="warn",
            icon="bot",
            detail=[
                DetailLine(text="macOS or your organization keeps Heinzel from running in the background"),
                DetailLine(text="Heinzel retries by itself once it is allowed"),
            ],
            actions=[ALLOW],
        )
    return StatusItem(
        text="Background service not installed",
        icon="bot",
        detail=[
            DetailLine(text="Keeps your Heinzelmännchen working while the app is closed"),
            DetailLine(text=f"Jobs that would run on their schedule: {status.jobs}"),
        ],
        actions=[INSTALL],
    )


def status_item(status: DaemonStatus, now: datetime | None = None) -> StatusItem:
    """What the status bar says about the daemon, with the buttons that change it."""
    now = now or datetime.now(UTC)
    if status.platform not in PLATFORMS:
        return StatusItem(
            text="Background service unsupported here", icon="bot", detail=[DetailLine(text="Needs launchd or systemd")]
        )
    if not status.installed or status.blocked_page is not None:
        return _not_running(status)
    last = status.last_tick.astimezone(UTC) if status.last_tick else None  # a naive one is local time
    minutes = status.interval_minutes or DEFAULT_INTERVAL
    interval = timedelta(minutes=status.interval_minutes or 0)
    installed = status.installed_at.astimezone(UTC) if status.installed_at else None
    waiting = last is None and (installed is None or now - installed <= STALE_INTERVALS * timedelta(minutes=minutes))
    quarantined = {task.id for task in status.tasks if task.quarantined}
    trials = {task.id: ", a trial runs now" for task in status.tasks if task.trial}
    stopped = [job for job in status.failing if job in quarantined]
    failing = [job for job in status.failing if job not in quarantined]
    detail = [
        *([DetailLine(text=WAITS.capitalize())] if status.paused else []),
        *([DetailLine(text=status.idle.split(":")[0].capitalize(), tone="bad")] if status.idle else []),
        DetailLine(text=f"Last check {_ago(last, now)}" if last else "Waiting for its first check"),
        DetailLine(text=f"Jobs: {status.jobs}"),
        *(DetailLine(text=f"Quarantined: {job}{trials.get(job, '')}", tone="bad") for job in stopped[:5]),
        *(DetailLine(text=f"Failing: {job}", tone="bad") for job in failing[:5]),
        *_keeping(status),
        *_repaired(status, now),
    ]
    if status.version_mismatch:
        detail.append(
            DetailLine(
                text=f"Runs hz {status.version or status.installed_version or 'unknown'}; "
                f"hz {__version__} is installed",
                tone="bad",
            )
        )
    elif status.version:
        detail.append(DetailLine(text=f"Running hz {status.version}"))
    restart = [RESTART] if status.version_mismatch or status.idle or not status.loaded else []
    stale = bool(last and interval and now - last > STALE_INTERVALS * interval)
    if status.paused:
        return StatusItem(
            text="Background service paused",
            tone="warn",
            icon="bot",
            detail=detail,
            actions=[*restart, RESUME, LOGS, UNINSTALL],
        )
    # The doctor's rule, not every last failed run: one failure right after a good run stays calm (t3d2).
    if not status.loaded or status.idle or status.alarming or stale or (last is None and not waiting):
        text = (
            "Background service not loaded"
            if not status.loaded
            else "Background service runs no jobs"
            if status.idle
            else f"Background service has problems: {len(status.alarming)} of {status.jobs} jobs"
            if status.alarming
            else "Background service not ticking"
        )
        return StatusItem(text=text, tone="bad", icon="bot", detail=detail, actions=[*restart, LOGS, PAUSE, UNINSTALL])
    if last is None:
        return StatusItem(
            text=f"Background service starting · first check within {minutes} min",
            icon="bot",
            detail=detail,
            actions=[*restart, LOGS, PAUSE, UNINSTALL],
        )
    upcoming = last + interval if interval else None
    return StatusItem(
        text="Background service needs a restart"
        if status.version_mismatch
        else "Background service running · next check"
        if upcoming
        else "Background service running",
        tone="warn" if status.version_mismatch else "ok",
        icon="bot",
        live=LiveTime(at=upcoming) if upcoming else None,
        detail=detail,
        actions=[*restart, LOGS, PAUSE, UNINSTALL],
    )

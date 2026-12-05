"""How notices reach you, and Heinzel Notifier's health on macOS: installed and current, not quarantined, allowed."""

__lazy_modules__ = ["heinzel.modules.system.notify._native"]

from heinzel import Check, Status
from heinzel.modules.system.notify._macos import QUARANTINE, STALE_AFTER, NotifierApp
from heinzel.modules.system.notify._models import NotifySettings
from heinzel.modules.system.notify._native import DENIED_DETAIL, DENIED_FIX, HEINZEL, Native
from heinzel.modules.system.notify._policy import Hours
from heinzel.modules.system.notify._store import Store, integrity_fix


def notify_checks(store: Store, settings: NotifySettings, notifier: Native, hours: Hours) -> list[Check]:
    """Durable store integrity and how notices reach you; changes nothing."""
    if problem := store.integrity_problem():
        return [Check(name="notification store", status=Status.DOWN, detail=problem, fix=integrity_fix(problem))]
    if not settings.enabled:
        return [Check(name="notifications", status=Status.UP, detail="off ([system.notify] enabled = false)")]
    if not settings.native:
        detail = "the web app only; the daemon pops up nothing ([system.notify] native = false)"
    else:
        detail = f"the web app while it is open; otherwise {notifier.detail}"
    if settings.quiet:
        detail += "; quiet mode is on"
    if settings.working_hours:
        detail += f"; outside {hours.start:02d}-{hours.end:02d} Monday to Friday ({hours.zone}) only urgent ones"
    checks = [Check(name="notifications", status=Status.UP, detail=detail)]
    if settings.native and (problem := store.native_problem()) is not None:
        checks.append(
            Check(
                name="native notifications",
                status=Status.DEGRADED,
                detail=f"the last pop-up failed: {problem}",
                fix="Run `hz system notify install` in your own terminal; the next tick tries again",
            )
        )
    if settings.native and notifier.name == HEINZEL and notifier.app is not None:
        checks.extend(app_checks(notifier.app))
    return checks


def app_checks(app: NotifierApp) -> list[Check]:
    """Heinzel Notifier: installed and current, not quarantined, allowed by macOS."""
    installed = app.inspect()  # doctor reads; installing is what a notification or setup does
    if installed.state == "missing":
        return [
            Check(
                name="heinzel notifier",
                status=Status.UP,
                detail=installed.detail,
                fix="hz system notify install installs it now and sends a test",
            )
        ]
    if installed.state == "outdated":
        checks = [
            Check(
                name="heinzel notifier",
                status=Status.DEGRADED,
                detail=f"{app.path}: {installed.detail}; the next notification replaces it",
                fix="hz system notify install",
            )
        ]
    else:
        checks = [Check(name="heinzel notifier", status=Status.UP, detail=f"{app.path} ({installed.state})")]
    leftover = [instance for instance in app.instances() if instance.stale]
    if leftover:
        checks.append(
            Check(
                name="heinzel notifier processes",
                status=Status.DEGRADED,
                detail=f"{len(leftover)} Heinzel Notifier process(es) have run for over {STALE_AFTER // 60} minutes, "
                "though each should end within a minute; an older build left them running",
                fix="hz system notify clean",
            )
        )
    else:
        checks.append(Check(name="heinzel notifier processes", status=Status.UP, detail="none left running"))
    if app.quarantined():
        checks.append(
            Check(
                name="heinzel notifier quarantine",
                status=Status.DEGRADED,
                detail="the app carries macOS's quarantine flag, so Gatekeeper may stop it; hz installs it without one",
                fix=f'xattr -d {QUARANTINE} "{app.path}"',
            )
        )
    status = app.status()
    if status == "denied":
        checks.append(
            Check(name="heinzel notifier permission", status=Status.DEGRADED, detail=DENIED_DETAIL, fix=DENIED_FIX)
        )
    elif status == "not-determined":
        checks.append(
            Check(
                name="heinzel notifier permission",
                status=Status.UP,
                detail="macOS hasn't asked yet; it asks with the first notification",
                fix="hz system notify install",
            )
        )
    else:
        checks.append(Check(name="heinzel notifier permission", status=Status.UP, detail=status))
    return checks

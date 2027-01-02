"""Whether what a Heinzel sets itself can come at all, and reach its person: said before anybody trusts it (ADR 0206).

A file of its own, which no published hz has loaded (ADR 0180).
"""

from typing import Final

from heinzel import HeinzelError, Kernel, NoticeKind, Notifications
from heinzel.modules.heinzel._job_models import Tell
from heinzel.modules.heinzel._own_models import Where
from heinzel.spec._daemon_attestation import DaemonAttestation

_NO_SERVICE: Final = (
    "But hz's background service is off, so nothing wakes you, also while the app is open, until your person turns it "
    "on: on your page. Don't call it done: say in one sentence that it waits for that, unless you have "
    "said so in this chat."
)
_NO_NOTICE: Final = (
    "But notifications from Heinzels are off, so your person finds what you write then only in this chat. Say so in "
    "one sentence, and that Settings, Notifications turns them on, unless you have said so in this chat."
)
_NO_PHONE: Final = (
    "But hz reaches no phone now. The report stays in chat and the Mac may show the notice instead. "
    "Ask your person to open the paired app "
    "on their iPhone or iPad, allow notifications there and choose Push to this device. Check Push to your devices, "
    "Push Heinzel notifications "
    "and Quiet mode under Settings, Notifications."
)


def service_runs(kernel: Kernel) -> bool | None:
    """Whether the background service starts jobs now; None when hz can't tell.

    Its own heartbeat says so, wherever it runs. The one before says nothing: then it counts if login starts it.
    """
    if not kernel.provides(DaemonAttestation):
        return None
    try:
        daemon = kernel.resolve(DaemonAttestation)
        if getattr(daemon, "serving", lambda: False)():
            return True
        status = daemon.status()
    except (HeinzelError, OSError):
        return None
    return status.installed and getattr(status, "loaded", True) and not getattr(status, "paused", False)


def what_is_off(kernel: Kernel | None, tell: Tell, where: Where | None = None) -> str:
    """What keeps an entry from coming or from reaching its person, for the model; empty when nothing does."""
    if kernel is None:
        return ""
    if service_runs(kernel) is False:
        return _NO_SERVICE
    if tell == "never" or not kernel.provides(Notifications):
        return ""
    notifications = kernel.resolve(Notifications)
    if notifications.switched_off(NoticeKind.HEINZEL):
        return _NO_NOTICE
    reaches = getattr(notifications, "reaches_a_phone", lambda: None)  # an older hz in memory has no such word
    return _NO_PHONE if where in {"phone", "both"} and reaches() is False else ""


__all__ = ["service_runs", "what_is_off"]

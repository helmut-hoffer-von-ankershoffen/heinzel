"""An explicit personal timer. The chat supplies a duration and the person's own words, never a tool call (ADR 0245)."""

__lazy_modules__ = [
    "heinzel.modules.heinzel._alerts",
    "heinzel.modules.heinzel._came_through",
    "heinzel.modules.heinzel._crew_tools",
    "heinzel.modules.heinzel._job_records",
    "heinzel.modules.heinzel._older_in_memory",
    "heinzel.modules.heinzel._own_reach",
    "heinzel.modules.heinzel._two_places",
]

import re
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Final

from heinzel import HeinzelError, NoticeKind, Notifications
from heinzel.modules.heinzel._alerts import Alerts
from heinzel.modules.heinzel._came_through import came_through
from heinzel.modules.heinzel._crew_tools import own_words
from heinzel.modules.heinzel._job_records import PRESSES
from heinzel.modules.heinzel._older_in_memory import refuse_until_restarted
from heinzel.modules.heinzel._own_reach import service_runs
from heinzel.modules.heinzel._two_places import person_zone

if TYPE_CHECKING:
    from heinzel import Kernel, SessionEvent
    from heinzel.modules.heinzel._session_crud import SessionCrud

_START: Final = re.compile(
    r"(?:(?:please[, ]+)?(?:i (?:want|need) you to )?alert me in|"
    r"(?:please )?(?:set|start) (?:a )?(?:focus )?timer for|"
    r"(?:bitte )?(?:alarmiere? mich in|(?:starte?|stelle?) (?:einen )?(?:fokus-?)?timer (?:auf|für))) "
    r"(?P<count>[1-9][0-9]{0,3}) *(?P<unit>minutes?|mins?|m|hours?|hrs?|h|minuten?|stunden?|std)"
    r"(?:(?:[, ]+(?:that|to|for|dass|an)| *[:-]) +(?P<line>[^\n?!;]{1,160}?))?[.!]?",
    re.IGNORECASE,
)
_STOP: Final = re.compile(
    r"(?:please )?(?:cancel|stop) (?:the |my )?(?:focus )?timer[.!]?|"
    r"(?:bitte )?(?:stoppe?|beende?) (?:den |meinen )?(?:fokus-?)?timer[.!]?",
    re.IGNORECASE,
)
_MAX: Final = 24 * 60


def timer_reply(  # noqa: PLR0913 - the accepted chat, its owner and the clock
    kernel: "Kernel | None",
    crud: "SessionCrud",
    session: str,
    turn: str,
    *,
    accepted: "SessionEvent",
    text: str,
    now: datetime | None = None,
    stopped: Callable[[], bool] = bool,
) -> str | None:
    """Answer only the complete, locally typed request, with no second turn at the deadline."""
    if kernel is None or accepted.data.get("origin") not in PRESSES or came_through(accepted):
        return None
    words = own_words(accepted, text).strip()
    match = _START.fullmatch(words)
    if (not match and not _STOP.fullmatch(words)) or stopped():
        return None
    refuse_until_restarted()
    instant = now or datetime.now(UTC)
    alerts = Alerts(kernel, crud, clock=lambda: instant)
    german = bool(re.search(r"\b(?:mich|bitte|starte|stelle?|stoppe?|beende?)\b", words, re.IGNORECASE))
    if not match:
        return _stop(alerts, session, german=german)
    minutes = int(match["count"]) * (60 if match["unit"].lower().startswith(("h", "st")) else 1)
    due = accepted.ts.astimezone(UTC) + timedelta(minutes=minutes)
    if problem := _problem(kernel, accepted, due, instant, german=german):
        return problem
    title = "Die Zeit ist um" if german else "Time's up"
    line = match["line"] or (f"{minutes} Minuten sind vorbei." if german else f"{minutes} minutes have passed.")
    local = due.astimezone(person_zone())
    try:
        alerts.set_timer(session, turn, due, title, line, f"Timer · {local:%H:%M} · {line}")
    except (HeinzelError, OSError):
        return (
            "Ich konnte den Timer nicht bestätigen. Prüfe meine Seite."
            if german
            else "I couldn't confirm the timer. Check my page before relying on it."
        )
    return (
        f"Ich zeige dir um {local:%H:%M} einen Hinweis. Der Mac muss wach sein. Mit „Stoppe den Timer“ brichst du ab."
        if german
        else f"I'll show an alert at {local:%H:%M}. Keep the Mac awake. Say 'cancel my timer' to stop it."
    )


def _problem(kernel: "Kernel", accepted: "SessionEvent", due: datetime, instant: datetime, *, german: bool) -> str:
    if due - accepted.ts.astimezone(UTC) > timedelta(minutes=_MAX):
        return "Ein Timer läuft höchstens 24 Stunden." if german else "Choose a timer of up to 24 hours."
    if due <= instant:
        return (
            "Die Zeit ist schon um. Kein Timer gestartet."
            if german
            else "That time already passed. I haven't set a timer."
        )
    if not kernel.provides(Notifications) or not kernel.resolve(Notifications).enabled(NoticeKind.HEINZEL):
        return (
            "Kein Timer gestartet. Aktiviere Mitteilungen von Heinzeln in den Einstellungen."
            if german
            else "Timer not set. Turn on notifications from Heinzels in Settings first."
        )
    if getattr(kernel.resolve(Notifications), "quiet_now", lambda: None)() is not False:
        return (
            "Kein Timer gestartet. Prüfe den Ruhemodus in den Mitteilungen."
            if german
            else "Timer not set. Check Quiet mode in Settings under Notifications."
        )
    if service_runs(kernel) is False:
        return (
            "Kein Timer gestartet. Starte zuerst den Hintergrunddienst auf dem Mac."
            if german
            else "Timer not set. Start the background service on the Mac first."
        )
    return ""


def _stop(alerts: Alerts, session: str, *, german: bool) -> str:
    waiting = [each for each in alerts.allowed(session) if each.key.startswith("timer:")]
    if not waiting:
        return "Kein Timer läuft." if german else "There's no active timer in this chat."
    if len(waiting) > 1:
        return (
            "Öffne meine Seite und wähle den Timer aus."
            if german
            else "There's more than one timer. Open my page to cancel the one you want."
        )
    alerts.end(session, waiting[0].key)
    return "Timer gestoppt." if german else "Timer cancelled."

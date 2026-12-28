"""What is known of the calendars for the reminders and the cards: the countdown's own read, old parts included."""

__lazy_modules__ = [
    "heinzel.modules.org._attention_old",
    "heinzel.modules.org._attention_service",
    "heinzel.modules.org._reminder_service",
]

import socket
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path

from heinzel import Calendar, Config, HeinzelError, Kernel, NoticeKind, Notifications, Settings
from heinzel.kernel import KERNEL_SECTION, CapabilityView, feature_enabled
from heinzel.modules.org._agenda import Agenda, local_now, read_agenda
from heinzel.modules.org._attention_old import read_at, read_since
from heinzel.modules.org._attention_service import FEATURE, countdown_enabled
from heinzel.modules.org._models import OrgSettings
from heinzel.modules.org._reminder_looks import Outages
from heinzel.modules.org._reminder_service import Profile
from heinzel.modules.org._selection import CalendarChoice
from heinzel.modules.org._steady import LastGood
from heinzel.services.core._attention import CalendarEvents
from heinzel.services.core._calendar_reminders import say_unread
from heinzel.services.core._meeting_events import is_meeting
from heinzel.services.core._reminder_look import Around, Blind

FRIDAY = 4
PUSHES = "push_notices"
"""The preview flag of every push, the countdown's too."""


def reminders_off(notifications: Notifications) -> bool:
    """Whether only another setting could bring a reminder: hz then asks again after a change, or in an hour.

    The settings could be read, the calendar's reminders are off, and so is the countdown or its pushes to a phone.
    """
    try:
        settings = Config.load(Path.home()).settings(Settings, KERNEL_SECTION)
    except (HeinzelError, OSError, ValueError):
        return False
    pushed = feature_enabled(settings, FEATURE) and feature_enabled(settings, PUSHES)
    return not pushed and notifications.switched_off(NoticeKind.CALENDAR)


def online() -> bool:
    """Whether this computer has a way out to the internet; asks its own routes only and sends nothing."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as way:
            way.connect(("192.0.2.1", 9))  # an address for documentation: nobody has it
    except OSError:
        return False
    return True


def around(found: CalendarEvents, last: LastGood, now: datetime, hours: tuple[int, int], outages: Outages) -> Around:
    """`found` as the reminders take it; `now` in the person's zone and their working `hours` say whether they work."""
    since, clock, unread = read_since(found), read_at(found), found.unread
    blind = None
    if unread is None or since is None or clock is None:  # all can be read, or nothing is known of the others any more
        outages.over()
    else:
        outage = outages.in_vain(datetime.fromtimestamp(since, UTC), now, online=online())
        working = now.weekday() <= FRIDAY and hours[0] <= now.hour < hours[1]
        asked = timedelta(seconds=outage.asked)
        blind = Blind(outage.since, clock, every=unread.every, working=working, asked=asked)
    return Around(
        found.provider or "",
        [event for event in found.events if is_meeting(event)],
        last.sources(),
        complete=found.complete,
        old=found.kept,
        blind=blind,
        unread=None if unread is None else (unread.since, unread.every),
        everything=found.events,
    )


def going_on(kernel: Kernel) -> bool:
    """Whether last good reads are kept: while the countdown or the reminders are on."""
    if countdown_enabled():
        return True
    return kernel.provides(Notifications) and kernel.resolve(Notifications).enabled(NoticeKind.CALENDAR)


def known_agenda(  # noqa: PLR0913, PLR0917 - the injected lets
    calendar: Calendar,
    kernel: Kernel,
    view: CapabilityView,
    settings: OrgSettings,
    choice: CalendarChoice,
    last: LastGood,
    events: Callable[..., CalendarEvents],
    now: datetime,
) -> Agenda:
    """The agenda by the countdown's `events`: a calendar that can't be read is known from its last good read."""

    def known() -> Around:
        found = kernel.call(events, calendar=calendar)  # the same connector, which may be that of one round of reads
        return around(found, last, now, settings.working_hours, _outages())

    return read_agenda(calendar, view, now, choice, known)


def counted(kernel: Kernel, events: Callable[..., CalendarEvents]) -> CalendarEvents:
    """The countdown's `events`; a longer outage is said once, as the reminders say it."""
    return kernel.call(_said, found=kernel.call(events))


def _said(kernel: Kernel, settings: OrgSettings, last: LastGood, found: CalendarEvents) -> CalendarEvents:
    now = local_now(settings.timezone)
    known = around(found, last, now, settings.working_hours, _outages())
    if known.blind is not None and kernel.provides(Notifications):
        say_unread(known, kernel.resolve(Notifications), now)
    return found


def _outages() -> Outages:
    return Outages(Path(Profile.selected().environment["HZ_STATE_DIR"]))

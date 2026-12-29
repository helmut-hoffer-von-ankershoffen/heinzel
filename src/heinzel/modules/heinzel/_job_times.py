"""When a job runs: its times as the background service reads them, the next one, and all of it in words (ADR 0194).

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._in_its_month",
    "heinzel.modules.heinzel._next_run",
    "heinzel.modules.heinzel._one_day",
    "heinzel.modules.heinzel._own_months",
    "heinzel.modules.heinzel._rule_models",
    "heinzel.modules.heinzel._two_places",
]

import os
from collections.abc import Mapping
from datetime import UTC, date, datetime, timedelta
from datetime import time as clock_time
from pathlib import Path
from typing import Any, Final

from heinzel import HeinzelError
from heinzel.modules.heinzel._in_its_month import in_its_month
from heinzel.modules.heinzel._job_models import MINUTES_APART, JobWhen
from heinzel.modules.heinzel._next_run import next_run
from heinzel.modules.heinzel._one_day import apart, but_words, moment_on, own_moments, with_days
from heinzel.modules.heinzel._own_months import month_words
from heinzel.modules.heinzel._rule_models import Aside, rule_in
from heinzel.modules.heinzel._two_places import clock_of, person_zone, theirs
from heinzel.spec._timezones import is_timezone

_WEEK: Final = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
_LOCALTIME: Final = Path("/etc/localtime")
_EPOCH: Final = datetime(1970, 1, 1, tzinfo=UTC)
_DAY: Final = 24 * 60
_BY_DAY: Final = ("08:00", "22:00")
"""What “only by day” means until the person says other times."""
_BACK: Final = 40
"""So many days back lies the last day of the month a job came on, at most."""
_MONTHS_A_WEEK: Final = 12 * 7 / 365.25


def _minutes(clock: str) -> int:
    return int(clock[:2]) * 60 + int(clock[3:])


def _from(when: JobWhen) -> str | None:
    """From when on in a day; an hz that has replaced its files while it runs holds times without it (ADR 0180)."""
    return getattr(when, "first", None)


def clock_times(when: JobWhen) -> list[str]:
    """The clock times of a day: as said, or every so many minutes between two of them; none for day and night."""
    if when.every_minutes is None or (begins := _from(when)) is None or when.last is None:
        return sorted(when.times)
    first, length = _minutes(begins), (_minutes(when.last) - _minutes(begins)) % _DAY
    every = range(first, first + length + 1, when.every_minutes)
    return [f"{at // 60 % 24:02}:{at % 60:02}" for at in every]


def _between(when: JobWhen, first: str) -> dict[str, str]:
    """As few cron expressions as say it: one for all hours with the same minutes, by the first time it means.

    What comes after midnight belongs to the evening before: Friday from 22:00 to 02:00 ends on Saturday.
    """
    hours: dict[tuple[bool, str], list[str]] = {}
    for time in clock_times(when):
        hours.setdefault((bool(when.days) and time < first, time[:2]), []).append(time[3:])
    alike: dict[tuple[bool, tuple[str, ...]], list[str]] = {}
    for (night, hour), minutes in hours.items():
        alike.setdefault((night, tuple(sorted(minutes))), []).append(hour)
    return {
        f"{with_these[0]}:{minutes[0]}": f"{','.join(str(int(each)) for each in minutes)} "
        f"{','.join(str(int(hour)) for hour in sorted(with_these))} * * {_days(when, later=night)}"
        for (night, minutes), with_these in alike.items()
    }


def crons(when: JobWhen) -> dict[str, str]:
    """One cron expression for each clock time, by that time; `every` for an interval that fits into hour or day.

    So every 60 minutes is on the full hour of the workspace's clock, also where that is not the full hour elsewhere.
    Between two times of the day it begins at the first one.
    """
    if (first := _from(when)) is not None:
        return _between(when, first)
    if (every := when.every_minutes) is not None:
        fits = {60: "0 * * * *", 1440: "0 0 * * *"}
        if 60 % every == 0:
            fits.setdefault(every, f"*/{every} * * * *")
        elif every % 60 == 0 and 1440 % every == 0:
            fits.setdefault(every, f"0 */{every // 60} * * *")
        return {"every": fits[every]} if every in fits else {}
    days = _days(when)
    return {time: f"{int(time[3:])} {int(time[:2])} * * {days}" for time in sorted(when.times)}


def _days(when: JobWhen, *, later: bool = False) -> str:
    """The days of the week for a cron expression; `later`: the day after each of them."""
    return ",".join(day.upper() for at, day in enumerate(_WEEK) if _WEEK[at - later] in when.days) or "*"


def interval(when: JobWhen) -> timedelta | None:
    """The time between two runs, for an interval that no clock divides evenly, like every 45 minutes."""
    return timedelta(minutes=when.every_minutes) if when.every_minutes is not None and not crons(when) else None


def next_time(when: JobWhen, now: datetime) -> datetime | None:
    """When the job is due next, on the same grid as the background service; None when it only runs when asked."""
    slot, days = _usual(when, now), apart(when)
    if not days:
        return slot
    while slot is not None and slot.astimezone().date() in days:
        slot = _usual(when, slot)
    own = next((each for each in own_moments(when) if each > now), None)
    return min((each for each in (slot, own) if each is not None), default=None)


def usual_on(when: JobWhen, day: date) -> list[str]:
    """The clock times of a day that is like any other."""
    found, at = list[str](), datetime.combine(day, clock_time()).astimezone() - timedelta(microseconds=1)
    while (slot := _usual(when, at)) is not None and slot.astimezone().date() <= day:
        found.append(f"{slot.astimezone():%H:%M}")
        at = slot
    return found


def _usual(when: JobWhen, now: datetime) -> datetime | None:
    """The next of its times on a day of the month it comes on."""
    slot = _on_the_clock(when, now)
    while slot is not None and not in_its_month(when, day := slot.astimezone().date()):
        midnight = datetime.combine(day + timedelta(days=1), clock_time()).astimezone()
        slot = _on_the_clock(when, midnight - timedelta(microseconds=1))
    return slot


def last_time(when: JobWhen, now: datetime) -> datetime | None:
    """The latest of its usual times up to `now` on a day of the month; None for one without such days.

    The background service wakes such a job every day, for a schedule can't say “the first workday”. So a time that was
    missed is found by the next wake, however many days later.
    """
    if not getattr(when, "of_month", None):
        return None
    today = now.astimezone().date()
    for day in (today - timedelta(days=back) for back in range(_BACK)):
        if day not in apart(when) and in_its_month(when, day):
            came = [at for clock in usual_on(when, day) if (at := moment_on(day, clock)) <= now]
            if came:
                return came[-1]
    return None


def latest_start(when: JobWhen, slot: datetime) -> datetime | None:
    """Until when a run for this time may begin; None: whenever it can."""
    if (clock := getattr(when, "not_after", None)) is None:
        return None
    day, soon = slot.astimezone().date(), slot + timedelta(minutes=MINUTES_APART)
    # A single day may have a time of its own that is just this one: then it is the same time of the day after.
    return next(at for back in range(3) if (at := moment_on(day + timedelta(days=back), clock)) >= soon)


def too_late(when: JobWhen, slot: datetime | None, now: datetime) -> str:
    """Why a run for this time is of no use any more, for the person; empty while it is."""
    latest = latest_start(when, slot) if slot is not None else None
    if slot is None or latest is None or now < latest + timedelta(minutes=1):  # that minute itself still counts
        return ""
    meant, today = theirs(slot), theirs(now)
    day = "" if meant.date() == today.date() else f" on {meant:%A}, {meant.day} {meant:%B}"
    return (
        f"It was left out: it was meant for {clock_of(slot)}{day} and could begin only at {clock_of(now)}, but not "
        f"after {clock_of(latest)}, as its times say."
    )


def _on_the_clock(when: JobWhen, now: datetime) -> datetime | None:
    if (every := interval(when)) is not None:
        return _EPOCH + every * ((now - _EPOCH) // every + 1)
    found = [slot for cron in crons(when).values() if (slot := next_run(cron, now)) is not None]
    return min(found, default=None)


def times_between(when: JobWhen, after: datetime, until: datetime, most: int = 1000) -> list[datetime]:
    """When it was due after `after` and not after `until`, the oldest first; `most` at most."""
    found = list[datetime]()
    while len(found) < most and (slot := next_time(when, after)) is not None and slot <= until:
        found.append(slot)
        after = slot
    return found


def runs_a_week(when: JobWhen) -> float:
    """How often it comes in a week."""
    a_day = _DAY / when.every_minutes if when.every_minutes is not None and _from(when) is None else None
    days = min(7, len(month) * _MONTHS_A_WEEK) if (month := getattr(when, "of_month", None)) else len(when.days) or 7
    return (len(clock_times(when)) if a_day is None else a_day) * days


def by_day(when: JobWhen) -> JobWhen | None:
    """The other choice for a job that comes more than once a day: only by day, or day and night; else None."""
    if when.every_minutes is None or when.every_minutes > _DAY // 2 or when.every_minutes % MINUTES_APART or when.days:
        return None
    if getattr(when, "of_month", None):
        return None
    first, last = _BY_DAY if _from(when) is None else (None, None)
    return JobWhen(every_minutes=when.every_minutes, first=first, last=last)


def changed(before: JobWhen, said: Mapping[str, Any]) -> JobWhen:
    """The times after a change; `one_day` is what differs on single days alone, and those still to come stay.

    Raises:
        HeinzelError: If one day is to differ for a task that runs on a trigger.
    """
    days: list[dict[str, Any]] = said.get("one_day") or []
    rest = {name: value for name, value in said.items() if name != "one_day"}
    if rule_in(before) is not None and not rest:
        msg = "It runs on a trigger, so no day has times of its own; say all its times to make a schedule of it"
        raise HeinzelError(msg)
    if (rule := rule_in(before)) is not None:  # times instead of a trigger: from here on it runs on a schedule
        return changed(other_side(before), said).model_copy(update={"aside": Aside(rule=rule)})
    times = _changed(before, rest) if rest else before
    if (aside := getattr(before, "aside", None)) is not None:
        times = times.model_copy(update={"aside": aside})
    return with_days(before, times, days, lambda day: usual_on(times, day)) if days or apart(before) else times


def other_side(when: JobWhen) -> JobWhen:
    """The times a task had before it ran on a trigger; none if it never had any."""
    aside = getattr(when, "aside", None)
    return JobWhen.model_validate(aside.schedule) if aside is not None and aside.schedule else JobWhen()


def _changed(before: JobWhen, said: Mapping[str, Any]) -> JobWhen:
    """The times after a change that names only some of them: “every two hours” leaves “8 to 22” as it is.

    `said` has the words of the Heinzel's tool: `every_minutes`, `from`, `to`, or `at`, and `days`. The same time twice
    as `from` and `to` is day and night, and no days at all are every day.
    """
    month = said.get("of_month", None if "days" in said else getattr(before, "of_month", None)) or None
    latest = said.get("not_after", getattr(before, "not_after", None)) or None
    times = _new_clock(before, {**said, "days": []} if month else said)
    if "not_after" not in said and not times.times and times.first is None:
        latest = None  # day and night there is always a next one
    if (month, latest) == (getattr(times, "of_month", None), getattr(times, "not_after", None)):
        return times
    return JobWhen.model_validate(times.model_dump() | {"of_month": month, "not_after": latest})


def _new_clock(before: JobWhen, said: Mapping[str, Any]) -> JobWhen:
    """Its clock times or its interval after a change, and its weekdays."""
    if said.get("at"):
        return JobWhen(times=said["at"], days=said.get("days", before.days))
    if not {"every_minutes", "from", "to"} & set(said):
        kept = before.model_dump(exclude={"of_month", "not_after"})
        return JobWhen.model_validate(kept | {"days": said.get("days", before.days)})
    row = sorted(before.times) if _full_hours_in_a_row(before.times) else []
    first = said.get("from", row[0] if row else before.first)
    last = said.get("to", row[-1] if row else before.last)
    if first == last:
        first = last = None
    return JobWhen(
        every_minutes=said.get("every_minutes", 60 if row else before.every_minutes),
        first=first,
        last=last,
        days=said.get("days", before.days if first is not None else []),
    )


def next_in_words(when: JobWhen, now: datetime) -> str:
    """When the job is due next, as it stands behind “the rest comes”."""
    if (due := next_time(when, now)) is None:
        return "when it runs again"
    there = theirs(due)
    return f"at {clock_of(due)}" if there.date() == theirs(now).date() else f"on {there:%A} at {clock_of(due)}"


def over_at(when: JobWhen, now: datetime) -> datetime:
    """When what a run says at `now` is old: when the next one is due, for clock times with the day at the latest."""
    due = next_time(when, now)
    if due is not None and not when.times:
        return due
    local = now.astimezone()
    midnight = (local.replace(tzinfo=None) + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    day = max(midnight.astimezone(UTC), now + timedelta(hours=1))  # what comes just before midnight is seen too
    return day if due is None else min(day, due)


def _full_hours_in_a_row(times: list[str]) -> bool:
    hours = [int(time[:2]) for time in sorted(times) if time.endswith(":00")]
    return len(hours) == len(times) > 2 and hours == list(range(hours[0], hours[-1] + 1))  # noqa: PLR2004 - a row


def when_in_words(when: JobWhen) -> str:
    """The times as a person says them, for the terminal and for the Heinzel."""
    latest = getattr(when, "not_after", None)
    return f"{usual_in_words(when)}{but_words(when)}{f', if missed not after {latest}' if latest else ''}"


def usual_in_words(when: JobWhen) -> str:
    """The same without the days that are different."""
    if type(when) is JobWhen and (month := getattr(when, "of_month", None)):  # its own schedule says them itself
        clocks = usual_in_words(when.model_copy(update={"of_month": None})).removeprefix("every day").lstrip(", ")
        return f"on {month_words(month)}{'' if clocks.startswith('at ') else ','} {clocks}"
    days = ", ".join(day.capitalize() for day in _WEEK if day in when.days) or "every day"
    if when.every_minutes is not None:
        if when.every_minutes == _DAY and _from(when) is None:
            return "every day at 00:00"
        hours, rest = divmod(when.every_minutes, 60)
        often = (
            f"every {when.every_minutes} minutes" if rest else "every hour" if hours == 1 else f"every {hours} hours"
        )
        if (first := _from(when)) is not None:
            return f"{f'{days}, ' if when.days else ''}{often} from {first} to {when.last}"
        return f"{often}, day and night" if rest else f"{often}, on the hour, day and night"
    if not when.times:
        return by_rule(when) or "only when asked"
    times = sorted(when.times)
    return (
        f"{days}, every hour from {times[0]} to {times[-1]}"
        if _full_hours_in_a_row(times)
        else (f"{days} at {', '.join(times)}")
    )


def by_rule(when: JobWhen) -> str:
    """“when it is below 0 °C at home”; empty for a task that runs at times or only when asked."""
    if (rule := rule_in(when)) is None:
        return ""
    return rule.said.en if rule.said is not None else "on a trigger"


def zone_name() -> str:
    """The name of the zone the times mean, as the background service reads it: `TZ`, else /etc/localtime.

    Without a name, e.g. in a bare container, the offset of now.
    """
    _, _, linked = str(_LOCALTIME.resolve()).partition("zoneinfo/")
    for name in (os.environ.get("TZ", "").removeprefix(":"), linked):
        if name and is_timezone(name):
            return name
    return datetime.now().astimezone().tzname() or "UTC"


def moment_words(moment: datetime) -> str:
    """Friday, 2026-12-25, 13:05 (Europe/Berlin): day, date and time where the person is, for the model."""
    return f"{moment.astimezone():%A, %Y-%m-%d, %H:%M} ({zone_name()})"


def here_and_now() -> str:
    """What a message that waited hears about the time, on the clock of the device it came from."""
    if (zone := person_zone()) is None:
        return f"It is {moment_words(datetime.now(UTC))} at the workspace."
    return f"It is {datetime.now(zone):%A, %Y-%m-%d, %H:%M} on your person's own clock."

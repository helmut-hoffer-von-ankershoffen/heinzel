"""When an entry of a Heinzel's own schedule is due, how often it wakes it, and its one line in words (ADR 0206).

A time that was missed comes once, late. So hz asks at each look what came due since the entry last ran, and takes the
latest of it: a computer that slept, a clock that was set, a run that went on and a change of the summer time all end in
one run at most. After its end nothing comes, not even late.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._job_times",
    "heinzel.modules.heinzel._one_day",
    "heinzel.modules.heinzel._own_months",
    "heinzel.modules.heinzel._own_page_models",
    "heinzel.modules.heinzel._rule_models",
    "heinzel.modules.heinzel._two_places",
    "heinzel.modules.heinzel._with_sound",
]

import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import Final

from heinzel.modules.heinzel._job_times import by_rule, clock_times, next_time, usual_in_words
from heinzel.modules.heinzel._one_day import apart, but_words
from heinzel.modules.heinzel._own_models import LOOKS_EVERY, TURNS_A_DAY, OwnEntry, OwnPause, OwnWhen
from heinzel.modules.heinzel._own_months import month_words
from heinzel.modules.heinzel._own_page_models import page_of, page_words, watches, with_times
from heinzel.modules.heinzel._own_records import OwnFacts, Standing
from heinzel.modules.heinzel._rule_models import rule_in
from heinzel.modules.heinzel._senses_so import IN_WORDS, Condition
from heinzel.modules.heinzel._two_places import clock_of, differ_at, theirs, whose_clock
from heinzel.modules.heinzel._with_sound import WITH, rings

CAUGHT_UP: Final = timedelta(days=7)
"""How long after its one moment an entry still comes; after that nobody waits for it any more."""
GRACE: Final = timedelta(minutes=10)
"""What was due in the last minutes before the end may begin so shortly after it."""
_LOOKED_BACK: Final = (timedelta(hours=1), timedelta(days=1), timedelta(days=8), timedelta(days=62))
"""How far back hz looks for the latest time that was missed, and only then all of it."""
_AHEAD: Final = timedelta(days=1)
_FAR: Final = 57
"""How many days ahead hz counts for entries that don't come every week: eight weeks."""
_DAY: Final = 24 * 60
_WEEK: Final = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
_LAST_MINUTE: Final = "23:59"
_SECOND: Final = 2
_NAMES: Final = (
    "wake_me",
    "every_minutes",
    "paused_until",
    "job_list",
    "job_change",
    "job_tell",
    "needs-you",
    "every-time",
)
"""The names of tools and their fields, which only the AI reads."""
_NAME: Final = f"`?(?:{'|'.join(_NAMES)})`?"
_ALONE, _AMONG = re.compile(rf"\s*\(\s*{_NAME}[\s=:]*[\d:.+T-]*\s*\)"), re.compile(rf"(?<!\w){_NAME}(?!\w)(\s*=\s*)?")


@dataclass(frozen=True, slots=True)
class Kept:
    """One entry with what the records say about it."""

    entry: OwnEntry
    standing: Standing
    since: datetime
    """After this its times count: it was set, a pause ended, or it last ran."""

    @classmethod
    def new(cls, entry: OwnEntry, now: datetime) -> "Kept":
        """An entry that is not kept yet: none of its times has come."""
        return cls(entry, Standing(None, now), now)

    @property
    def left(self) -> int | None:
        """How many times are left of a number of times."""
        count = self.entry.when.count
        return None if count is None else max(0, count - self.standing.used)

    def over(self, now: datetime) -> bool:
        """Whether no time of it will come any more."""
        when = self.entry.when
        if when.once is not None:
            return self.standing.used > 0 or now > when.once + CAUGHT_UP
        if self.left == 0 or (when.until is not None and now > when.until + GRACE):
            return True
        return rule_in(when) is None and next_own(when, self.since) is None

    def missed(self, now: datetime) -> datetime | None:
        """The time of an entry that is over which never came; None when all came, or it is not over, or was paused."""
        when = self.entry.when
        turns = watches(when) or rule_in(when) is not None
        if not self.over(now) or self.left == 0 or self.entry.rests(now) or turns:
            return None
        return latest(self.entry.when, self.since, now)

    def ended(self, now: datetime) -> datetime:
        """When an entry that is over was given up."""
        when = self.entry.when
        end = when.once + CAUGHT_UP if when.once is not None else when.until
        return min(now, end if end is not None else self.since)


@dataclass(frozen=True, slots=True)
class Due:
    """An entry whose time has come."""

    kept: Kept
    meant_for: datetime
    missed: bool
    """Whether an earlier time of it was missed, too; this run does for all of them."""


def kept(entry: OwnEntry, standing: Standing, now: datetime) -> Kept:
    """The entry with the moment after which its times count: nothing is caught up on after a pause."""
    if standing.stopped and not (entry.pause is not None and entry.pause.by == "person"):
        entry = entry.model_copy(update={"pause": OwnPause(by="person")})
    # A run far ahead of now is from a clock that was wrong, and must not keep the next one away until then.
    moments = [standing.since, standing.last if standing.last is not None and standing.last - now < _AHEAD else None]
    if entry.pause is not None and entry.pause.until is not None and entry.pause.until <= now:
        moments.append(_goes_on_after(entry.pause.until))
    return Kept(entry, standing, max(each for each in moments if each is not None))


def _goes_on_after(end: datetime) -> datetime:
    """After this moment times count again when a pause lasted until `end`: what is due exactly then comes."""
    return end - timedelta(microseconds=1)


def next_own(when: OwnWhen, after: datetime) -> datetime | None:
    """The first time after `after`; None when there is none."""
    if rule_in(when) is not None:
        return None  # it comes when something is so, at no time known before (`_rules`)
    if when.once is not None:
        return when.once if when.once > after else None
    slot = next_time(when, after)
    while slot is not None and (when.until is None or slot <= when.until):
        if when.on(day := slot.astimezone().date()):
            return slot
        begins = day + timedelta(days=1)
        if when.starts is not None and when.starts > begins:  # a day with times of its own may come before
            begins = min((each for each in apart(when) if begins <= each < when.starts), default=when.starts)
        slot = next_time(when, _goes_on_after(datetime.combine(begins, time()).astimezone()))
    return None


def with_days(when: OwnWhen, now: datetime) -> OwnWhen:
    """The same, with its weeks counted from the first time it comes: after its first day, or after now without one."""
    if when.every_weeks is None:
        return when
    begins = _goes_on_after(datetime.combine(when.starts, time()).astimezone()) if when.starts is not None else now
    first = next_own(when.model_copy(update={"every_weeks": None, "not_on": [], "until": None, "but": None}), begins)
    return when if first is None else when.model_copy(update={"starts": first.astimezone().date()})


def _between(when: OwnWhen, after: datetime, until: datetime) -> list[datetime]:
    found = list[datetime]()
    while (slot := next_own(when, after)) is not None and slot <= until:
        found.append(slot)
        after = slot
    return found


def latest(when: OwnWhen, since: datetime, now: datetime) -> datetime | None:
    """The latest time after `since` that has come."""
    for back in _LOOKED_BACK:
        if found := _between(when, max(since, now - back), now):
            return found[-1]
        if now - back <= since:
            return None
    found = _between(when, since, now)
    return found[-1] if found else None


def due(each: Kept, now: datetime) -> Due | None:
    """The latest time of the entry that has come since it last ran; None when there is none."""
    if each.entry.rests(now) or each.over(now) or (found := latest(each.entry.when, each.since, now)) is None:
        return None
    first = next_own(each.entry.when, each.since)
    missed = first is not None and first < found and not watches(each.entry.when)  # a look that was missed is none
    return Due(each, found, missed=missed)


def next_at(each: Kept, now: datetime) -> datetime | None:
    """When the entry comes next; None when it is over, or paused until somebody says."""
    if each.over(now):
        return None
    begin, pause = max(now, each.since), each.entry.pause
    if pause is not None and each.entry.rests(now):
        if pause.until is None:
            return None
        begin = max(begin, _goes_on_after(pause.until))
    return next_own(each.entry.when, begin)


# How often it wakes the Heinzel ---------------------------------------------------------------------------------------


def _clocks(when: OwnWhen, day: date) -> list[str]:
    """The clock times of the entry on `day`."""
    if when.once is not None:
        local = when.once.astimezone()
        return [f"{local:%H:%M}"] if local.date() == day else []
    if not when.on(day):
        return []
    if (own := apart(when).get(day)) is not None:
        return own
    if when.every_minutes is not None and when.first is None:
        clocks = [f"{at // 60:02}:{at % 60:02}" for at in range(0, _DAY, when.every_minutes)]
    else:
        clocks = clock_times(when) if not when.days or _WEEK[day.weekday()] in when.days else []
    if when.until is None:
        return clocks
    end = when.until.astimezone()
    return [clock for clock in clocks if (day, clock) <= (end.date(), f"{end:%H:%M}")]


def _on(each: Kept, day: date, now: datetime) -> int:
    """How many times the entry still comes on `day`, at most; one that waits for something counts once."""
    if rule_in(each.entry.when) is not None:
        return 1 if each.left is None else min(1, each.left)
    local = now.astimezone()
    clocks = [clock for clock in _clocks(each.entry.when, day) if day > local.date() or clock > f"{local:%H:%M}"]
    most = len(clocks) if not watches(each.entry.when) else min(len(clocks), TURNS_A_DAY)
    return most if each.left is None else min(most, each.left)


def _skips(when: OwnWhen) -> bool:
    return bool(when.every_weeks or when.of_month or when.not_on or apart(when))


def wakes_a_day(entries: Iterable[Kept], woke: int, now: datetime) -> int:
    """How often these entries wake it on the fullest day to come; `woke`: how often they did today."""
    going, today = (
        [each for each in entries if not each.entry.rests(now) and not each.over(now)],
        now.astimezone().date(),
    )
    far = {n for each in going if _skips(each.entry.when) for n in range(8, _FAR)}
    days = {today + timedelta(days=n) for n in {*range(8), *far}}
    days |= {each.entry.when.starts + timedelta(days=n) for each in going if each.entry.when.starts for n in range(8)}
    days |= {each.entry.when.once.astimezone().date() for each in going if each.entry.when.once is not None}
    return max(
        sum(_on(each, day, now) for each in going) + (woke if day == today else 0) for day in days if day >= today
    )


def comes_less(each: Kept, then: OwnWhen, now: datetime) -> bool:
    """Whether with the times `then` it would come less often on some day of the next eight weeks, or end sooner."""
    was, today = each.entry.when, now.astimezone().date()
    if was.it_is != then.it_is or page_of(was) != page_of(then) or rule_in(was) != rule_in(then):
        return True
    sooner = then.until is not None and (was.until is None or then.until < was.until)
    fewer = then.count is not None and (was.count is None or then.count < was.count)
    new = Kept.new(each.entry.model_copy(update={"when": then}), now)
    days = {today + timedelta(days=n) for n in range(_FAR)}
    days |= {was.once.astimezone().date()} if was.once is not None else set[date]()
    looks = page_of(was) is not None and any(len(_clocks(then, day)) < len(_clocks(was, day)) for day in days)
    return sooner or fewer or looks or any(_on(new, day, now) < _on(each, day, now) for day in days)


# In words -------------------------------------------------------------------------------------------------------------


def day_words(moment: datetime, now: datetime) -> str:
    """“today”, “tomorrow”, “4 January”, with its year when it is far away."""
    return _named_day(theirs(moment).date(), theirs(now).date())


def _named_day(day: date, today: date) -> str:
    near = {today: "today", today + timedelta(days=1): "tomorrow"}.get(day)
    year = f" {day.year}" if day.year != today.year and day - today > timedelta(days=300) else ""
    return near or f"{day.day} {day:%B}{year}"


def moment_of(moment: datetime, now: datetime) -> str:
    """“today at 18:00”, “on 4 January at 09:00”."""
    day = day_words(moment, now)
    return f"{day if day in {'today', 'tomorrow'} else f'on {day}'} at {clock_of(moment)}"


def _end(until: datetime, now: datetime) -> str:
    """“18:00 today”, “28 December”: a last day has no clock time."""
    day = day_words(until, now)
    if f"{theirs(until):%H:%M}" == _LAST_MINUTE:
        return day
    if differ_at(until) is not None:
        return moment_of(until, now)
    return f"{clock_of(until)} {day if day in {'today', 'tomorrow'} else f'on {day}'}"


def _today(moment: datetime, now: datetime) -> bool:
    return moment.astimezone().date() == now.astimezone().date()


def _named(days: Iterable[date], now: datetime) -> str:
    """“2 February and 9 February”."""
    words = [_named_day(day, theirs(now).date()) for day in days]
    return " and ".join(filter(None, [", ".join(words[:-1]), *words[-1:]]))


def when_of(when: OwnWhen, now: datetime | None = None, times: Callable[[str], str] = str, language: str = "") -> str:
    """“every hour until 18:00 today”; `times` says hz's few words in `language`, and touches nobody else's."""
    now = now or datetime.now().astimezone()
    if (page := page_of(when)) is not None:
        return with_times(page, times(_when_of(when.model_copy(update={"page": None}), now)), language)
    return times(_when_of(when, now))


def _when_of(when: OwnWhen, now: datetime) -> str:
    if when.once is not None:
        return f"{moment_of(when.once, now)}, once"
    if rule_in(when) is not None:
        times = "" if when.count is None else ", once" if when.count == 1 else f", {when.count} times"
        return by_rule(when) + times + (f" until {_end(when.until, now)}" if when.until is not None else "")
    again = usual_in_words(when) if when.it_is is None else _when_it_is(when, when.it_is)
    again = again.removesuffix(", day and night").removesuffix(", on the hour")
    if when.until is not None and f"{when.until.astimezone():%H:%M}" == when.last and _today(when.until, now):
        again = again.removesuffix(f" to {when.last}")  # the end says it already
    if when.until is not None and _today(when.until, now) and not when.days:
        again = again.removeprefix("every day, ").removesuffix(f" to {when.until.astimezone():%H:%M}")
    today = now.astimezone().date()
    if when.of_month:
        times = again.removeprefix("every day").lstrip(", ")
        again = f"on {month_words(when.of_month)}{'' if times.startswith('at ') else ','} {times}"
    if when.every_weeks is not None:
        again = f"every {'second week' if when.every_weeks == _SECOND else f'{when.every_weeks} weeks'}, {again}"
    if when.starts is not None and when.starts > today:
        again += f" from {_named([when.starts], now)}"
    if when.count is not None:
        again += ", once" if when.count == 1 else f", {when.count} times"
    end = f" until {_end(when.until, now)}" if when.until is not None else ""
    off = [day for day in when.not_on if day >= today]
    return again + whose_clock(now) + end + (f", not on {_named(off, now)}" if off else "") + but_words(when, now)


def _when_it_is(when: OwnWhen, it_is: Condition) -> str:
    """“when it rains, from 08:00 to 22:00”."""
    within = usual_in_words(when).replace(f"every {LOOKS_EVERY} minutes", "", 1).removesuffix(", day and night")
    within = " ".join(within.split()).removesuffix("from 00:00 to 23:55").strip(" ,")
    return f"when {IN_WORDS[it_is]}{f', {within}' if within else ''}"


def pause_of(pause: OwnPause | None, now: datetime | None = None) -> str:
    """“paused until 4 January, the bakery is closed”; “on” for one that is not paused."""
    if pause is None:
        return "on"
    now = now or datetime.now().astimezone()
    end = ""
    if pause.until is not None:
        midnight = f"{theirs(pause.until):%H:%M}" == "00:00"
        end = f" until {day_words(pause.until, now)}" + ("" if midnight else f" at {clock_of(pause.until)}")
    return f"paused{end}" + (f", {pause.why}" if pause.why else "")


def in_plain_words(text: str) -> str:
    """The text without the names of tools and fields: in brackets they go, else they are words again."""

    def words(found: re.Match[str]) -> str:
        return found[0].strip("` ").partition("=")[0].strip("` ").replace("_", " ") + (" " if found[1] else "")

    return _AMONG.sub(words, _ALONE.sub("", text))


def line_of(each: Kept, now: datetime) -> str:
    """The whole entry in one line: “looks for the parcel, every hour until 18:00 today”."""
    line, page = _line(each, now), page_of(each.entry.when)
    kept = page_words(page) if page is not None else line  # an address stays as it is, letter for letter
    return kept.join(map(in_plain_words, line.split(kept))) if page is not None else in_plain_words(line)


def _line(each: Kept, now: datetime) -> str:
    entry = each.entry
    if (missed := each.missed(now)) is not None:
        return f"{entry.what}: was meant for {moment_of(missed, now)} and did not come"
    if each.over(now):
        return f"{entry.what}: over"
    by = f", by the skill “{entry.skill.replace('-', ' ')}”" if entry.skill else ""
    ends = f", “{entry.ends_when}”" if entry.ends_when else ""
    line = f"{entry.what}, {when_of(entry.when, now)}{ends}{by}{where_of(entry)}{sound_of(entry)}"
    return f"{line}: {pause_of(entry.pause, now)}" if entry.rests(now) else line


_WHERE: Final = {"phone": ", on your phone", "here": ", here in hz", "both": ", here and on your phone"}


def where_of(entry: OwnEntry) -> str:
    """Where its notification comes, for the end of a line; empty when hz decides or none is sent."""
    return _WHERE[entry.where] if entry.where is not None and entry.tell != "never" else ""


def sound_of(entry: OwnEntry) -> str:
    """That its notification makes a sound, for the end of a line; empty when it makes none."""
    return f", {WITH}" if rings(entry) else ""


__all__ = [
    "CAUGHT_UP",
    "Due",
    "Kept",
    "OwnFacts",
    "due",
    "kept",
    "latest",
    "line_of",
    "next_at",
    "sound_of",
    "wakes_a_day",
    "where_of",
]

"""What is different about a Heinzel, in hz's own lines (ADR 0220); how one looks is `_look_words`.

One line for each thing, for the chat where the person asked: a new Heinzel, a new name, another look, a job that came
or went. The lines about a changed job and about what one is there for are those of `_said_changes`. They speak German
or English like the person's last message.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._job_model",
    "heinzel.modules.heinzel._job_times",
    "heinzel.modules.heinzel._job_unread",
    "heinzel.modules.heinzel._look_words",
    "heinzel.modules.heinzel._said_changes",
    "heinzel.modules.heinzel._said_language",
    "heinzel.modules.heinzel._two_places",
    "heinzel.modules.heinzel._with_sound",
]

import re
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta
from typing import TYPE_CHECKING, Final

from heinzel import HeinzelError
from heinzel.modules.heinzel._job_model import runs_line
from heinzel.modules.heinzel._job_times import next_time, when_in_words
from heinzel.modules.heinzel._job_unread import unmarked
from heinzel.modules.heinzel._look_words import look_words
from heinzel.modules.heinzel._said_changes import SAID, job_line, quoted, role_line, soon, without_repeating
from heinzel.modules.heinzel._said_language import Called, language_of, times
from heinzel.modules.heinzel._two_places import by_whose_clock, on_the_clock, person_zone
from heinzel.modules.heinzel._with_sound import rings

if TYPE_CHECKING:
    from collections.abc import Mapping

    from heinzel.modules.heinzel._job_journal import StandingJob
    from heinzel.modules.heinzel._look_words import Dress
    from heinzel.modules.heinzel._personal_profile import PersonalProfile

_ONLY_A_DAY: Final = (
    " Did your person want only one day different, and not a rest from everything? Then this was wrong: call "
    "heinzel_change again now with state resume and one_day."
)
"""Said after a pause: today's run is gone with it too."""
_GERMAN: Final = {
    "{who} is new here: {title}, {runs}.": "{who} ist neu dabei: {title}, {runs}.",
    "{who} does this too now: {title}, {runs}.": "{who} macht jetzt auch das: {title}, {runs}.",
    "{who} does this no more: {title}, {runs}.": "{who} macht das nicht mehr: {title}, {runs}.",
    "Next: {soon}.": "Als Nächstes: {soon}.",
    "{who} makes a sound with its notifications now.": "{who} macht bei Mitteilungen ab jetzt einen Ton.",
    "{old} is called {who} now.": "{old} heißt jetzt {who}.",
    "{who} looks different now: {look}.": "{who} sieht jetzt anders aus: {look}.",
    "{who} looks as before again: {look}.": "{who} sieht wieder aus wie vorher: {look}.",
    "{who} goes by these tags now: {tags}.": "{who} hat jetzt diese Stichworte: {tags}.",
    "{who} has no tags now.": "{who} hat jetzt keine Stichworte.",
    "{who} is retired. You can bring it back.": "{who} ist im Ruhestand. Du kannst {who} zurückholen.",
    "{who} is back. Its jobs stay paused until you start them.": "{who} ist wieder da. Die Aufgaben pausieren, bis du "
    "sie startest.",
    "{who} is back.": "{who} ist wieder da.",
    "Undone: {what} is gone.": "Rückgängig gemacht: {what} ist weg.",
    "Undone: {what} is there again.": "Rückgängig gemacht: {what} ist wieder da.",
    "Undone: {what} is as it was before.": "Rückgängig gemacht: {what} ist wie vorher.",
    "Undone: {who} goes by these tags again: {tags}.": "Rückgängig gemacht: {who} hat wieder diese Stichworte: {tags}.",
    "Undone: {who} has no tags again.": "Rückgängig gemacht: {who} hat wieder keine Stichworte.",
    "Undone. {talk}": "Rückgängig gemacht. {talk}",
    "How hard it thinks in the talk: {now}.": "Nachgedacht wird im Gespräch: {now}.",
    "Its model in the talk: {now}.": "Das Modell im Gespräch: {now}.",
    "Undone: the tags are as they were before.": "Rückgängig gemacht: Die Stichworte sind wie vorher.",
    "The last change is undone.": "Die letzte Änderung ist rückgängig gemacht.",
}
"""These lines in German, by the English ones. A Heinzel is never he or she."""


def _say(language: str, line: str, **parts: str) -> str:
    return (_GERMAN[line] if language == "German" else line).format(**parts)


@dataclass(frozen=True, slots=True)
class Stand:
    """How one Heinzel stands at a moment."""

    profile: "PersonalProfile"
    role: str
    jobs: "Mapping[str, StandingJob]" = field(default_factory=dict[str, "StandingJob"])
    retired: bool = False


_LONGEST_PAUSE: Final = 366
"""In days."""
_DAYS: Final = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")


def with_a_doubt(said: str, state: str | None) -> str:
    """`said` with what to do if only one day was meant, after a pause that counts already and waits on no card."""
    return f"{said}{_ONLY_A_DAY}" if state == "pause" and said.startswith("Done") else said


def until_when(words: str, now: datetime | None = None) -> datetime:
    """When a pause ends: “Monday”, “tomorrow”, “Monday 14:00”, “14:00”, “2026-12-28” or “2026-12-28 14:00”.

    A day alone is its begin, on the person's clock.

    Raises:
        HeinzelError: If that is no time, or none that is still to come; the text is for the model.
    """
    zone = person_zone()
    here = (now or datetime.now(UTC)).astimezone(zone)
    said = " ".join(words.casefold().replace(" at ", " ").split())
    day, _, clock = said.partition(" ")
    if ":" in day and "-" not in day:
        day, clock = "today", day
    ahead = {"today": 0, "tomorrow": 1} | {
        name: (number - here.weekday() - 1) % 7 + 1 for number, name in enumerate(_DAYS)
    }
    try:
        if day in ahead:
            date, at = here.date() + timedelta(days=ahead[day]), time.fromisoformat(clock or "00:00")
            until = on_the_clock(datetime.combine(date, at), zone)
        else:
            until = datetime.fromisoformat(said.upper())
            until = until.astimezone(zone) if until.tzinfo else on_the_clock(until, zone)
    except ValueError:
        until = here
    if not here < until < here + timedelta(days=_LONGEST_PAUSE):
        msg = "pause_until is a day or a time to come, such as Monday, tomorrow 14:00 or 2026-12-28"
        raise HeinzelError(msg)
    return until


def past(words: str, now: datetime | None = None) -> tuple[datetime, datetime]:
    """The time somebody asks about, from its begin to before its end: “yesterday”, “last week”, “since Monday”.

    Raises:
        HeinzelError: If hz can't tell; the text is for the model.
    """
    zone = person_zone()
    here = (now or datetime.now(UTC)).astimezone(zone)
    said = " ".join(words.casefold().replace("the ", "").split())
    day, since = said.removeprefix("since ").removeprefix("last ").removeprefix("on "), said.startswith("since ")
    today, long = here.date(), 1
    if day == "week":
        begins = today - timedelta(days=today.weekday() + 7)
        long = 7
    elif day == "this week":
        begins, since = today - timedelta(days=today.weekday()), True
    elif day in {"today", "yesterday"}:
        begins = today - timedelta(days=day == "yesterday")
    elif day in _DAYS:
        back = (today.weekday() - _DAYS.index(day)) % 7
        begins = today - timedelta(days=back or (7 if said.startswith("last ") else 0))
    else:
        try:
            begins = date.fromisoformat(f"{day}-01" if re.fullmatch(r"\d{4}-\d{2}", day) else day)
        except ValueError:
            msg = "`when` is a time that was, such as today, yesterday, Monday, last week, since Monday or 2026-12-22"
            raise HeinzelError(msg) from None
        if len(day) == len("2026-12"):
            long = ((begins + timedelta(days=31)).replace(day=1) - begins).days
    start = on_the_clock(datetime.combine(begins, time()), zone)
    ends = here if since else min(here, on_the_clock(datetime.combine(begins + timedelta(days=long), time()), zone))
    if start > here:
        msg = "That time is still to come, so nobody has done anything in it"
        raise HeinzelError(msg)
    return start, ends


_UNDONE: Final = {"made": "Undone: {what} is gone.", "removed": "Undone: {what} is there again."}


def undone_line(what: str, kind: str, language: str) -> str:
    """What was taken back, and how it is now; without a name where the chat may not hear it. `kind`: of the change."""
    if not what:
        return _say(language, "The last change is undone.")
    return _say(language, _UNDONE.get(kind, "Undone: {what} is as it was before."), what=quoted(what, language))


def _job(language: str, line: str, who: str, job: "StandingJob") -> str:
    """One line about a job that came or went; of one that came its next time while it is on, and what it runs on."""
    runs = times(language, by_whose_clock(when_in_words(job.job.when)))
    said, now = _say(language, line, who=who, title=quoted(job.job.title, language), runs=runs), datetime.now(UTC)
    if line.startswith("{who} does this no more"):
        return said
    if rings(job.job):
        said += f" {_say(language, '{who} makes a sound with its notifications now.', who=who)}"
    if not job.paused and (due := next_time(job.job.when, now)) is not None:
        said += f" {_say(language, 'Next: {soon}.', soon=times(language, soon(due, now)))}"
    on = runs_line(getattr(job.job, "runs_on", None), language)  # an older hz in memory has no such field
    return f"{said} {on}" if on else said


def new_lines(name: str, now: Stand) -> list[str]:
    """What hz says of a Heinzel that has just been made."""
    language = language_of(name)
    return [_job(language, "{who} is new here: {title}, {runs}.", unmarked(name), job) for job in now.jobs.values()]


def tags_line(name: str, tags: list[str]) -> str:
    """What one goes by from now on."""
    language, who = language_of(name), unmarked(name)
    if not tags:
        return _say(language, "{who} has no tags now.", who=who)
    return _say(language, "{who} goes by these tags now: {tags}.", who=who, tags=", ".join(tags))


def tags_back_line(name: str, tags: str, language: str) -> str:
    """What one goes by again after an Undo; `name` is empty where the chat may not hear all of that."""
    if not name:
        return _say(language, "Undone: the tags are as they were before.")
    if not tags:
        return _say(language, "Undone: {who} has no tags again.", who=unmarked(name))
    return _say(language, "Undone: {who} goes by these tags again: {tags}.", who=unmarked(name), tags=tags)


_IN_THE_TALK: Final = {"model": "Its model in the talk: {now}.", "effort": "How hard it thinks in the talk: {now}."}
_TALK: Final = {
    "its usual model": "wie sonst",
    "as usual": "so gründlich wie sonst",
    "Low": "Niedrig",
    "Medium": "Mittel",
    "High": "Hoch",
    "Extra high": "Sehr hoch",
    "Max": "Maximal",
}
"""What `_talk_model.words_of` says, in German."""


def talk_back_line(now: "Mapping[str, str]", language: str) -> str:
    """On which model and how hard it thinks in the talk again after an Undo, as `_talk_model.words_of` says it."""
    german = _TALK if language == "German" else {}
    said = [
        _say(language, line, now=german.get(now[what], now[what])) for what, line in _IN_THE_TALK.items() if what in now
    ]
    return _say(language, "Undone. {talk}", talk=" ".join(said))


def lines(  # noqa: PLR0913 - how it stood and stands, and how that is told
    before: Stand, now: Stand, language: str, *, words: bool = True, dress: "Dress | None" = None, back: bool = False
) -> list[str]:
    """What is different about one Heinzel; empty when nothing is.

    `words`: also what it is there for and what its jobs say, which `JobTools` tells of the Heinzel itself. `dress`:
    what the theme draws otherwise. `back`: it was taken back, so it looks as it did before.
    """
    name = Called(now.profile.name, language)
    who, said = unmarked(name), list[str]()
    if now.retired and not before.retired:
        return [_say(language, "{who} is retired. You can bring it back.", who=who)]
    if before.retired and not now.retired:
        paused = any(job.paused for job in now.jobs.values())
        line = "{who} is back. Its jobs stay paused until you start them." if paused else "{who} is back."
        said.append(_say(language, line, who=who))
    if before.profile.name != now.profile.name:
        said.append(_say(language, "{old} is called {who} now.", who=who, old=unmarked(before.profile.name)))
    look, was = now.profile.appearance, before.profile.appearance
    if look != was:
        line = "{who} looks as before again: {look}." if back else "{who} looks different now: {look}."
        said.append(_say(language, line, who=who, look=look_words(look, was, language, dress)))
    if words and (role := role_line(name, before.role, now.role)):
        said.append(role)
    for job_id, job in now.jobs.items():
        if job_id not in before.jobs:
            said.append(_job(language, "{who} does this too now: {title}, {runs}.", who, job))
        elif words and (line := job_line(name, before.jobs[job_id], job, only=len(now.jobs) == 1)):
            said.append(line)
    gone = [job for job_id, job in before.jobs.items() if job_id not in now.jobs]
    return [*said, *(_job(language, "{who} does this no more: {title}, {runs}.", who, job) for job in gone)]


def left_to_say(answer: str, said: list[str]) -> str:
    """The model's answer without the lines hz has just said above it, for some models write them down once more."""
    if not said:
        return answer
    rest = [line for line in without_repeating(answer).splitlines() if line.strip() not in said]
    return "\n".join(rest).strip()


def once_said(heard: list[str]) -> str:
    """What several steps of one change say to the model, with what they all say said once, at the end."""
    said = " ".join(each.replace(SAID, "").strip() for each in heard)
    return f"{said} {SAID}" if any(SAID in each for each in heard) else said

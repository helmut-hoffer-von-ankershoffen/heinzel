"""How a Heinzel is, worked out from what happened to it; no AI, no clock and no file in here (ADR 0221).

A Heinzelmännchen is a helper: helping is what makes it tick. Done work makes it happy, and so does company; nothing to
do leaves it calm, a whole day without work or a word bores it, and what gets it down is being tripped up. Its person is
never the reason: a question waits, a draft did not fit.

A mood is a word, a face and a sentence. Nothing reads it to decide how a Heinzel works.

A file of its own, which no published hz has loaded (ADR 0180).
"""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Final, Literal, get_args

from pydantic import AwareDatetime, Field

from heinzel.spec._model import BaseModel

Mood = Literal["overjoyed", "happy", "calm", "bored", "restless", "down", "needs-help", "asleep"]
Kind = Literal[
    "done",
    "partly",
    "failed",
    "late",
    "taken",
    "turned-down",
    "waits",
    "thanked",
    "no-net",
    "mac-busy",
    "sun",
    "snow",
    "talked",
    "exchanged",
    "quiet",
]
KINDS: Final[frozenset[str]] = frozenset(get_args(Kind))

SCALE: Final[tuple[Mood, ...]] = ("needs-help", "down", "restless", "calm", "happy", "overjoyed")
"""From the lowest to the highest; a Heinzel may move itself one step on it. One asleep is not on it, and one
that is bored stands between calm and restless: a step up from there is calm, a step down restless."""
_CALM: Final = SCALE.index("calm")

A_DAY: Final = timedelta(days=1)
"""So long something counts in full. In the second day the mood is a step nearer to calm, and then it is calm."""
WAITS_LONG: Final = timedelta(hours=6)
"""From then on a question to its person has waited long."""
TOO_LATE: Final = timedelta(hours=1)
"""A run that began so long after its time was late, for example because the computer slept."""
LATE_COUNTS: Final = timedelta(hours=3)
"""How long it minds that; then the work is done, and that is what counts."""
MUCH: Final = 3
"""So many pieces of work in a day are much."""
AGAIN_AND_AGAIN: Final = 3
MORE_THAN_ONCE: Final = 2
MOST_FACTS: Final = 5
_QUIET: Final = (22, 6)
"""The quiet hours, by the clock of its person."""
_TALKS: Final = timedelta(minutes=30)
_A_WEEK: Final = 7
COMPANY: Final = frozenset({"talked", "exchanged"})
"""What makes it happy without any work, and never hides what went wrong."""
BORED_AFTER: Final = timedelta(hours=16)
"""So many waking hours without a word and without work, which is one whole day."""
_WORDS: Final[dict[Mood, str]] = {
    "bored": "a bit bored",
    "restless": "a bit restless",
    "down": "a bit down",
    "needs-help": "needs help",
}
_FACTS: Final[dict[Kind, str]] = {
    "done": "{job} done",
    "partly": "{job} done, but not all of it",
    "failed": "{job} did not get done",
    "late": "{job} came late",
    "taken": "a suggestion was taken",
    "turned-down": "a suggestion was turned down",
    "waits": "a question is open",
    "thanked": "a thank you",
    "no-net": "the net is away",
    "mac-busy": "its Mac has far too much to do",
    "sun": "the sun is out",
    "snow": "it snows",
    "talked": "a talk with the person",
    "exchanged": "an exchange with {job}",
    "quiet": "nothing has happened and nobody has written",
}
_WEIGHS_DOWN: Final = frozenset({"no-net", "mac-busy"})
"""The surroundings that make work harder; the others are nice to look at."""


@dataclass(frozen=True, slots=True)
class Happened:
    """One thing that happened to a Heinzel."""

    kind: Kind
    at: datetime
    job: str = ""
    """The job it is about, so that a later run of it that worked makes up for one that failed."""
    title: str = ""


@dataclass(frozen=True, slots=True)
class Said:
    """What the Heinzel said of its mood itself."""

    at: datetime
    step: int = 0
    words: str = ""
    why: str = ""


class MoodFact(BaseModel):
    """One of the things that made a mood; the same thing several times is one."""

    kind: Kind = Field(
        description="What happened: a run was `done`, `partly` done, `failed` or `late`; a suggestion was `taken` or "
        "`turned-down`; a question `waits` for a long time; the person said thank you. Of its surroundings: there is "
        "`no-net`, its Mac has far too much to do, the `sun` is out, or there is `snow`. Company: it `talked` with its "
        "person, or `exchanged` messages with another Heinzel. And `quiet`: none of all this for a whole day."
    )
    at: AwareDatetime = Field(description="When, the last time.")
    title: str = Field(default="", description="The job, or the other Heinzel; empty when it is about none.")
    times: int = Field(default=1, ge=1, description="How often in the last two days.")


class HeinzelMood(BaseModel):
    """How a Heinzel is, and why."""

    mood: Mood = Field(description="How it is now. It never changes how well it works.")
    by_facts: Mood = Field(description="What hz works out from what happened; `mood` is one step from it at most.")
    facts: list[MoodFact] = Field(default_factory=list[MoodFact], description="What led there, the newest first.")
    said: str = Field(default="", description="Its own sentence about it; empty when it said none since then.")
    why: str = Field(default="", description="Why it moved its mood a step, in its own words.")


def moved(mood: Mood, step: int) -> Mood:
    """The mood a `step` higher or lower on the scale."""
    if mood == "bored" and step:
        return "calm" if step > 0 else "restless"
    if mood not in SCALE:
        return mood
    return SCALE[max(0, min(len(SCALE) - 1, SCALE.index(mood) + step))]


def moved_by(mood: HeinzelMood) -> int:
    """The step the Heinzel itself has moved from what happened: 1, 0 or -1."""
    if mood.by_facts == "bored":
        return {"calm": 1, "restless": -1}.get(mood.mood, 0)
    if mood.mood not in SCALE or mood.by_facts not in SCALE:
        return 0
    return SCALE.index(mood.mood) - SCALE.index(mood.by_facts)


def mood_of(  # noqa: PLR0913 - what happened, when it is, and what keeps it awake
    happened: Iterable[Happened],
    now: datetime,
    *,
    said: Said | None = None,
    around: Iterable[Happened] = (),
    quiet_since: datetime | None = None,
    may_sleep: bool = False,
    due: datetime | None = None,
    spoke: datetime | None = None,
) -> HeinzelMood:
    """How it is at `now`, which is in the time zone of its person.

    `around`: how it is where it lives, which moves it a step at most and never hides what went wrong.
    `quiet_since`: since when nobody spoke with it and nothing was done; None when it can't be bored.
    `may_sleep`: nobody is asking it right now. `due`: when it works next. `spoke`: when somebody last wrote to it.
    """
    found = sorted((_not_later(each, now) for each in happened), key=lambda each: each.at, reverse=True)
    known, company = [each for each in found if each.kind not in COMPANY], _company(found, now)
    lately = [each for each in known if now - each.at < 2 * A_DAY]
    by_facts, quiet = _faded(known, now), list[Happened]()
    if by_facts == "calm" and company:
        by_facts = "happy"
    elif by_facts == "calm" and quiet_since is not None and waking(quiet_since, now) >= BORED_AFTER:
        by_facts, quiet = "bored", [Happened("quiet", quiet_since)]
    if may_sleep and by_facts != "needs-help" and _sleeps(now, due, spoke):
        by_facts = "asleep"
    by_facts, felt = _moved_by_its_surroundings(by_facts, around)
    counts = said is not None and now - said.at < A_DAY and not any(each.at > said.at for each in lately)
    own = said if said is not None and counts else Said(now)
    return HeinzelMood(
        mood=moved(by_facts, max(-1, min(1, own.step))),
        by_facts=by_facts,
        facts=[
            *_facts(quiet),
            *_facts(sorted([*lately, *company], key=lambda each: each.at, reverse=True)),
            *_facts(felt),
        ][:MOST_FACTS],
        said=own.words,
        why=own.why,
    )


def _company(found: Iterable[Happened], now: datetime) -> list[Happened]:
    """The company of the last day, each partner once."""
    last = dict[tuple[Kind, str], Happened]()
    for each in found:
        if each.kind in COMPANY and now - each.at < A_DAY:
            last.setdefault((each.kind, each.job), each)
    return list(last.values())


def waking(since: datetime, now: datetime) -> timedelta:
    """How much of the time between the two was no quiet hour: waiting at night is not boredom."""
    begin, end = _QUIET
    since, awake = since.astimezone(now.tzinfo), timedelta()
    day = since.replace(hour=0, minute=0, second=0, microsecond=0)
    while day < now and awake < BORED_AFTER:
        awake += max(min(day.replace(hour=begin), now) - max(day.replace(hour=end), since), timedelta())
        day += A_DAY
    return awake


def _moved_by_its_surroundings(mood: Mood, around: Iterable[Happened]) -> tuple[Mood, list[Happened]]:
    """The mood after them, and those that did it. Work and company count more: only one that is calm minds them."""
    here = list(around)
    if mood != "calm" or not here:
        return mood, []
    weighs = [each for each in here if each.kind in _WEIGHS_DOWN]
    return ("restless", weighs) if weighs else ("happy", here)


def _not_later(each: Happened, now: datetime) -> Happened:
    """A moment that has not come yet, for the clock was put back, is now."""
    return each if each.at <= now else Happened(each.kind, now, each.job, each.title)


def _faded(known: Sequence[Happened], now: datetime) -> Mood:
    """By the last day; when nothing happened in it, by the day before that, a step nearer to calm."""
    newest = known[0].at if known else None
    if newest is None or now - newest >= 2 * A_DAY:
        return "calm"
    if now - newest < A_DAY:
        return _rules(known, now)
    then = SCALE.index(_rules(known, newest))
    return SCALE[then + (then < _CALM) - (then > _CALM)]


def _rules(known: Sequence[Happened], now: datetime) -> Mood:
    """What the last day before `now` makes of it, the newest first; the first rule that fits counts."""
    day = [each for each in known if now - each.at < A_DAY]
    count = {kind: sum(each.kind == kind for each in day) for kind in get_args(Kind)}
    runs = [each for each in known if each.kind in {"done", "partly", "failed"}]
    in_a_row = max(_failed_in_a_row(runs, now), *(_failed_in_a_row(runs, now, job) for job in _jobs(runs)), 0)
    if in_a_row >= AGAIN_AND_AGAIN:
        return "needs-help"
    if in_a_row or _did_not_fit(day) >= MORE_THAN_ONCE:
        return "down"
    if count["waits"] or _was_late(day, now):
        return "restless"
    good = count["done"] + count["taken"]
    all_of_it = not (count["failed"] or count["partly"] or count["turned-down"])
    if good >= MUCH and all_of_it and (count["taken"] or count["thanked"]):
        return "overjoyed"
    return "happy" if good or count["thanked"] else "calm"


def _jobs(runs: Iterable[Happened]) -> set[str]:
    return {each.job for each in runs}


def _failed_in_a_row(runs: Sequence[Happened], now: datetime, job: str | None = None) -> int:
    """How many of the newest `runs`, of one job or of all, failed one after the other; none when that is long over."""
    row = 0
    for each in (run for run in runs if job in {None, run.job}):
        if each.kind != "failed" or (row == 0 and now - each.at >= A_DAY):
            break
        row += 1
    # Over all jobs a single failure says nothing that the job itself does not: another one may have made up for it.
    return row if job is not None or row >= AGAIN_AND_AGAIN else 0


def _did_not_fit(day: Iterable[Happened]) -> int:
    """How many suggestions did not fit since the last one that did."""
    count = 0
    for each in day:
        if each.kind == "taken":
            break
        count += each.kind == "turned-down"
    return count


def _was_late(day: Iterable[Happened], now: datetime) -> bool:
    """Whether its last piece of work came late, a short while ago."""
    late = next((each for each in day if each.kind == "late"), None)
    return (
        late is not None
        and now - late.at < LATE_COUNTS
        and not any(each.kind == "done" and each.at > late.at for each in day)
    )


def _sleeps(now: datetime, due: datetime | None, spoke: datetime | None) -> bool:
    """In quiet hours, with nothing to do before they end; in the legend they work while the people sleep."""
    begin, end = _QUIET
    if end <= now.hour < begin or (spoke is not None and now - spoke < _TALKS):
        return False
    morning = now.replace(hour=end, minute=0, second=0, microsecond=0) + (A_DAY if now.hour >= begin else timedelta())
    return due is None or due >= morning


def _facts(lately: Sequence[Happened]) -> list[MoodFact]:
    """The same thing once, with how often; what is not good first keeps its place when there are too many."""
    found: dict[tuple[str, str], MoodFact] = {}
    for each in lately:
        key = (each.kind, each.job)
        before = found.get(key)
        found[key] = (
            before.model_copy(update={"times": before.times + 1})
            if before is not None
            else MoodFact(kind=each.kind, at=each.at, title=each.title)
        )
    facts = list(found.values())
    if len(facts) > MOST_FACTS:
        first = sorted(facts, key=lambda fact: fact.kind in {"done", "partly", "late"})[:MOST_FACTS]
        facts = [fact for fact in facts if fact in first]
    return facts


def word_of(mood: Mood) -> str:
    """The mood as one says it."""
    return _WORDS.get(mood, mood)


def in_words(mood: HeinzelMood, now: datetime, most: int = MOST_FACTS) -> str:
    """The mood and what led there in one line, for a model; its own sentence comes from the Heinzel itself."""
    return f"{word_of(mood.mood)}: {because(mood, now, most)}"


def because(mood: HeinzelMood, now: datetime, most: int = MOST_FACTS) -> str:
    """What led there by hz's records, the newest first; never the Heinzel's own reason, which is `why`."""
    return "; ".join(_fact(fact, now) for fact in mood.facts[:most]) or "nothing happened lately"


def _fact(fact: MoodFact, now: datetime) -> str:
    if fact.kind == "exchanged":
        what = _FACTS[fact.kind].format(job=fact.title or "another Heinzel")
    else:
        what = _FACTS[fact.kind].format(job=f"“{fact.title}”" if fact.title else "a job")
    at = fact.at.astimezone(now.tzinfo)
    days = (now.date() - at.date()).days
    if fact.kind == "quiet":
        return f"{what} since {f'{at:%A}' if days < _A_WEEK else f'{at:%-d %B}'}"
    if fact.kind in COMPANY:  # without the time: that is another one after each word, and the line stays in the talk
        return f"{what}, {'today' if days == 0 else 'yesterday'}"
    when = f"{'today' if days == 0 else 'yesterday' if days == 1 else f'{at:%A}'} {at:%H:%M}"
    return f"{what} {fact.times} times, last {when}" if fact.times > 1 else f"{what}, {when}"

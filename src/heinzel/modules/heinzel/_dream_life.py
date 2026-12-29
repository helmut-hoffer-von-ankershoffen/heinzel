"""The life of a Heinzel so far, in a few lines: born, turning points, and days that become weeks and months (ADR 0223).

hz makes it anew each night, from the record and never from the lines of the night before: summing up what was summed
up drifts.
It counts and dates everything itself. The only words of an AI are the sentences for single days, which were checked
against the talk when they were written; a week or a month takes one of them over, letter for letter.

A turn hears ten lines at most, as the last night left them: `life_told`. The page of the Heinzel shows all of them.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._about_itself",
    "heinzel.modules.heinzel._crew_tools",
    "heinzel.modules.heinzel._job_records",
    "heinzel.modules.heinzel._look_now",
    "heinzel.modules.heinzel._look_words",
    "heinzel.modules.heinzel._mood_journal",
    "heinzel.modules.heinzel._older_in_memory",
]

import contextlib
from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import TYPE_CHECKING, Any, Final, Literal, cast

from pydantic import ValidationError

from heinzel import HeinzelError, SessionEvent
from heinzel.modules.heinzel._about_itself import withheld
from heinzel.modules.heinzel._crew_tools import own_words
from heinzel.modules.heinzel._dream_models import DreamDay
from heinzel.modules.heinzel._job_records import ANSWERED, CREW, RESTORED, RETIRED, SAVED
from heinzel.modules.heinzel._look_now import last_dress
from heinzel.modules.heinzel._look_words import look_words
from heinzel.modules.heinzel._mood_journal import happened_in
from heinzel.modules.heinzel._older_in_memory import profile_of

if TYPE_CHECKING:
    from heinzel.modules.heinzel._session_crud import SessionCrud

MOST_LINES: Final = 10
MOST_ON_PAGE: Final = 12_000
"""How many letters of it stand on the page: some years."""
MOST_BYTES: Final = 1_200
"""The most of it a turn hears."""
DREAMED: Final = "dream.ended"
_DAYS: Final = 7
"""So long a day has a line of its own; then it goes into its week."""
_WEEKS: Final = 35
"""So many days a week has a line of its own; then it goes into its month."""
_IN_MONTHS: Final = 45
_IN_WEEKS: Final = 10
"""A time longer than so many days is told in months, or in weeks, when somebody looks at one part of it."""
_BEST: Final = 3
_WORST: Final = -2
"""A day counts as the best or the worst one only from here on: one job done makes no best day."""
_WORTH: Final = {"done": 1, "taken": 1, "thanked": 2, "failed": -1, "turned-down": -1}
_PROFILE: Final = "profile.updated"


type Kind = Literal["born", "turn", "day", "week", "month"]


@dataclass(frozen=True, slots=True)
class LifeLine:
    """One line of it."""

    first: date
    text: str
    """Without its date."""
    where: str
    """Where it is from: a place in the transcript, or the number of the record."""
    kind: Kind
    """`born`, `turn` for a turning point, `day`, `week` or `month`."""
    last: date | None = None

    def __str__(self) -> str:
        """The line as it is read."""
        return f"{_span(self.first, self.last or self.first)}: {self.text} ({self.where})"


@dataclass(slots=True)
class _Lived:
    """What the record says of one day, or of several."""

    first: date
    last: date
    counts: Counter[str] = field(default_factory=Counter[str])
    where: str = ""
    said: DreamDay | None = None
    said_of: int = -1
    """How many messages the day of that sentence had."""

    def take(self, other: "_Lived") -> None:
        """Take in another one; of the sentences the one of the day with the most messages stays."""
        self.first, self.last = min(self.first, other.first), max(self.last, other.last)
        self.counts += other.counts
        self.where = self.where or other.where
        if other.said is not None and other.said_of > self.said_of:
            self.said, self.said_of = other.said, other.said_of

    def line(self, kind: Kind) -> LifeLine:
        """Its line: for one day the sentence alone, for more what hz counted and one sentence."""
        said = self.said.text if self.said is not None else ""
        where = self.said.places[0] if self.said is not None and self.said.places else self.where
        counted = _counted(self.counts)
        if self.first == self.last:
            return LifeLine(self.first, said or counted, where, kind)
        text = f"{counted} {_on(self.said.day)}: {said}" if self.said is not None else counted
        return LifeLine(self.first, text, where, kind, self.last)


def life_of(
    crud: "SessionCrud", session: str, events: Sequence[SessionEvent], days: Iterable[DreamDay], now: datetime
) -> list[LifeLine]:
    """All of it, the oldest first. `days`: the checked sentences of all nights, this one's too."""
    today = now.astimezone().date()
    periods = dict[tuple[Kind, date], _Lived]()
    for lived in _days(events, days, now):
        kind, begins = _period(lived.first, today)
        if (there := periods.get((kind, begins))) is None:
            periods[kind, begins] = lived
        else:
            there.take(lived)
    lines = [lived.line(kind) for (kind, _), lived in periods.items()]
    points = [*_points(crud, session, list(events)), *_extremes(events, now)]
    return _in_order([*points, *lines])


def _in_order(lines: Iterable[LifeLine]) -> list[LifeLine]:
    order = {"born": 0, "turn": 1}
    return sorted(lines, key=lambda line: (line.first, order.get(line.kind, 2)))


def life_between(  # noqa: PLR0913, PLR0917 - whose life, which part of it, and what is told of its days
    crud: "SessionCrud",
    session: str,
    events: Sequence[SessionEvent],
    first: date | None,
    last: date | None,
    now: datetime,
) -> tuple[Kind, list[LifeLine]]:
    """One part of it from nearer, from the record again: a long time in months, a month in weeks, a week in days.

    So nothing is lost when days become a month: whoever asks gets its weeks, then its days, then the messages.
    """
    lived = [
        each
        for each in _days(events, days_told(crud, session, events), now)
        if (first is None or each.first >= first) and (last is None or each.first <= last)
    ]
    kind: Kind = "day"
    if lived:
        long = (lived[-1].first - lived[0].first).days + 1
        kind = "month" if long > _IN_MONTHS else "week" if long > _IN_WEEKS else "day"
    periods = dict[date, _Lived]()
    for each in lived:
        begins = _begins(kind, each.first)
        if (there := periods.get(begins)) is None:
            periods[begins] = each
        else:
            there.take(each)
    points = [
        line
        for line in [*_points(crud, session, list(events)), *_extremes(events, now)]
        if (first is None or line.first >= first) and (last is None or line.first <= last)
    ]
    return kind, _in_order([*points, *(each.line(kind) for each in periods.values())])


def days_told(crud: "SessionCrud", session: str, events: Sequence[SessionEvent]) -> list[DreamDay]:
    """The checked sentences of all nights, the oldest first; a night that can't be read has none."""
    found = list[DreamDay]()
    for event in events:
        if event.kind == DREAMED:
            with contextlib.suppress(HeinzelError, OSError, ValueError, TypeError):
                body = cast("dict[str, Any]", crud.read_body(session, event))
                found += [DreamDay.model_validate(each) for each in cast("list[object]", body.get("days") or [])]
    return found


def for_a_turn(lines: Sequence[LifeLine]) -> list[str]:
    """The ten that matter most, the oldest first: its birth, what is newest, and its turning points."""
    newest = sorted(lines, key=lambda line: line.last or line.first, reverse=True)
    by = {kind: [line for line in newest if line.kind == kind] for kind in ("born", "turn", "day", "week", "month")}
    ranked = [*by["born"], *by["day"][:2], *by["week"][:1], *by["month"][:1], *by["turn"][:4]]
    ranked += [line for line in newest if line not in ranked]
    kept, room = list[LifeLine](), MOST_BYTES
    for line in ranked:
        room -= len(str(line).encode()) + 4
        if room >= 0 and len(kept) < MOST_LINES:
            kept.append(line)
    return [str(line) for line in lines if line in kept]


def for_the_page(lines: Sequence[LifeLine]) -> list[LifeLine]:
    """All of it, as long as a page has room; then the oldest months go first, turning points last, its birth never.

    What goes is only not shown any more: the record still has it.
    """
    keep = {"born": 3, "turn": 2, "day": 1, "week": 1, "month": 1}
    kept, room = list[LifeLine](), MOST_ON_PAGE
    for line in sorted(lines, key=lambda each: (keep[each.kind], each.first), reverse=True):
        room -= len(str(line)) + 3
        if room < 0:
            break
        kept.append(line)
    return [line for line in lines if line in kept]


def life_told(crud: "SessionCrud", session: str, events: Sequence[SessionEvent]) -> list[str]:
    """What a turn hears of it, as the last night left it; empty before the first night, or when it can't be read."""
    night = next((event for event in reversed(events) if event.kind == DREAMED and event.data.get("life")), None)
    if night is not None:
        with contextlib.suppress(HeinzelError, OSError, ValueError, TypeError):
            body = cast("dict[str, Any]", crud.read_body(session, night))
            return [str(line) for line in cast("list[object]", body.get("life") or [])][:MOST_LINES]
    return []


# Days, weeks and months ----------------------------------------------------------------------------------------------


def _days(events: Sequence[SessionEvent], days: Iterable[DreamDay], now: datetime) -> list[_Lived]:
    """Each day on which something happened, from the record."""
    found = dict[date, _Lived]()

    def on(at: datetime, where: str) -> _Lived:
        day = at.astimezone().date()
        return found.setdefault(day, _Lived(day, day, where=where))

    for event in events:
        if by_a_person(event):
            on(event.ts, f"p{event.seq}").counts["said"] += 1
    for each in happened_in(events, now):
        if each.kind in {"done", "partly", "failed", "taken"}:
            on(each.at, _near(events, each.at)).counts["done" if each.kind == "partly" else each.kind] += 1
    for said in days:
        if (lived := found.get(said.day)) is not None:  # a sentence for a day the record doesn't know is not told
            lived.said, lived.said_of = said, lived.counts["said"]
    return [found[day] for day in sorted(found) if found[day].counts]


def by_a_person(event: SessionEvent) -> bool:
    """Whether the person wrote this message themselves, and not an agent, or hz in their place."""
    return event.kind == "message.accepted" and bool(own_words(event, "yes"))


def _period(day: date, today: date) -> tuple[Kind, date]:
    back = (today - day).days
    kind: Kind = "day" if back < _DAYS else "week" if back < _WEEKS else "month"
    return kind, _begins(kind, day)


def _begins(kind: Kind, day: date) -> date:
    if kind == "week":
        return day - timedelta(days=day.weekday())
    return day.replace(day=1) if kind == "month" else day


def _counted(counts: Counter[str]) -> str:
    words = {
        "said": ("You wrote once", "You wrote {} times"),
        "done": ("one run of a job done", "{} runs of jobs done"),
        "failed": ("one failed", "{} failed"),
        "taken": ("one suggestion taken", "{} suggestions taken"),
    }
    parts = [many.format(n) if n > 1 else one for key, (one, many) in words.items() if (n := counts[key])]
    text = ", ".join(parts)
    return f"{text[:1].upper()}{text[1:]}."


# Turning points ------------------------------------------------------------------------------------------------------


def _points(crud: "SessionCrud", session: str, events: list[SessionEvent]) -> list[LifeLine]:
    """Born, renamed, dressed anew, the first job, another Heinzel made, retired and back."""
    hidden = withheld(crud, session, events)
    found = _dressed(crud, session, events, named=("", "name") not in hidden)
    first = next((event for event in events if event.kind == SAVED), None)
    if first is not None:
        with contextlib.suppress(HeinzelError, OSError, ValueError, TypeError):
            job = cast("dict[str, Any]", crud.read_body(session, first))
            title = "" if (str(first.data.get("job_id")), "title") in hidden else f": “{job['title']}”"
            found.append(_point(events, first, f"Got my first job{title}."))
    for event in events:
        if isinstance(other := _made(event), str):
            name = _name_of(crud, other)
            found.append(_point(events, event, f"Made another Heinzel{f', {name}' if name else ''}."))
        elif event.kind in {RETIRED, RESTORED}:
            found.append(_point(events, event, "Was retired." if event.kind == RETIRED else "Came back."))
    return found


def made_by(crud: "SessionCrud", session: str) -> tuple[str, str] | None:
    """The Heinzel in whose chat this one was made, and its name; None when its person made it without one.

    Only the journal of the other one says so. It is asked for by a night and by a page, never by an answer.
    """
    for head in crud.repository.heads():
        with contextlib.suppress(HeinzelError, OSError, ValidationError):
            events = crud.repository.control_read(head.session).events
            if any(_made(event) == session for event in events):
                return head.session, _name_of(crud, head.session)
    return None


def _made(event: SessionEvent) -> object:
    if event.kind == CREW:
        return event.data.get("other") if event.data.get("did") == "made" else None
    return event.data.get("made") if event.kind == ANSWERED else None


def _dressed(crud: "SessionCrud", session: str, events: list[SessionEvent], *, named: bool) -> list[LifeLine]:
    """Its birth, and each day that ended with another name or look than it began: what was only tried on is nothing."""
    saved = [event for event in events if event.kind == _PROFILE]
    if not saved:
        return []
    last_of_day = {event.ts.astimezone().date(): event for event in saved}
    found, before = list[LifeLine](), None
    for event in last_of_day.values():
        with contextlib.suppress(HeinzelError, OSError, ValidationError):
            now = profile_of(crud, session, [each for each in events if each.seq <= event.seq])
            if before is None:
                first = profile_of(crud, session, saved[:1])
                maker = made_by(crud, session)
                whose = f" in the chat of {maker[1] or 'another Heinzel'}" if maker is not None else ""
                found.append(
                    _point(events, saved[0], f"Born{f' as {first.name}' if named else ''}{whose}.", kind="born")
                )
                before = first
            if named and now.name != before.name:
                found.append(_point(events, event, f"New name: {now.name}, before that {before.name}."))
            if look := look_words(now.appearance, before.appearance, dress=last_dress()):
                found.append(_point(events, event, f"New look: {look}."))
            before = now
    return found


def _extremes(events: Sequence[SessionEvent], now: datetime) -> list[LifeLine]:
    """Its best and its worst day, by what happened, once there is one that stands out."""
    days = dict[date, Counter[str]]()
    for each in happened_in(events, now):
        if each.kind in _WORTH:
            days.setdefault(each.at.astimezone().date(), Counter[str]())[each.kind] += 1
    worth = {day: sum(_WORTH[kind] * n for kind, n in counts.items()) for day, counts in days.items()}
    if not worth:
        return []
    best, worst = max(worth, key=worth.__getitem__), min(worth, key=worth.__getitem__)
    where = {day: _near(events, datetime.combine(day, datetime.max.time()).astimezone()) for day in (best, worst)}
    found = list[LifeLine]()
    if worth[best] >= _BEST:
        found.append(LifeLine(best, f"My best day so far. {_told(days[best])}", where[best], "turn"))
    if worth[worst] <= _WORST:
        found.append(LifeLine(worst, f"My worst day so far. {_told(days[worst])}", where[worst], "turn"))
    return found


def _told(counts: Counter[str]) -> str:
    return _counted(Counter({key: counts[key] for key in ("done", "failed", "taken")})) if counts else ""


def _point(events: Sequence[SessionEvent], event: SessionEvent, text: str, kind: Kind = "turn") -> LifeLine:
    return LifeLine(event.ts.astimezone().date(), text, _near(events, event.ts, event.seq), kind)


def _near(events: Sequence[SessionEvent], at: datetime, seq: int = 0) -> str:
    """Where to look it up: the last message of that day before it, else the number of its record in the journal."""
    said = [
        event.seq
        for event in events
        if event.kind in {"message.accepted", "message.replied"}
        and event.ts <= at
        and event.ts.astimezone().date() == at.astimezone().date()
    ]
    if said:
        return f"p{said[-1]}"
    last = seq or max((event.seq for event in events if event.ts <= at), default=0)
    return f"hz's record {last}"


def _name_of(crud: "SessionCrud", other: str) -> str:
    with contextlib.suppress(HeinzelError, OSError, ValidationError):
        if ("", "name") not in withheld(crud, other):
            return profile_of(crud, other).name
    return ""


# Dates ---------------------------------------------------------------------------------------------------------------


def _on(day: date) -> str:
    return f"On {day.day} {day:%B}"


def _span(first: date, last: date) -> str:
    end = f"{last.day} {last:%B %Y}"
    if first == last:
        return end
    if (first.year, first.month) == (last.year, last.month):
        return f"{first.day} to {end}"
    return f"{first.day} {first:%B}{f' {first.year}' if first.year != last.year else ''} to {end}"


__all__ = [
    "MOST_BYTES",
    "MOST_LINES",
    "LifeLine",
    "by_a_person",
    "days_told",
    "for_a_turn",
    "for_the_page",
    "life_between",
    "life_of",
    "life_told",
    "made_by",
]

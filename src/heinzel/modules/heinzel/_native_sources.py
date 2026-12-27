"""The values a card on a device can show, by name, and whether they are the person's own data (ADR 0249).

What hz reads itself, notes, dates, reports and files, is private, and so is whatever hz can't tell. hz reads here for
the person's own device; the Heinzel hears nothing of it.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._artifact_journal",
    "heinzel.modules.heinzel._artifact_memory",
    "heinzel.modules.heinzel._artifact_sources",
    "heinzel.modules.heinzel._native_waiting",
    "heinzel.modules.heinzel._session_crud",
]

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any, Final, cast

import heinzel
from heinzel import ChartWidget, HeinzelError, ListWidget, MetricWidget, OperationLet, Widget
from heinzel.modules.heinzel._artifact_journal import ARTIFACT_VALUE, Kept
from heinzel.modules.heinzel._artifact_memory import recall
from heinzel.modules.heinzel._artifact_models import (
    Dates,
    File,
    GivenLine,
    GivenList,
    GivenValue,
    Notes,
    Page,
    PageValue,
    Report,
    Row,
    Shows,
    Waiting,
)
from heinzel.modules.heinzel._artifact_sources import held_of, value_of
from heinzel.modules.heinzel._native_fill import Source, day_label, number_of
from heinzel.modules.heinzel._native_waiting import what_waits
from heinzel.modules.heinzel._session_crud import SessionCrud

if TYPE_CHECKING:
    from heinzel.kernel import Kernel

NAMES: Final = {
    "value": "value",
    "list": "lines",
    "line": "points",
    "notes": "notes",
    "dates": "dates",
    "report": "report",
    "file": "file",
    "waiting": "waiting",
}
"""What a design calls the one value of a widget that is no page."""
_AHEAD: Final = 14
_LINES: Final = 40
_MOST_WAITING: Final = 9999
_OWN_READ: Final = timedelta(hours=2)
_FULL_DAY: Final = {False: "all day", True: "ganztägig"}


@dataclass(slots=True)
class Values:
    """Everything one card can show, as it is at one moment."""

    sources: dict[str, Source] = field(default_factory=dict[str, Source])
    unit: str = ""
    as_of: datetime | None = None
    """From when the oldest of them is."""
    fresh_until: datetime | None = None
    """Until when they count as new; None: until somebody says them anew."""
    again: datetime | None = None
    """When hz itself reads them again."""
    foreign: bool = False
    """Whether somebody else's words may stand in them."""
    ends: list[datetime] = field(default_factory=list[datetime])
    """The moments at which hz knows already that the card changes."""
    many: dict[str, int] = field(default_factory=dict[str, int])
    """How many of the dates of a value are shown at once; the others are for later."""
    problem: str = ""
    """Why there is nothing to show; empty when all is well."""

    @property
    def private(self) -> bool:
        """Whether something of the person's own data is among them."""
        return any(each.private for each in self.sources.values())


def _earliest(*moments: datetime | None) -> datetime | None:
    return min((each for each in moments if each is not None), default=None)


def values_of(kernel: "Kernel", crud: SessionCrud, session: str, kept: Kept, *, german: bool) -> Values:
    """The values of one card now. What can't be read is an empty value with a reason, never a made-up one."""
    shows, now = kept.artifact.shows, datetime.now(UTC)
    if isinstance(shows, Page):
        return _of_a_page(kernel, crud, session, kept, shows, german=german)
    name = NAMES.get(shows.kind)
    if name is None:  # a countdown and a random number have none
        return Values(as_of=kept.event.ts)
    if isinstance(shows, GivenValue | GivenList | GivenLine):
        return Values({name: Source(given_rows(shows), private=hides(kept))}, getattr(shows, "unit", ""), kept.event.ts)
    try:
        rows, ends = _read(kernel, crud, session, kept, german=german)
    except (HeinzelError, OSError) as exc:
        return Values({name: Source([], private=True)}, as_of=now, fresh_until=now + _OWN_READ, problem=str(exc)[:200])
    counts = isinstance(shows, Waiting)
    source = Source(rows, private=not counts, hidden=frozenset({"first"}) if counts else frozenset())
    many = {name: shows.many} if isinstance(shows, Dates) else {}
    return Values({name: source}, as_of=now, fresh_until=now + _OWN_READ, ends=ends, many=many)


def hides(kept: Kept) -> bool:
    """Whether the words on this card may repeat the person's own data: then all of it is private.

    They may when something was heard before they were written, unless hz noted that nothing of it was private. What a
    run said since then has no such note.
    """
    if not kept.repeats:
        return False
    native = kept.artifact.native
    return native is None or native.clean is not True or kept.event.kind == ARTIFACT_VALUE


def given_rows(shows: GivenValue | GivenList | GivenLine) -> list[Row]:
    if isinstance(shows, GivenValue):
        number = number_of(shows.value)
        return [{"value": shows.value if number is None else number}]
    if isinstance(shows, GivenList):
        return [{"text": each} for each in shows.lines]
    return [{"at": each.at, "value": each.value} for each in shows.points]


def _of_a_page(  # noqa: PLR0913 - which page, and in which language hz says a day
    kernel: "Kernel", crud: SessionCrud, session: str, kept: Kept, page: Page, *, german: bool
) -> Values:
    found = Values()
    known = recall(kernel.settings.state_dir, kept.artifact.artifact_id).values
    for each in page.data:
        if each.own is not None:
            it = replace(kept, artifact=kept.artifact.model_copy(update={"shows": each.own}))
            own = values_of(kernel, crud, session, it, german=german)
            found.sources[each.name] = next(iter(own.sources.values()))
            found.as_of, found.fresh_until = (
                _earliest(found.as_of, own.as_of),
                _earliest(found.fresh_until, own.fresh_until),
            )
            found.ends += own.ends
            if own.many:
                found.many[each.name] = next(iter(own.many.values()))
            found.problem = found.problem or own.problem
            continue
        held = held_of(kernel, crud, session, kept, each)
        found.sources[each.name] = Source(held.rows, private=_is_private(each, known, repeats=hides(kept)))
        found.foreign = found.foreign or (each.name in known and known[each.name].foreign)
        found.as_of = _earliest(found.as_of, held.as_of)
        if held.state == "failed":
            found.problem = found.problem or held.failed_why
        if each.read is not None and each.read.every is not None and not each.read.asks and held.as_of is not None:
            every = timedelta(seconds=each.read.every)
            found.fresh_until = _earliest(found.fresh_until, held.as_of + 2 * every)
            found.again = _earliest(found.again, held.as_of + every)
    found.as_of = found.as_of or kept.event.ts
    return found


def _is_private(value: PageValue, known: Mapping[str, Any], *, repeats: bool) -> bool:
    """By where it is from; what hz doesn't know is private."""
    if value.rows is not None:
        return repeats
    if value.read is None or value.name not in known:
        return True
    return bool(known[value.name].private)


def _read(
    kernel: "Kernel", crud: SessionCrud, session: str, kept: Kept, *, german: bool
) -> tuple[list[Row], list[datetime]]:
    """What hz reads itself, and when it knows that it will be another.

    Raises:
        HeinzelError: If it can't be read.
    """
    shows = kept.artifact.shows
    if isinstance(shows, Dates):
        return _dates(kernel, shows.many, german=german)
    if isinstance(shows, Waiting):
        return _waiting(kernel, crud), []
    got = value_of(kernel, crud, session, kept)
    if got.problem:
        raise HeinzelError(got.problem)
    return _rows_of(got.widget, shows), []


def _rows_of(widget: Widget | None, shows: Shows) -> list[Row]:
    """The same as rows for a card."""
    match widget:
        case MetricWidget(value=value):
            return [{"value": number if (number := number_of(value)) is not None else value}]
        case ListWidget(items=items) if isinstance(shows, Notes):
            return [Row(text=each.text, detail=each.detail or "") for each in items]
        case ChartWidget(series=series):
            return [{"at": each.at, "value": each.value} for each in series]
        case heinzel.TextWidget(text=text) if isinstance(shows, Report | File):
            lines = [each.strip().lstrip("#").strip() for each in text.splitlines()]
            return [Row(text=each[:200]) for each in lines if each][:_LINES]
        case _:
            return []


def _waiting(kernel: "Kernel", crud: SessionCrud) -> list[Row]:
    """How many cards and questions wait, and whose the first is: the number alone may stand on a Lock Screen."""
    waits = what_waits(kernel, crud)
    return [{"count": min(waits.count, _MOST_WAITING), "first": waits.name[:128]}]


def _dates(kernel: "Kernel", many: int, *, german: bool) -> tuple[list[Row], list[datetime]]:
    """The next dates, with those after them for the time when the first ones are over.

    Raises:
        HeinzelError: If the calendar can't be read.
    """
    coming = next(
        (each for record, each in kernel.lets(OperationLet) if (record.qualname, each.name) == ("org", "coming")), None
    )
    if coming is None:
        msg = "No calendar can be read here"
        raise HeinzelError(msg)
    read = cast("Any", kernel.invoke(coming, days=_AHEAD))
    if read.problem:
        raise HeinzelError(read.problem)
    ahead: Sequence[Any] = [each for each in read.entries if each.state != "over"][: many + 24]
    rows: list[Row] = [
        {
            "text": each.title,
            "when": _when(each, german=german),
            "day": str(each.start.day),
            "start": each.start.isoformat(timespec="seconds"),
            "end": each.end.isoformat(timespec="seconds"),
        }
        for each in ahead
    ]
    return rows, [each.end for each in ahead[:24]]


def _when(entry: Any, *, german: bool) -> str:  # noqa: ANN401 - an entry of another module
    day = day_label(entry.start.date().isoformat(), german=german)
    return f"{day}, {_FULL_DAY[german]}" if entry.all_day else f"{day}, {entry.start:%H:%M}"


def at_that_time(values: Values, moment: datetime) -> dict[str, Source]:
    """The values as they will be: of dates only those that are not over then."""
    found = dict(values.sources)
    for name, many in values.many.items():
        left = [row for row in found[name].rows if datetime.fromisoformat(str(row["end"])) > moment][:many]
        found[name] = Source(left, found[name].private)
    return found


__all__ = ["NAMES", "Values", "at_that_time", "given_rows", "hides", "values_of"]

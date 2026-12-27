"""Reads the value of a widget that a Heinzel made, for its person alone, and gives it a shape the app draws (ADR 0238).

hz reads here, not the Heinzel: what a card shows goes to the person's screen and never into the Heinzel's chat. So a
widget of the next dates needs no yes to read the calendar, and gives the Heinzel nothing of it.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._artifact_journal",
    "heinzel.modules.heinzel._artifact_memory",
    "heinzel.modules.heinzel._artifact_reading",
    "heinzel.modules.heinzel._job_journal",
    "heinzel.modules.heinzel._native_waiting",
    "heinzel.modules.heinzel._note_book",
    "heinzel.modules.heinzel._note_shown",
    "heinzel.modules.heinzel._session_crud",
    "heinzel.modules.heinzel._shared_space",
    "heinzel.modules.heinzel._thing_folder",
    "heinzel.modules.heinzel._thing_text",
]

from collections import Counter
from collections.abc import Sequence
from datetime import UTC, date, datetime, timedelta
from typing import TYPE_CHECKING, Any, Final, Protocol, cast

import heinzel
from heinzel import (
    ChartPoint,
    ChartWidget,
    HeinzelError,
    ListEntry,
    ListWidget,
    LiveTime,
    MetricWidget,
    OperationLet,
    Widget,
    clean_text,
)
from heinzel.modules.heinzel._artifact_journal import Kept
from heinzel.modules.heinzel._artifact_memory import recall
from heinzel.modules.heinzel._artifact_models import (
    Artifact,
    ArtifactValue,
    Dates,
    File,
    GivenLine,
    GivenList,
    GivenValue,
    Held,
    Notes,
    Page,
    PageValue,
    Report,
    Row,
    Waiting,
)
from heinzel.modules.heinzel._artifact_reading import digest
from heinzel.modules.heinzel._job_journal import JobJournal
from heinzel.modules.heinzel._native_waiting import what_waits
from heinzel.modules.heinzel._note_book import NoteBook
from heinzel.modules.heinzel._note_shown import listed
from heinzel.modules.heinzel._session_crud import SessionCrud
from heinzel.modules.heinzel._shared_space import FILES, shared_folder
from heinzel.modules.heinzel._thing_folder import GivenFolder
from heinzel.modules.heinzel._thing_text import as_text

if TYPE_CHECKING:
    from heinzel.kernel import Kernel
    from heinzel.spec._contributions import Size

_LINE: Final = 80
_VALUE: Final = 16
_TEXT: Final = 4000
_AHEAD: Final = 14
"""So many days of the calendar are read for the next dates; `org coming` reads no more."""


class _Coming(Protocol):
    problem: str | None
    warnings: list[str]
    entries: Sequence[Any]


def value_of(kernel: "Kernel", crud: SessionCrud, session: str, kept: Kept) -> ArtifactValue:
    """What the card shows now; what can't be read is one plain line on the card, never an error of the page."""
    now, artifact = datetime.now(UTC), kept.artifact
    if isinstance(page := artifact.shows, Page):
        values = {each.name: held_of(kernel, crud, session, kept, each) for each in page.data}
        return ArtifactValue(read_at=now, html=page.drawn, script=page.script, data=values)
    try:
        widget = _Reader(kernel, crud, session, artifact).widget()
    except (HeinzelError, OSError) as exc:
        return ArtifactValue(read_at=now, problem=_line(str(exc)) or "This can't be read now")
    return ArtifactValue(read_at=now, widget=widget)


def held_of(kernel: "Kernel", crud: SessionCrud, session: str, kept: Kept, value: PageValue) -> Held:
    """One value of a page: as hz read it last from its tool, or as hz knows it now."""
    now = datetime.now(UTC)
    if value.rows is not None:
        return Held(rows=value.rows, as_of=kept.event.ts)
    if (read := value.read) is not None:
        known = recall(kernel.settings.state_dir, kept.artifact.artifact_id).values.get(value.name)
        if known is None or known.digest != digest(read):
            return Held(state="failed", failed_why="Not read yet")
        return Held(rows=known.rows, as_of=known.as_of, state=known.state, failed_why=known.failed_why)
    try:
        widget = _Reader(kernel, crud, session, kept.artifact.model_copy(update={"shows": value.own})).widget()
    except (HeinzelError, OSError) as exc:
        return Held(state="failed", failed_why=_line(str(exc)) or "This can't be read now")
    return Held(rows=_rows_of(widget), as_of=now)


def _rows_of(widget: Widget | None) -> list[Row]:
    """What hz draws by itself elsewhere, as rows for a page."""
    match widget:
        case MetricWidget(value=value):
            number = value.replace(".", "", 1).lstrip("-").isdigit()
            return [{"value": float(value) if number else value}]
        case ListWidget(items=items):
            return [{"text": each.text, "detail": each.detail or ""} for each in items]
        case ChartWidget(series=series):
            return [{"at": each.at, "value": each.value} for each in series]
        case heinzel.TextWidget(text=text):
            return [{"text": text}]
        case _:
            return []


def words_of_widget(widget: Widget) -> str:
    """A widget in plain words, for a terminal."""
    match widget:
        case MetricWidget():
            return f"{widget.label}: {widget.value}"
        case ListWidget():
            return "\n".join([widget.title, *(f"  {each.text}  {each.detail or ''}".rstrip() for each in widget.items)])
        case ChartWidget():
            return f"{widget.title}: {widget.summary}"
        case heinzel.TextWidget():
            return f"{widget.title}\n{widget.text}"
        case _:
            return ""


def _line(text: str, room: int = _LINE) -> str:
    text = " ".join(clean_text(text).split())
    return text if len(text) <= room else f"{text[: room - 1].rstrip()}…"


def _number(value: float) -> str:
    return f"{value:g}" if abs(value) < 1e6 else f"{value:.0f}"  # noqa: PLR2004 - from there on `g` writes an exponent


class _Reader:
    def __init__(self, kernel: "Kernel", crud: SessionCrud, session: str, artifact: Artifact) -> None:
        self._kernel, self._crud, self._session = kernel, crud, session
        self._title, self._shows = artifact.title, artifact.shows
        self._size: Size = artifact.size

    def widget(self) -> Widget | None:  # noqa: PLR0911 - one for each kind
        """The shape, or None when the app makes the value itself."""
        match self._shows:
            case GivenValue() as given:
                return self._figure(f"{given.value} {given.unit}".strip())
            case GivenList(lines=lines):
                return self._list([ListEntry(text=_line(each)) for each in lines])
            case GivenLine(points=points, unit=unit):
                return self._chart([(each.at, each.value) for each in points], unit)
            case Notes():
                return self._notes(self._shows)
            case Dates(many=many):
                return self._dates(many)
            case Report(job_id=job):
                return self._report(job)
            case File(path=path):
                return self._file(path)
            case Waiting():
                return self._figure(str(what_waits(self._kernel, self._crud).count))
            case _:
                return None

    def _figure(self, value: str) -> Widget:
        if len(value) > _VALUE:
            return heinzel.TextWidget(title=self._title, text=clean_text(value), size=self._size)
        return MetricWidget(label=self._title, value=value, size=self._size)

    def _list(self, items: list[ListEntry], empty: str = "Nothing now") -> Widget:
        return ListWidget(title=self._title, items=items or [ListEntry(text=empty)], size=self._size)

    def _chart(self, points: list[tuple[str, float]], unit: str = "") -> Widget:
        if len(points) < 2:  # noqa: PLR2004 - a line has two ends
            return self._figure(f"{_number(points[-1][1])} {unit}".strip() if points else "-")
        values = [value for _, value in points]
        said = f"{_number(min(values))} to {_number(max(values))}, last {_number(values[-1])} {unit}".strip()
        return ChartWidget(
            title=self._title,
            summary=said,
            unit=unit or None,
            series=[ChartPoint(at=_line(at), value=value) for at, value in points],
            now=_line(points[-1][0]),
            size=self._size,
        )

    def _notes(self, shows: Notes) -> Widget:
        book, tag = NoteBook(self._kernel), shows.tag.casefold().lstrip("#")
        if shows.view == "count":
            return self._figure(str(listed(book, tag=tag, limit=1).found))
        if shows.view == "latest":
            latest = listed(book, tag=tag, limit=shows.many).notes
            return self._list([ListEntry(text=_line(each.title), detail=_day(each.at)) for each in latest])
        with book.looking() as look:
            made = Counter(each.at.astimezone().date() for each in look.all() if not tag or tag in each.tags)
        return self._chart([(f"{day:%a} {day.day}", made[day]) for day in _days(shows.many)])

    def _dates(self, many: int) -> Widget:
        coming = next(
            (each for record, each in self._kernel.lets(OperationLet) if (record.qualname, each.name) == _COMING), None
        )
        if coming is None:
            msg = "No calendar can be read here"
            raise HeinzelError(msg)
        read = cast("_Coming", self._kernel.invoke(coming, days=_AHEAD))
        if read.problem:
            raise HeinzelError(read.problem)
        ahead = [each for each in read.entries if each.state != "over"][:many]
        return self._list(
            [ListEntry(text=_line(each.title), detail=_when(each.start, all_day=each.all_day)) for each in ahead],
            f"Nothing in the next {_AHEAD} days",
        )

    def _report(self, job: str) -> Widget:
        done, _ = JobJournal(self._crud).latest(self._session, job)
        if done is None:
            return heinzel.TextWidget(title=self._title, text="No report yet.", size=self._size)
        text = clean_text(done.report).strip()
        return heinzel.TextWidget(
            title=self._title,
            notes=[_line(each) for each in done.unread[:3]],
            text=text if len(text) <= _TEXT else f"{text[: _TEXT - 1]}…",
            made_at=LiveTime(at=done.started_at + timedelta(seconds=done.seconds or 0)),
            size=self._size,
        )

    def _file(self, path: str) -> Widget:
        text = as_text(GivenFolder(str(shared_folder(self._kernel.settings) / FILES)).read(path)).strip()
        text = text if len(text) <= _TEXT else f"{text[: _TEXT - 1]}…"
        return heinzel.TextWidget(title=self._title, text=text or "This file is empty.", size=self._size)


_COMING: Final = ("org", "coming")


def _days(many: int) -> list[date]:
    today = datetime.now().astimezone().date()
    return [today - timedelta(days=back) for back in reversed(range(many))]


def _day(moment: datetime) -> str:
    at = moment.astimezone()
    return f"{at:%a}, {at.day} {at:%b}"


def _when(start: datetime, *, all_day: bool) -> str:
    day = f"{start:%a}, {start.day} {start:%b}"
    return f"{day}, all day" if all_day else f"{day}, {start:%H:%M}"

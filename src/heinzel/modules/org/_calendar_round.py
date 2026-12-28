"""One round of calendar reads that asks the connector once: for the list of calendars, and for each calendar's events.

The meetings answer needs the agenda, the week and the countdown's events at the same time. Each came with its own list
and its own read of every calendar, and a connector may start a program for each. A `CalendarRound` stands in for the
connector during that one answer: it reads the smallest window that covers what is needed, and gives each its own part.

It keeps nothing: the next round has a new one. A file of its own, which no published hz has loaded (ADR 0180).
"""

import threading
from collections.abc import Callable, Hashable, Iterable, Iterator, Sequence
from concurrent.futures import Future
from contextlib import AbstractContextManager
from datetime import UTC, datetime
from typing import Any

from heinzel import Calendar, CalendarSource, Event, NotSupportedError, Window


def _span(window: Window) -> tuple[datetime, datetime]:
    """Its two ends in UTC: two times of one zone would be compared by the clock on the wall."""
    return window.since.astimezone(UTC), window.until.astimezone(UTC)


def joined(windows: Sequence[Window]) -> list[Window]:
    """The fewest windows that cover `windows` and nothing between them, in the zone of the first."""
    spans: list[tuple[datetime, datetime]] = []
    for since, until in sorted(map(_span, windows)):
        if spans and since <= spans[-1][1]:
            spans[-1] = spans[-1][0], max(until, spans[-1][1])
        else:
            spans.append((since, until))
    zone = windows[0].since.tzinfo if windows else None
    return [Window(since=since.astimezone(zone), until=until.astimezone(zone)) for since, until in spans]


def _overlaps(event: Event, window: Window) -> bool:
    """Whether a read of `window` alone has it, by the contract of `Calendar.events`."""
    since, until = _span(window)
    start = event.start.astimezone(UTC)
    return start < until and (event.end.astimezone(UTC) > since or start >= since)


class CalendarRound:
    """The connector for one round: whoever asks the same again gets the same answer, or the same failure."""

    def __init__(
        self, calendar: Calendar, windows: Sequence[Window], turn: Callable[[], AbstractContextManager[None]]
    ) -> None:
        """Read `calendar` for a round that needs `windows`; `turn` is held while one of several calendars is read."""
        self._calendar = calendar
        self._windows = joined(windows)
        self._turn = turn
        self._lock = threading.Lock()
        self._asked: dict[Hashable, Future[Any]] = {}

    def __getattr__(self, name: str) -> Any:  # noqa: ANN401 - whatever else the connector has
        """Everything but the reads below is the connector's own."""
        return getattr(self._calendar, name)

    def calendars(self) -> list[CalendarSource]:
        """The calendars of the connector.

        Raises:
            NotSupportedError: If it can't list them.
        """

        def listed() -> list[CalendarSource]:
            ask: Callable[[], list[CalendarSource]] | None = getattr(self._calendar, "calendars", None)
            if not callable(ask):
                raise NotSupportedError("calendar", "calendars")  # noqa: EM101 - its two arguments are names
            return ask()

        return self._once("calendars", listed)

    def events(self, window: Window) -> Iterator[Event]:
        """The events of a connector with a single calendar."""
        return self._part(None, window, self._calendar.events)

    def events_for(self, calendar: str, window: Window) -> Iterator[Event]:
        """The events of one calendar; those read before it failed come first, then its failure."""

        def read(whole: Window) -> Iterator[Event]:
            with self._turn():
                yield from self._calendar.events_for(calendar, whole)  # type: ignore[attr-defined]  # CalendarSources

        return self._part(calendar, window, read)

    def _part(self, calendar: str | None, window: Window, read: Callable[[Window], Iterable[Event]]) -> Iterator[Event]:
        since, until = _span(window)
        # A window nobody planned, as when midnight passed since: read on its own, never a part that is too short.
        covering = (whole for whole in self._windows if _span(whole)[0] <= since and until <= _span(whole)[1])
        whole = next(covering, window)

        def all_of_it() -> tuple[list[Event], Exception | None]:
            held: list[Event] = []
            try:
                held.extend(read(whole))
            except Exception as error:  # noqa: BLE001 - raised below, for each who asks
                return held, error
            return held, None

        held, error = self._once((calendar, *_span(whole)), all_of_it)
        yield from (event for event in held if _overlaps(event, window))
        if error is not None:
            raise error

    def _once[T](self, key: Hashable, read: Callable[[], T]) -> T:
        """What `read` gives the first who asks; the others wait for it, and get its failure too."""
        with self._lock:
            begun = self._asked.get(key)
            mine: Future[T] = self._asked.setdefault(key, Future())
        if begun is not None:
            return mine.result()
        try:
            mine.set_result(read())
        except Exception as error:  # noqa: BLE001 - raised below, and for everybody who waits
            mine.set_exception(error)
        finally:
            mine.cancel()  # does nothing to a read that ended; a thread that is stopped lets the others go
        return mine.result()


__all__ = ["CalendarRound", "joined"]

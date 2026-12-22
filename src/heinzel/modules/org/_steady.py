"""Calendar reads for the meeting countdown that survive a glitch: a calendar that fails keeps its last events."""

import threading
from datetime import datetime, timedelta

from heinzel import Calendar, CalendarSource, Event, HeinzelError, Window
from heinzel.modules.org._agenda import CalendarSelection, week_sources
from heinzel.modules.org._calendar_merge import Copy, merge_copies


class LastGood:
    """Each calendar's last good read around now, for a read that fails: a meeting never vanishes by a glitch.

    In memory only: titles are not written to disk for it. A calendar that keeps failing is let go after `GOOD_FOR`.
    """

    GOOD_FOR = timedelta(minutes=15)

    def __init__(self) -> None:
        """Start empty."""
        self._held: dict[tuple[str, str], tuple[datetime, list[Copy]]] = {}
        self._lock = threading.Lock()

    def keep(self, adapter: str, calendar: str, copies: list[Copy], at: datetime) -> None:
        """Remember what one calendar held at `at`."""
        with self._lock:
            self._held[adapter, calendar] = (at, copies)

    def of(self, adapter: str, calendar: str, at: datetime) -> list[Copy] | None:
        """What it held in its last good read, if that is recent enough."""
        with self._lock:
            held = self._held.get((adapter, calendar))
        return held[1] if held is not None and at - held[0] <= self.GOOD_FOR else None


def read_steady(
    calendar: Calendar, window: Window, adapter: str, selection: CalendarSelection, last: LastGood | None
) -> tuple[list[Event], list[str], bool, bool]:
    """`read_selected` with the last good events of a calendar that fails now, and whether nothing is missing.

    Raises:
        HeinzelError: If the calendar can't be read and no good read is recent enough.
    """
    holder = last or LastGood()
    now = window.since
    try:
        events, sources, warnings, complete = _steady_sources(calendar, window, adapter, selection, holder)
    except HeinzelError:
        whole = holder.of(adapter, "", now)
        if whole is None:
            raise
        return [event for _, event in merge_copies(whole)], [], True, True
    ignored: set[str] = set(selection.excluded) if adapter == selection.adapter else set()
    chosen = sources is None or any(source.id not in ignored for source in sources)
    if sources is None and not warnings:
        holder.keep(adapter, "", [(None, True, event) for event in events], now)
    return events, warnings, chosen, complete


def _steady_sources(
    calendar: Calendar, window: Window, adapter: str, selection: CalendarSelection, last: LastGood
) -> tuple[list[Event], list[CalendarSource] | None, list[str], bool]:
    failed: list[bool] = []

    def steady(source: CalendarSource, held: list[Copy], warning: str | None) -> list[Copy]:
        if warning is None:
            last.keep(adapter, source.id, held, window.since)
            return held
        before = last.of(adapter, source.id, window.since)
        failed.append(before is None)
        return held if before is None else before

    events, sources, warnings = week_sources(calendar, window, adapter, selection, steady)
    plain = [Event.model_validate(event.model_dump(exclude={"calendar_id", "where"})) for event in events]
    return plain, sources, warnings, not any(failed)

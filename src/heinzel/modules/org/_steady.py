"""Calendar reads for the meeting countdown that survive a glitch: a calendar that fails keeps its last events."""

import threading
from datetime import datetime, timedelta

from heinzel import Calendar, CalendarSource, Event, Window
from heinzel.modules.org._agenda import CalendarSelection, week_sources
from heinzel.modules.org._calendar_merge import Copy, merge_copies


class LastGood:
    """Each calendar's last good read around now, for a read that fails: a meeting never vanishes by a glitch.

    In memory only: titles are not written to disk for it. While a calendar keeps failing, each of its meetings stays
    until `AFTER` its own end, so its end and the next start are still said.
    """

    AFTER = timedelta(minutes=15)

    def __init__(self) -> None:
        """Start empty."""
        self._held: dict[tuple[str, str], list[Copy]] = {}
        self._lock = threading.Lock()

    def keep(self, adapter: str, calendar: str, copies: list[Copy]) -> None:
        """Remember what one calendar holds."""
        with self._lock:
            self._held[adapter, calendar] = copies

    def of(self, adapter: str, calendar: str, now: datetime) -> list[Copy] | None:
        """What it held in its last good read and is not long over; None when it was never read."""
        with self._lock:
            held = self._held.get((adapter, calendar))
        return None if held is None else [copy for copy in held if copy[2].end + self.AFTER > now]

    def whole(self, adapter: str, now: datetime, ignored: set[str]) -> list[Copy] | None:
        """What all its calendars but the `ignored` ones held, when not even their list can be read."""
        with self._lock:
            names = [calendar for owner, calendar in self._held if owner == adapter and calendar not in ignored]
        return [copy for name in names for copy in self.of(adapter, name, now) or []] if names else None


type Steady = tuple[list[Event], list[str], bool, bool, frozenset[str]]
"""The events, the warnings, whether any calendar is selected, whether none is missing, and the ids of kept events."""


def read_steady(  # noqa: PLR0913, PLR0917 - what is read, from where, and what is known
    calendar: Calendar,
    window: Window,
    adapter: str,
    selection: CalendarSelection,
    last: LastGood | None,
    now: datetime | None = None,
) -> Steady:
    """`read_selected` with the last good events of a calendar that fails now, marked as kept.

    Raises:
        HeinzelError: If the calendar can't be read and nothing it held is left; any other error of a broken adapter
            too.
    """
    holder, now = last or LastGood(), now or window.since
    ignored: set[str] = set(selection.excluded) if adapter == selection.adapter else set()
    kept: set[str] = set()
    missing: list[str] = []

    def steady(source: CalendarSource, held: list[Copy], warning: str | None) -> list[Copy]:
        if warning is None:
            holder.keep(adapter, source.id, held)
            return held
        before = holder.of(adapter, source.id, now)
        if before is None:
            missing.append(source.id)
        found = held if before is None else before
        kept.update(event.id for _, _, event in found)
        return found

    try:
        events, sources, warnings = week_sources(calendar, window, adapter, selection, steady)
    except Exception:
        whole = holder.whole(adapter, now, ignored)
        if not whole:
            raise
        merged = [event for _, event in merge_copies(whole)]
        return merged, [], True, True, frozenset(event.id for event in merged)
    plain = [Event.model_validate(event.model_dump(exclude={"calendar_id", "where"})) for event in events]
    chosen = sources is None or any(source.id not in ignored for source in sources)
    if sources is None and not warnings:
        holder.keep(adapter, "", [(None, True, event) for event in plain])
    return plain, warnings, chosen, not missing, frozenset(kept)

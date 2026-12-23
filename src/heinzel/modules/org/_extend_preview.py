"""What a stay-longer would do for others, worked out before it is done, so that the person sees it first (ADR 0191)."""

__lazy_modules__ = [
    "heinzel.modules.org._attention_choosing",
    "heinzel.modules.org._read_age",
]

from collections.abc import Collection, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from typing import TYPE_CHECKING
from zoneinfo import ZoneInfo

from heinzel import Event
from heinzel.modules.org._attention_choosing import day_of
from heinzel.modules.org._attention_drafts import LONGEST, Writes, arrival, longer
from heinzel.modules.org._attention_store import Store
from heinzel.modules.org._extend_followup import Extension, Plan, Way, plan, selves
from heinzel.modules.org._read_age import FRESH
from heinzel.services.core._attention import CalendarEvents, Known, Object, ending, told_late
from heinzel.services.core._attention_next import Price
from heinzel.services.core._meeting_events import title_of

if TYPE_CHECKING:  # an older hz in memory lacks it (`tests/unit/cross_version_imports_test.py`)
    from heinzel.services.core._attention import Blind

NOBODY = "Nobody is told, and nothing moves."


@dataclass(frozen=True)
class Longer:
    """The running meeting an object ends, and what making it longer may do."""

    day: Known
    item: Object
    writes: Writes
    left: frozenset[str] = frozenset()
    """Ids of the events nothing is sent or moved by: their calendar can't be read."""
    blind: "Sequence[Blind]" = ()
    """The calendars that can't be read now."""
    out: frozenset[str] = frozenset()
    """Those of them, by id, that `left` leaves out; what the others said a moment ago still counts."""

    def until(self, seconds: int, now: datetime) -> Extension | None:
        """The extension to the epoch second `seconds`; None when the object is no meeting's end."""
        running = ending(self.day, now, self.item.id)
        if running is None:
            return None
        following = next(iter(self._late(now, running)), None)
        return Extension(
            running=running,
            until=datetime.fromtimestamp(seconds, UTC),
            events=list(self.day.events),
            item=self.item.id,
            notify=self.writes.notify,
            move=self.writes.move and self.writes.calendar,
            me=self.day.me,
            following=following,
            left=self.left,
        )

    def leaves(self, event: Event) -> bool:
        """Whether `event` hears nothing and stays as it is."""
        return event.id in self.left

    def _late(self, now: datetime, running: Event) -> list[Event]:
        """What a longer `running` makes the person late for, by what may be told and moved."""
        if not self.left:
            return told_late(self.day, now, running)
        known = [event for event in self.day.events if event.id not in self.left or event.id == running.id]
        return told_late(replace(self.day, events=known), now, running)

    def gaps(self, seconds: int, now: datetime) -> dict[str, object]:
        """What a draft says and remembers of the calendars that can't be read."""
        left = [event.id for event in self.day.events if event.id in self.left and event.start.timestamp() < seconds]
        return {"gap": self.missing(seconds, now), "without": [one.id for one in self.blind], "left": left}

    def missing(self, seconds: int, now: datetime) -> str:
        """Which calendars can't be read, and what a stay-longer leaves alone for that; empty while all can."""
        zone = ZoneInfo(self.day.home) if self.day.home else None
        lines: list[str] = []
        for one in self.blind:
            name = f'the calendar "{one.title}"' if one.title else "your calendar"
            at = "" if one.since is None else f"{datetime.fromtimestamp(one.since, UTC).astimezone(zone):%H:%M}"
            if one.id in self.out:
                lines.append(f"Without {name}: it can't be read{f' since {at}' if at else ''}.")
            else:
                lines.append(f"{name[0].upper()}{name[1:]} can't be read right now; what it said at {at} counts.")
        running = ending(self.day, now, self.item.id)
        first = None if running is None else next(iter(told_late(self.day, now, running)), None)
        late = first is not None and first.id in self.left and first.start.timestamp() < seconds
        alone = [f"{title_of(first)} isn't told"] if first is not None and late else []
        if running is not None and running.id in self.left and running.organized_by_user and self.writes.move:
            alone.append(f"{title_of(running)} keeps its time in the calendar")
        return "\n".join([*lines, *([f"So {' and '.join(alone)}."] if alone else [])])

    def says(self, seconds: int, now: datetime, way: Way | None = None) -> str:
        """In words, what others get and what moves at that end; empty when nothing does.

        One message goes one way: Slack, or mail to someone Slack does not reach; `way` is the one it went.
        """
        extension, work = self.until(seconds, now), self._work(seconds, now)
        if extension is None or work is None:
            return ""
        lines: list[str] = []
        if work.notice is not None and extension.following is not None and way != "none":
            by = {"slack": "Slack", "mail": "Mail"}.get(way or "", "Slack, else mail" if self.writes.mail else "Slack")
            lines.append(f'{by}, to {_whom(extension.following, work.notice.to)}: "{work.notice.text}"')
        zone = ZoneInfo(self.day.home) if self.day.home else None
        moves = {"running": (extension.running, "ends"), "next": (extension.following, "starts")}
        for move in work.moves:
            event, verb = moves[move.which]
            at = move.change.end if move.which == "running" else move.change.start
            if event is not None and at is not None:
                lines.append(
                    f"{title_of(event)} {verb} at {at.astimezone(zone):%H:%M} in the calendar, for its guests."
                )
        return "\n".join(lines)

    def priced(self, event: Event | None, now: datetime) -> list[Price]:
        """The prices of a stay-longer without a preview: what each sends and moves at once, its end, and their digest.

        `event` is the meeting after the object's boundary.
        """
        plain, found = self.plain(now), list[Price]()
        for price in self.item.prices:
            until = arrival("extend", price.minutes, self.item, now)
            shown = longer(price.minutes, self.item, event, now, self, until)
            changes = {"says": self.says(until, now) if plain else "", "until": until, "without": shown.gap}
            found.append(price.model_copy(update={**changes, "key": ":".join([shown.key, *shown.without])}))
        return found

    def _work(self, seconds: int, now: datetime) -> Plan | None:
        """What the switches do for others at that end; None when they are off or nothing runs."""
        extension = self.until(seconds, now)
        if extension is None or not (extension.notify or extension.move):
            return None
        me = selves(extension.events, extension.me)
        return plan(extension, notify=extension.notify, move=extension.move, me=me)

    def binds(self, seconds: int, now: datetime) -> list[str]:
        """The same as `says`, for comparing and never for showing: addresses, the text, and each change by its id."""
        work = self._work(seconds, now)
        if work is None:
            return []
        told = [] if work.notice is None else [work.notice.to.casefold(), work.notice.text, f"mail {self.writes.mail}"]
        for move in work.moves:
            times = (None if at is None else int(at.timestamp()) for at in (move.change.start, move.change.end))
            told.append(" ".join([move.which, move.event, *map(str, times)]))
        return told

    def _latest(self, now: datetime) -> int:
        return max(self.item.target, int(now.timestamp())) + LONGEST

    def tells(self, now: datetime) -> bool:
        """Whether some stay-longer from here does anything for others."""
        return bool(self.says(self._latest(now), now))

    def plain(self, now: datetime) -> bool:
        """Whether it goes out without a preview: the switches of ADR 0185 are the person's standing yes to one case.

        That is the one next meeting, someone else's, and the person's own running one. Several that begin together or
        one the person organizes is shown first. A calendar that can't be read is left out, and the line says so.
        """
        running = ending(self.day, now, self.item.id)
        if running is None or not self.tells(now):
            return False
        following = self._late(now, running)
        return not following or (len(following) == 1 and not following[0].organized_by_user)


def longer_by(
    found: CalendarEvents,
    store: Store,
    item: Object,
    writes: Writes,
    left: Collection[str] | None = None,
) -> Longer:
    """What making `item` longer may do, by what was read and chosen.

    A calendar that can't be read is left out once its last read is old. With `left`, for a click, so are the meetings
    of these ids: what the person was shown without them is done without them.
    """
    day, blind = day_of(found, store), tuple(found.blind)
    return Longer(day, item, writes, found.old | frozenset(left or ()), blind, out_of(found))


def shown_again(plans: Longer, found: CalendarEvents, *, failed: bool) -> Longer:
    """`plans` for a new preview: by what was read now, and once a calendar `failed`, without any that does."""
    if not failed:
        return replace(plans, left=found.old)
    return replace(plans, left=found.kept, out=frozenset(one.id for one in found.blind))


def out_of(found: CalendarEvents) -> frozenset[str]:
    """The calendars whose last read is too old to send or move something by it."""
    at = None if found.at is None else found.at.timestamp()
    return frozenset(
        one.id for one in found.blind if one.since is None or at is None or at - one.since > FRESH.total_seconds()
    )


def _whom(event: Event, address: str) -> str:
    """The name of who gets it, never the address."""
    people = [event.organizer, *event.attendees]
    name = next(
        (p.name for p in people if p is not None and p.email and p.email.casefold() == address.casefold()), None
    )
    return name if name and "@" not in name else ("a guest" if event.organized_by_user else "the organiser")

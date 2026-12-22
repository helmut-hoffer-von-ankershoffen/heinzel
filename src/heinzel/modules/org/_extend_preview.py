"""What a stay-longer would do for others, worked out before it is done, so that the person sees it first (ADR 0191)."""

from dataclasses import dataclass
from datetime import UTC, datetime
from zoneinfo import ZoneInfo

from heinzel import Event
from heinzel.modules.org._attention_drafts import LONGEST, Writes
from heinzel.modules.org._extend_followup import Extension, Plan, Way, plan, selves
from heinzel.services.core._attention import Known, Object, ending, told_late
from heinzel.services.core._attention_next import Price
from heinzel.services.core._meeting_events import title_of

NOBODY = "Nobody is told, and nothing moves."


@dataclass(frozen=True)
class Longer:
    """The running meeting an object ends, and what making it longer may do."""

    day: Known
    item: Object
    writes: Writes
    kept: frozenset[str] = frozenset()
    """Ids of the events known only from an old read."""

    def until(self, seconds: int, now: datetime) -> Extension | None:
        """The extension to the epoch second `seconds`; None when the object is no meeting's end."""
        running = ending(self.day, now, self.item.id)
        if running is None:
            return None
        following = next(iter(told_late(self.day, now, running)), None)
        return Extension(
            running=running,
            until=datetime.fromtimestamp(seconds, UTC),
            events=list(self.day.events),
            item=self.item.id,
            notify=self.writes.notify,
            move=self.writes.move and self.writes.calendar,
            me=self.day.me,
            following=following,
        )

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

    def priced(self, now: datetime) -> list[Price]:
        """The prices with what each stay-longer sends and moves at once, for one that goes out without a preview."""
        start = max(self.item.target, int(now.timestamp()))
        return [p.model_copy(update={"says": self.says(start + p.minutes * 60, now)}) for p in self.item.prices]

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

        That is the one next meeting, someone else's, read just now, and the person's own running one. Several that
        begin together, one the person organizes, or one known only from an old read is shown first.
        """
        running = ending(self.day, now, self.item.id)
        if running is None or not self.tells(now) or running.id in self.kept:
            return False
        following = told_late(self.day, now, running)
        alone = len(following) == 1 and not following[0].organized_by_user and following[0].id not in self.kept
        return alone or not following


def _whom(event: Event, address: str) -> str:
    """The name of who gets it, never the address."""
    people = [event.organizer, *event.attendees]
    name = next(
        (p.name for p in people if p is not None and p.email and p.email.casefold() == address.casefold()), None
    )
    return name if name and "@" not in name else ("a guest" if event.organized_by_user else "the organiser")

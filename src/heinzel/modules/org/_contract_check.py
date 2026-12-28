"""`hz org calendar-contract`: what a calendar connector fills of contract 2, and what it gets wrong (ADR 0028).

It reads this week through the bound connector and counts, per field, the events that fill it and the events that
withhold it on purpose, then lists problems. The connector's own tests can call `check_events` without a running hz.
"""

__lazy_modules__ = ["heinzel.modules.org._agenda"]

import re
from collections.abc import Iterable
from datetime import datetime, time, timedelta

from pydantic import Field
from rich.console import RenderableType
from rich.table import Table

from heinzel import CALENDAR_CONTRACT, Calendar, Event, Window
from heinzel.kernel import CapabilityView
from heinzel.modules.org._agenda import CALENDAR
from heinzel.spec._model import BaseModel

MAX_ROOMS = 8
MAX_NOTES = 2000
_HTML = re.compile(r"</?[A-Za-z][^<>]*>")
_ANSWERS = frozenset({"accepted", "declined", "tentative", "pending"})
FIELDS = (
    "location",
    "rooms",
    "description",
    "organizer",
    "attendees",
    "attendee answers",
    "response",
    "conference_url",
    "url",
    "private",
)
"""The fields the windows show, in the order the report lists them."""
MAX_PROBLEMS = 20


class CalendarContractReport(BaseModel):
    """How well a calendar connector fills contract 2 for this week's events."""

    contract: int = Field(description="The contract version this hz speaks.")
    adapter: str | None = Field(default=None, description="The connector read; none when none is connected.")
    events: int = Field(default=0, description="How many events were read.")
    filled: dict[str, int] = Field(default_factory=dict[str, int], description="Per field, events that fill it.")
    withheld: dict[str, int] = Field(
        default_factory=dict[str, int], description="Per field, events that left it out on purpose (`withheld`)."
    )
    problems: list[str] = Field(
        default_factory=list[str], description="What breaks the contract; empty when the connector is fine."
    )


def _filled(event: Event) -> set[str]:
    guests = list(event.attendees)
    return {
        name
        for name, present in {
            "location": bool(event.location),
            "rooms": bool(event.rooms),
            "description": bool(event.description),
            "organizer": event.organizer is not None,
            "attendees": bool(guests),
            "attendee answers": any(getattr(guest, "response", None) is not None for guest in guests),
            "response": event.response is not None,
            "conference_url": bool(event.conference_url),
            "url": bool(event.url),
            "private": bool(event.private),
        }.items()
        if present
    }


def _problems(event: Event) -> list[str]:
    label = f"{event.title[:40]!r}"
    found: list[str] = []
    rooms = {room.casefold() for room in event.rooms}
    if len(event.rooms) > MAX_ROOMS:
        found.append(f"{label}: {len(event.rooms)} rooms; at most {MAX_ROOMS}")
    for guest in event.attendees:
        if rooms & {(guest.name or "").casefold(), (guest.email or "").casefold()} - {""}:
            found.append(f"{label}: the room {guest.name or guest.email!r} is also an attendee; rooms are not guests")
        answer = getattr(guest, "response", None)
        if answer is not None and answer not in _ANSWERS:
            found.append(f"{label}: an attendee's response is {answer!r}, not one of {sorted(_ANSWERS)}")
    if event.response is not None and event.response not in _ANSWERS:
        found.append(f"{label}: response is {event.response!r}, not one of {sorted(_ANSWERS)}")
    if event.description:
        if _HTML.search(event.description):
            found.append(f"{label}: the description has HTML tags; send plain text")
        if len(event.description) > MAX_NOTES:
            found.append(f"{label}: the description is {len(event.description)} characters; at most {MAX_NOTES}")
        if event.private:
            found.append(f"{label}: a private event has a description; leave it out and name it in `withheld`")
    found.extend(
        f"{label}: {name} {link[:40]!r} is not an https link"
        for name, link in (("url", event.url), ("conference_url", event.conference_url))
        if link and not link.startswith("https://")
    )
    return found


def check_events(events: Iterable[Event]) -> CalendarContractReport:
    """Count, per field, the events that fill and withhold it, and list what breaks contract 2.

    The report names no adapter; the operation that read the events adds it.
    """
    filled: dict[str, int] = dict.fromkeys(FIELDS, 0)
    withheld: dict[str, int] = {}
    problems: list[str] = []
    total = 0
    for event in events:
        total += 1
        for name in _filled(event):
            filled[name] += 1
        for name in set(event.withheld):
            withheld[name] = withheld.get(name, 0) + 1
        problems.extend(_problems(event))
    return CalendarContractReport(
        contract=CALENDAR_CONTRACT,
        events=total,
        filled=filled,
        withheld=dict(sorted(withheld.items())),
        problems=problems[:MAX_PROBLEMS],
    )


def read_contract(calendar: Calendar, view: CapabilityView, now: datetime) -> CalendarContractReport:
    """Read the week of `now` through the bound connector and check it."""
    adapter, problem = view.serves(CALENDAR)
    if adapter is None or problem is not None:
        return CalendarContractReport(
            contract=CALENDAR_CONTRACT,
            problems=[f"No calendar connector can be read: {problem or 'none is bound'}. {view.fix('calendar')}"],
        )
    monday = now.date() - timedelta(days=now.weekday())
    window = Window(
        since=datetime.combine(monday, time(), tzinfo=now.tzinfo),
        until=datetime.combine(monday + timedelta(days=7), time(), tzinfo=now.tzinfo),
    )
    try:
        events = calendar.events(window)
    except Exception as exc:  # noqa: BLE001 - a connector that breaks the contract is the finding
        return CalendarContractReport(
            contract=CALENDAR_CONTRACT, adapter=adapter, problems=[f"Reading the week failed: {exc}"[:300]]
        )
    return check_events(events).model_copy(update={"adapter": adapter})


def render_contract(report: CalendarContractReport) -> RenderableType:
    """A table of the fields and, below it, the problems."""
    table = Table(
        title=f"Calendar contract {report.contract}: {report.adapter or 'no connector'}, {report.events} events",
        caption="; ".join(report.problems) if report.problems else "No problems.",
    )
    table.add_column("Field")
    table.add_column("Filled", justify="right")
    table.add_column("Withheld", justify="right")
    for name, count in report.filled.items():
        table.add_row(name, str(count), str(report.withheld.get(name, 0)))
    for name, count in report.withheld.items():
        if name not in report.filled:
            table.add_row(name, "-", str(count))
    return table


def contract_status(report: CalendarContractReport) -> int:
    """Exit status 1 when the report has a problem."""
    return 1 if report.problems else 0

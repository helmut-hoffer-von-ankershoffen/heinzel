"""How `hz org show` and `hz org agenda` look in a terminal."""

__lazy_modules__ = [
    "heinzel.modules.org._agenda",
    "heinzel.modules.org._models",
]

from datetime import datetime

from rich.console import Group, RenderableType
from rich.table import Table
from rich.text import Text

from heinzel import Event
from heinzel.modules.org._agenda import Agenda
from heinzel.modules.org._models import Profile


def render_profile(profile: Profile) -> RenderableType:
    """The profile as a table of settings, and what to run when something is missing."""
    table = Table(title="Your profile", show_header=False)
    table.add_column("Setting")
    table.add_column("Value", overflow="fold")
    rows = {
        "handle": profile.handle,
        "role": profile.role,
        "time zone": profile.timezone,
        "working hours": profile.working_hours if profile.working_hours_set else f"{profile.working_hours} (default)",
        "GitHub login": profile.github,
        "coding agent": profile.coding_agent,
        "name": profile.name,
        "email": profile.email,
    }
    for name, value in rows.items():
        table.add_row(name, Text(value or "not set"))
    notes: list[Text] = []
    if profile.retired_role:
        notes.append(Text(f"Your saved role {profile.retired_role!r} is no longer offered: choose a new one."))
    if not profile.complete:
        notes.append(Text(f"Missing {', '.join(profile.missing)}: run `{profile.fix}`."))
    return Group(table, *notes) if notes else table


def render_agenda(agenda: Agenda) -> RenderableType:
    """The meeting now and the next one, one line each, or why they can't be read and what to run."""
    if agenda.problem is not None:
        fix = f" Run `{agenda.fix}`." if agenda.fix else ""
        return Text(f"{agenda.problem}{fix}")
    now = Text("Now:  ")
    current, upcoming = agenda.current, agenda.next
    now = Text("Now:  ")
    now.append(_event(current, "until", current.end, agenda.now) if current else "free")
    then = Text("Next: ")
    then.append(_event(upcoming, "at", upcoming.start, agenda.now) if upcoming else "nothing until the end of tomorrow")
    if agenda.asked is None:
        return Group(now, then)
    word = "Not answered" if agenda.asked.response == "pending" else "Maybe"
    return Group(now, Text(f"{word}: {_event(agenda.asked, 'at', agenda.asked.start, agenda.now)}"), then)


def _event(event: Event, word: str, at: datetime, now: datetime) -> str:
    when = at.astimezone(now.tzinfo)
    day = "" if when.date() == now.date() else f"{when:%a} "
    join = f" ({event.conference_url})" if event.conference_url else ""
    return f"{event.title}, {word} {day}{when:%H:%M}{join}"

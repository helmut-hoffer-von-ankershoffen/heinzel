"""Calendar provider contracts (ADR 0028)."""

from collections.abc import Sequence
from datetime import date, datetime, time, timedelta, tzinfo
from typing import TYPE_CHECKING, Annotated, Any, Literal, Protocol, Self, cast
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import AfterValidator, AwareDatetime, ConfigDict, Field, field_validator, model_validator

from heinzel.spec._contacts import Participant
from heinzel.spec._model import BaseModel
from heinzel.spec._provider_bindings import ProviderValidation, provider_bindings
from heinzel.spec._published import published_provider
from heinzel.spec._window import Window

__all__ = [
    "CALENDAR_CONTRACT",
    "MAX_NOTES",
    "MAX_PLACE",
    "MAX_ROOMS",
    "Calendar",
    "CalendarWeb",
    "Event",
    "EventCancellation",
    "EventChange",
    "EventDraft",
    "EventKind",
    "FreeBusy",
    "HttpsUrl",
    "Invitee",
    "TimeSpan",
    "Withheld",
    "WorkingLocation",
    "WorkingLocationType",
    "is_https_url",
]

CALENDAR_CONTRACT = 2
"""The version of the calendar connector contract (ADR 0028). Version 2 only adds optional fields to `Event` (`rooms`,
`description`, `private`, `withheld`, a per-guest `response`) and the optional `Calendar.web`; a version 1 connector
works unchanged and the windows leave out a row whose field is absent. Version 1 has no such name. Later additions stay
optional and keep the number: `Event.kind`, `Event.working_location`, `Event.color` and `Event.color_label`,
`Event.ical_uid` and `Event.original_start` (by which Core shows an entry several calendars hold once), and the
optional `Calendar.set_working_location` and `Calendar.restore_event` (an adapter without one doesn't support it, ADR
0160), `CalendarSources.event` (one event by its id), `Event.series`, and the keywords `repeat`, `series`, `all_day` and
`notes_end` of the writes (ADR 0178, 0239)."""

MAX_ROOMS = 8
"""Most rooms one `Event` lists."""
MAX_NOTES = 2000
"""Longest `Event.description` kept, in characters."""
MAX_PLACE = 100
"""Longest working-location or color label kept; longer ones are cut."""
_MAX_UID = 1024
"""Longest `Event.ical_uid` taken."""
_HEX = "0123456789abcdef"

Withheld = Literal["description", "attendees", "location", "rooms", "conference"]
"""A field of an event a connector left out on purpose."""


def is_https_url(link: str) -> bool:
    """Whether `link` is an https address a window may open.

    It has a host, no user or password, a valid port, and no space, quote, backslash or unprintable character.
    `Event.url` and `Event.conference_url` keep only such links.
    """
    try:
        parts = urlsplit(link)
        parts.port  # noqa: B018 - raises for a bad port
    except ValueError:
        return False
    return (
        parts.scheme == "https"
        and bool(parts.hostname)
        and parts.username is None
        and parts.password is None
        and not any(c.isspace() or c in "\"'\\" or not c.isprintable() for c in link)
    )


def _https_only(link: str) -> str:
    if not is_https_url(link):
        msg = f"{link[:40]!r} isn't an https link"
        raise ValueError(msg)
    return link


HttpsUrl = Annotated[str, AfterValidator(_https_only)]
"""A string field that must be an https link (`is_https_url`), for a connector's own models; a validation error
otherwise. `Event` itself drops such a link to none instead."""


@published_provider
class Invitee(Participant):
    """A guest of an event: who they are and, when the vendor says, how they answered."""

    response: Literal["accepted", "declined", "tentative", "pending"] | None = Field(
        default=None, description="This guest's answer: one of `RESPONSES`; none when the vendor doesn't say."
    )
    optional: bool = Field(default=False, description="Whether they are invited as optional.")


def _as_guest(guest: Any) -> Any:  # noqa: ANN401 - pydantic's raw input
    """A plain `Participant` becomes a guest with no known answer; anything else passes through."""
    return guest.model_dump() if isinstance(guest, Participant) and not isinstance(guest, Invitee) else guest


EventKind = Literal["default", "focus_time", "out_of_office", "working_location", "task", "birthday", "from_gmail"]
"""Vendor-neutral sort of a calendar entry; only `default` and `from_gmail` count as meetings."""


def _short(text: Any) -> Any:  # noqa: ANN401 - pydantic's raw input
    """A label as one trimmed line of at most `MAX_PLACE` characters; none when nothing is left."""
    if not isinstance(text, str):
        return text
    line = " ".join("".join(c if c.isprintable() else " " for c in text).split())[:MAX_PLACE].strip()
    return line or None


WorkingLocationType = Literal["home", "office", "custom"]
"""Where the user works: at home, in an office of their organization, or at a place they name."""


@published_provider
class WorkingLocation(BaseModel):
    """Where the user works for a span of time: at home, in an office, or somewhere else they name.

    On an `Event` of kind `working_location` its span is the event's `start` and `end`; at most one applies at a time.
    `Calendar.set_working_location` takes one for a whole day.
    """

    model_config = ConfigDict(frozen=True)

    type: WorkingLocationType = Field(
        description="`home`, `office` (a building the organization knows) or `custom` (a place the user names)."
    )
    label: str | None = Field(
        default=None,
        description="The office's or the place's name as the user sees it, one line of at most 100 characters; none "
        "for home, and optional for an office.",
    )

    @field_validator("label", mode="before")
    @classmethod
    def _label_is_one_line(cls, label: Any) -> Any:  # noqa: ANN401 - pydantic's raw input
        return _short(label)

    @model_validator(mode="before")
    @classmethod
    def _home_has_no_label(cls, data: Any) -> Any:  # noqa: ANN401 - pydantic's raw input
        if not isinstance(data, dict):
            return data
        raw = cast("dict[str, Any]", data)
        return raw | {"label": None} if raw.get("type") == "home" else raw

    @model_validator(mode="after")
    def _custom_names_a_place(self) -> Self:
        if self.type == "custom" and not self.label:
            msg = "A custom working location needs a label"
            raise ValueError(msg)
        return self


def _zone(name: object) -> ZoneInfo | None:
    if not isinstance(name, str) or not name:
        return None
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        return None


DST_SLACK = timedelta(hours=1)
"""How far the two ends' offsets may differ when an entry carries only offsets: a daylight saving change."""


def own_dates(start: datetime, end: datetime, timezone: str | None = None) -> tuple[date, date] | None:
    """The dates an entry covers, the end exclusive, when it runs from 00:00 to 00:00 one or more days later.

    In `timezone` (an IANA name), else the zone its start carries, else each end's own offset (at most an hour
    apart). None for anything else: a 09:00 to 09:00 shift, a 23 hour block, midnight in some other zone.
    """
    zone: tzinfo | None = _zone(timezone) or (start.tzinfo if isinstance(start.tzinfo, ZoneInfo) else None)
    first, last = (start.astimezone(zone), end.astimezone(zone)) if zone is not None else (start, end)
    if zone is None:
        offsets = (first.utcoffset(), last.utcoffset())
        if None in offsets or abs(cast("timedelta", offsets[0]) - cast("timedelta", offsets[1])) > DST_SLACK:
            return None
    if first.timetz().replace(tzinfo=None) != time() or last.timetz().replace(tzinfo=None) != time():
        return None
    if last.date() <= first.date():
        return None
    return first.date(), last.date()


def _midnight(day: date, zone: tzinfo | None) -> datetime:
    return datetime.combine(day, time(), tzinfo=zone)


def _hex_color(color: Any) -> Any:  # noqa: ANN401 - pydantic's raw input
    """`#rrggbb` in lower case, from `#RRGGBB` or `#rgb`; anything else is no color (none)."""
    if not isinstance(color, str):
        return None
    text = color.strip().casefold()
    if len(text) == 4 and text.startswith("#"):  # noqa: PLR2004 - `#rgb`
        text = "#" + "".join(c * 2 for c in text[1:])
    if len(text) != 7 or not text.startswith("#") or any(c not in _HEX for c in text[1:]):  # noqa: PLR2004 - `#rrggbb`
        return None
    return text


@published_provider
class Event(BaseModel):
    """One occurrence of an entry in a calendar; a recurring entry is expanded into its occurrences."""

    id: str = Field(description="Identifier of this occurrence in the adapter's notation.")
    title: str = Field(description="Title (summary) of the event.")
    start: AwareDatetime = Field(description="When it starts; midnight in the calendar's zone for an all-day event.")
    end: AwareDatetime = Field(description="When it ends, exclusive; the next midnight for an all-day event.")
    all_day: bool = Field(default=False, description="Whether it is an all-day event.")
    organizer: Participant | None = Field(default=None, description="Who organizes it; none if the vendor doesn't say.")
    attendees: list[Invitee] = Field(
        default_factory=list[Invitee],
        description="Who is invited, the user included, rooms not; a plain `Participant` is a guest whose answer "
        "is not known.",
    )
    status: str = Field(default="confirmed", description="State in the vendor's words, e.g. `confirmed`, `cancelled`.")
    conference_id: str | None = Field(
        default=None,
        description="Identifier of the conference it is held in, in the meeting tool's notation (a Zoom meeting "
        "number taken from the conferencing data, location or description; a Meet code), so that the `Meeting` with "
        "the same `conference_id` and an overlapping time is this event's meeting; none without conferencing.",
    )
    conference_url: str | None = Field(default=None, description="Link to join the conference; none without one.")
    url: str | None = Field(default=None, description="Where people open it; none if it has no web address.")
    location: str | None = Field(default=None, description="Where it takes place, in the event's words; none if unset.")
    response: Literal["accepted", "declined", "tentative", "pending"] | None = Field(
        default=None,
        description="The user's own answer to the invitation: one of `RESPONSES`, or `pending` while unanswered; "
        "none when the user is not among the attendees.",
    )
    organized_by_user: bool = Field(
        default=False, description="Whether the user organizes it, and so may move or cancel it for everyone."
    )
    rooms: list[str] = Field(
        default_factory=list[str],
        max_length=MAX_ROOMS,
        description="Booked rooms and other resources, by display name; none if there are none or the vendor "
        "doesn't say (contract 2).",
    )
    description: str | None = Field(
        default=None,
        max_length=MAX_NOTES,
        description="The invitation's notes as plain text, up to 2000 characters; none if there are none, and always "
        "none when `private` is set. Written by whoever sent the invitation (contract 2).",
    )
    private: bool = Field(
        default=False, description="Whether the vendor marks the event private or confidential (contract 2)."
    )
    ical_uid: str | None = Field(
        default=None,
        exclude=True,
        description="The entry's iCalendar UID (RFC 5545), the same in every calendar that holds a copy of it; Core "
        "shows each entry once by it and never passes it on. None when the vendor doesn't say; one that isn't a line "
        "of at most 1024 characters counts as none.",
    )
    original_start: AwareDatetime | None = Field(
        default=None,
        exclude=True,
        description="For an occurrence of a recurring entry, when the series put it before any move (Google's "
        "`originalStartTime`); with `ical_uid` it names the occurrence in every calendar. None for a single entry; "
        "never passed on.",
    )
    series: str | None = Field(
        default=None,
        max_length=1024,
        description="For an occurrence of a recurring entry, the id of the whole series in the adapter's words; none "
        "for a single entry, or when the vendor doesn't say.",
    )
    kind: EventKind = Field(
        default="default",
        description="What sort of entry it is, in vendor-neutral words: `default` (a meeting or plain event), "
        "`focus_time`, `out_of_office`, `working_location` (where the user works that day), `task` (a to-do with a "
        "due time), `birthday`, or `from_gmail` (created from a mail). Only `default` and `from_gmail` count as "
        "meetings.",
    )
    withheld: list[Withheld] = Field(
        default_factory=list[Withheld],
        description="Fields the connector left out on purpose, so a window can say so (contract 2).",
    )
    working_location: WorkingLocation | None = Field(
        default=None,
        description="Where the user works during this entry's span (home, office or a named place); only on kind "
        "`working_location`, and none when the vendor doesn't say.",
    )
    color: str | None = Field(
        default=None,
        description="The color the user gave this entry, as sRGB hex `#rrggbb` in lower case; the connector resolves "
        "the vendor's color ids. None keeps the calendar's own look; anything that isn't such a color counts as none.",
    )
    color_label: str | None = Field(
        default=None,
        description="The name of that color or of the label it stands for, one line of at most 100 characters; none "
        "without one.",
    )
    free: bool = Field(
        default=False,
        description="Whether the entry shows as free and blocks no time (Google's `transparent`); false when the "
        "vendor doesn't say. A free entry is never a meeting.",
    )
    timezone: str | None = Field(
        default=None,
        description="The IANA zone the entry's own times are set in (Google's `start.timeZone`); none when the vendor "
        "doesn't say. An entry from 00:00 to 00:00 one or more days later in it is all-day.",
    )

    if TYPE_CHECKING:
        # What a connector passes: `attendees` takes any sequence of `Participant`s (contract 1) or `Invitee`s, which
        # the before-validator makes guests, while the field reads as `list[Invitee]`. Type checkers only.
        def __init__(  # noqa: PLR0913 - one keyword per field, as pydantic's own initializer
            self,
            *,
            id: str,  # noqa: A002 - the field's name
            title: str,
            start: datetime,
            end: datetime,
            all_day: bool = False,
            organizer: Participant | None = None,
            attendees: Sequence[Participant | Invitee] = (),
            status: str = "confirmed",
            conference_id: str | None = None,
            conference_url: str | None = None,
            url: str | None = None,
            location: str | None = None,
            response: Literal["accepted", "declined", "tentative", "pending"] | None = None,
            organized_by_user: bool = False,
            rooms: Sequence[str] = (),
            description: str | None = None,
            private: bool = False,
            ical_uid: str | None = None,
            original_start: datetime | None = None,
            series: str | None = None,
            kind: EventKind = "default",
            withheld: Sequence[Withheld] = (),
            working_location: WorkingLocation | None = None,
            color: str | None = None,
            color_label: str | None = None,
            free: bool = False,
            timezone: str | None = None,
        ) -> None: ...

    @field_validator("color", mode="before")
    @classmethod
    def _color_is_hex(cls, color: Any) -> Any:  # noqa: ANN401 - pydantic's raw input
        return _hex_color(color)

    @field_validator("timezone", mode="before")
    @classmethod
    def _timezone_is_known(cls, name: Any) -> Any:  # noqa: ANN401 - pydantic's raw input
        """An IANA name this machine knows, else none: a zone that can't be read decides nothing."""
        return name if _zone(name) is not None else None

    @model_validator(mode="after")
    def _midnight_to_midnight_is_all_day(self) -> Self:
        """An entry from 00:00 to 00:00 one or more days later in its own zone is all-day, on its own dates.

        Its own zone is `timezone`, else the zone its times carry (the calendar's, as the vendor stamps them; across a
        daylight saving change each end keeps its own offset). Its times become midnight of those dates in the zone
        its start carries, as for any all-day entry, so every reader lists it under the day and never as hours.
        """
        if self.all_day:
            return self
        days = own_dates(self.start, self.end, self.timezone)
        if days is None:
            return self
        carried = self.start.tzinfo
        self.all_day = True
        self.start = _midnight(days[0], carried)
        self.end = _midnight(days[1], carried)
        return self

    @field_validator("color_label", mode="before")
    @classmethod
    def _color_label_is_one_line(cls, label: Any) -> Any:  # noqa: ANN401 - pydantic's raw input
        return _short(label)

    @model_validator(mode="before")
    @classmethod
    def _private_events_keep_no_notes(cls, data: Any) -> Any:  # noqa: ANN401 - pydantic's raw input
        """Drop the notes of a private event and say so, whatever the connector sent."""
        if not isinstance(data, dict):
            return data
        raw = cast("dict[str, Any]", data)
        if not raw.get("private"):
            return raw
        kept: dict[str, Any] = {key: value for key, value in raw.items() if key != "description"}
        withheld: list[Any] = list(kept.get("withheld") or [])
        if "description" not in withheld:
            withheld.append("description")
        return kept | {"withheld": withheld}

    @field_validator("attendees", mode="before")
    @classmethod
    def _plain_participants_are_guests(cls, attendees: Any) -> Any:  # noqa: ANN401 - pydantic's raw input
        """A connector of contract 1 hands over `Participant`s, in any sequence: guests with no known answer."""
        if isinstance(attendees, str | bytes) or not isinstance(attendees, Sequence):
            return attendees
        return [_as_guest(guest) for guest in attendees]  # pyright: ignore[reportUnknownVariableType]

    @field_validator("url", "conference_url")
    @classmethod
    def _links_are_https(cls, link: str | None) -> str | None:
        """Only an https address is a link; anything else is dropped, as the windows never open it."""
        return link if link is not None and is_https_url(link) else None

    @field_validator("ical_uid", mode="before")
    @classmethod
    def _uid_is_one_line(cls, uid: Any) -> Any:  # noqa: ANN401 - pydantic's raw input
        """A UID is a non-empty printable line of at most `_MAX_UID` characters; anything else is none."""
        if not isinstance(uid, str) or not uid or len(uid) > _MAX_UID or not uid.isprintable():
            return None
        return uid


@published_provider
class CalendarWeb(BaseModel):
    """Where the calendar's own web app shows the days of a week, for "Open in <Calendar>"."""

    label: str = Field(description="The calendar's name, e.g. `Google Calendar`; the button reads `Open in <label>`.")
    week: str = Field(description="The https address of the week view for the week asked about.")
    days: dict[date, str] = Field(description="The https address of the day view for each day asked about.")


@published_provider
class TimeSpan(BaseModel):
    """A half-open span of time `[start, end)`."""

    start: AwareDatetime = Field(description="When it starts, inclusive.")
    end: AwareDatetime = Field(description="When it ends, exclusive.")


@published_provider
class FreeBusy(BaseModel):
    """When one person's calendar is busy within a window, as far as the user may see it."""

    who: Participant = Field(description="Whose calendar: the user, or a person asked about by address.")
    busy: list[TimeSpan] = Field(default_factory=list[TimeSpan], description="Busy spans in the window, by start.")
    known: bool = Field(
        default=True,
        description="Whether the vendor showed this calendar; false when it is hidden from the user or unknown, and "
        "then `busy` says nothing.",
    )


@published_provider
class EventDraft(BaseModel):
    """A new event, as `Calendar.create_event` puts it in the user's calendar."""

    model_config = ConfigDict(frozen=True)

    title: str = Field(min_length=1, description="Title (summary) of the event, one line.")
    start: AwareDatetime = Field(description="When it starts; midnight of the first day for an all-day event.")
    end: AwareDatetime = Field(description="When it ends, exclusive; the next midnight for a one-day all-day event.")
    all_day: bool = Field(default=False, description="Whether it is an all-day event (its times count as dates).")
    attendees: list[str] = Field(
        default_factory=list, description="Email addresses of the people to invite; the user organizes it."
    )
    location: str | None = Field(default=None, description="Where it takes place, one line; none to leave it unset.")
    description: str | None = Field(default=None, description="Notes for the attendees, plain text; none for none.")
    conference: bool = Field(
        default=False, description="Whether to add a video call from the calendar's own conferencing (e.g. Meet)."
    )
    notify: bool = Field(default=True, description="Whether the attendees get an invitation by mail.")

    @field_validator("title")
    @classmethod
    def _title_is_one_line(cls, title: str) -> str:
        return ProviderValidation().one_line(title, "The title", provider_bindings().MAX_TITLE) or ""

    @field_validator("location")
    @classmethod
    def _location_is_one_line(cls, location: str | None) -> str | None:
        return ProviderValidation().one_line(location, "The location", provider_bindings().MAX_TITLE)

    @field_validator("description")
    @classmethod
    def _description_is_bounded(cls, description: str | None) -> str | None:
        return ProviderValidation().bounded(description, "The description", provider_bindings().MAX_DESCRIPTION)

    @field_validator("attendees")
    @classmethod
    def _attendees_are_addresses(cls, attendees: list[str]) -> list[str]:
        return provider_bindings().plain_addresses(attendees, "Attendees")

    @model_validator(mode="after")
    def _ends_after_it_starts(self) -> Self:
        if not self.title:
            msg = "An event needs a title"
            raise ValueError(msg)
        if self.end <= self.start:
            msg = f"The event ends ({self.end.isoformat()}) before it starts ({self.start.isoformat()})"
            raise ValueError(msg)
        return self


@published_provider
class EventChange(BaseModel):
    """What `Calendar.update_event` changes in an event; a field left unset stays as it is."""

    model_config = ConfigDict(frozen=True)

    title: str | None = Field(default=None, description="A new title, one line.")
    start: AwareDatetime | None = Field(default=None, description="A new start; the end moves along if not given.")
    end: AwareDatetime | None = Field(default=None, description="A new end, exclusive.")
    location: str | None = Field(default=None, description="A new location, one line.")
    description: str | None = Field(default=None, description="New notes for the attendees, plain text.")
    attendees: list[str] | None = Field(
        default=None, description="The full new list of people invited, by email address; the user stays organizer."
    )
    notify: bool = Field(default=True, description="Whether the attendees get the update by mail.")

    @field_validator("title")
    @classmethod
    def _title_is_one_line(cls, title: str | None) -> str | None:
        title = ProviderValidation().one_line(title, "The title", provider_bindings().MAX_TITLE)
        if title == "":
            msg = "A new title can't be empty"
            raise ValueError(msg)
        return title

    @field_validator("location")
    @classmethod
    def _location_is_one_line(cls, location: str | None) -> str | None:
        return ProviderValidation().one_line(location, "The location", provider_bindings().MAX_TITLE)

    @field_validator("description")
    @classmethod
    def _description_is_bounded(cls, description: str | None) -> str | None:
        return ProviderValidation().bounded(description, "The description", provider_bindings().MAX_DESCRIPTION)

    @field_validator("attendees")
    @classmethod
    def _attendees_are_addresses(cls, attendees: list[str] | None) -> list[str] | None:
        return None if attendees is None else provider_bindings().plain_addresses(attendees, "Attendees")

    @model_validator(mode="after")
    def _changes_something_that_fits(self) -> Self:
        changed = {name for name in type(self).model_fields if name != "notify" and getattr(self, name) is not None}
        if not changed:
            msg = "The change changes nothing: give a title, start, end, location, description or attendees"
            raise ValueError(msg)
        if self.start is not None and self.end is not None and self.end <= self.start:
            msg = f"The event would end ({self.end.isoformat()}) before it starts ({self.start.isoformat()})"
            raise ValueError(msg)
        return self


@published_provider
class EventCancellation(BaseModel):
    """What `Calendar.cancel_event` cancelled."""

    id: str = Field(description="The event (occurrence) that was cancelled.")
    notified: bool = Field(description="Whether the attendees were told by mail.")


@published_provider
class Calendar(Protocol):
    """The user's calendar, such as Google Calendar (capability `calendar`).

    Writes change the user's own calendar and, through invitations, other people's: only publish operations
    (`read_only=False`) that declared `calendar:write` get a handle on which they work (ADR 0028), and Heinzelmännchen's
    operations show what a write will do before the person confirms it (ADR 0038).

    An adapter may also have `web(days: list[date]) -> CalendarWeb | None`, where the calendar's web app shows those
    days (one week), for "Open in <Calendar>". It is no method of this protocol, so an adapter without it stays valid
    and is asked nothing (as `CalendarSources`, ADR 0028).
    """

    def events(self, window: Window) -> list[Event]:
        """The user's events that overlap `window`, recurrences expanded, cancelled ones included, by start.

        Mode: read.
        """
        ...

    def free_busy(self, people: str, window: Window) -> list[FreeBusy]:
        """When the user and `people` (comma-separated plain addresses, `free_busy_people`; empty: the user) are busy.

        The user first, then each person in the order given; a calendar the vendor doesn't show is `known=False`.
        Mode: read.
        """
        ...

    def create_event(self, event: EventDraft, *, repeat: str | None = None) -> Event:
        """Put `event` in the user's calendar, the user organizing it, and invite its attendees. Mode: write.

        `repeat` makes it a series: one RFC 5545 rule without its name, such as `FREQ=WEEKLY;COUNT=6`, kept at the
        same time of day in the zone `event.start` carries. The first occurrence comes back, with its `series`.
        """
        ...

    def update_event(
        self,
        event: str,
        change: EventChange,
        *,
        series: bool = False,
        all_day: bool | None = None,
        notes_end: str | None = None,
    ) -> Event:
        """Change the event `event` (an `Event.id`; one occurrence of a recurring one) as `change` says. Mode: write.

        `series`: every occurrence of the series it belongs to, moved by as much as this one. `all_day` makes an entry
        with times one of whole days, or the other way round; then `change` has both `start` and `end`.

        `notes_end`: `change.description` takes the place of these words at the end of the notes, and all before them
        stays as the vendor holds it, also what `Event.description` leaves out: formatting, what is private or too
        long. Empty words add it below. Notes that do not end with exactly these words are refused with a
        `HeinzelError`. Without it, `change.description` replaces all of the notes.
        """
        ...

    def cancel_event(self, event: str, notify: bool, *, series: bool = False) -> EventCancellation:
        """Cancel the event `event` (an `Event.id`) for everyone, telling the attendees if `notify`. Mode: write.

        `series`: every occurrence of the series it belongs to.
        """
        ...

    def restore_event(self, event: str) -> Event:
        """Bring back an event `cancel_event` cancelled, by the id it gave, as it was, telling nobody. Mode: write.

        Optional (ADR 0160): an adapter that doesn't define it, or lists it in `unsupported`, can't, and hz then says
        that this cancellation has no Undo.
        """
        ...

    def respond(self, event: str, response: str) -> Event:
        """Answer the invitation to `event` (an `Event.id`) with `response`, one of `RESPONSES`. Mode: write."""
        ...

    def set_working_location(self, day: date, location: WorkingLocation) -> Event:
        """Make `location` the user's working location for the whole of `day`, replacing the one set for it.

        Returns the entry of kind `working_location` as it now is. Optional (ADR 0160): an adapter that doesn't define
        it, or lists it in `unsupported`, can't edit working locations, and the windows offer no edit. Mode: write.
        """
        ...

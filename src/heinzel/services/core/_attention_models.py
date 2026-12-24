"""The countdown object and everything it is made of, as the routes serve it and the state file keeps it."""

from datetime import datetime
from typing import Literal

from pydantic import ConfigDict, Field, JsonValue

from heinzel.services.core._attention_choices import Act, Choice, Level, Mode
from heinzel.services.core._attention_next import After, Price
from heinzel.services.core._attention_overlap import Chain, LongRun, Overlap
from heinzel.services.core._invitations import Card
from heinzel.spec._calendar import Event
from heinzel.spec._model import BaseModel
from heinzel.spec._org import CalendarSpeaker

DoneKind = Literal["joined", "declined", "ended", "missed"]


class _Record(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class Current(_Record):
    title: str = Field(description="The running meeting's title.")
    private: bool = Field(
        default=False, description="Whether the calendar marks it private: a window shows no title of it."
    )
    kind: Literal["meeting", "own", "focus"] = Field(
        default="meeting", description="A meeting with others, a block of your own, or focus time you started."
    )


class Running(_Record):
    """A meeting and its span, for the time left in it or until it beside the Mac's menu bar icon."""

    title: str = Field(description="Its title.")
    start: int = Field(description="When it began, in epoch seconds.")
    end: int = Field(description="When it ends, in epoch seconds.")
    where: str | None = Field(
        default=None,
        description='Where it is as one short line (the room nearest you, "+N" for other rooms, or the video '
        "service when it has no room); null when the calendar says neither.",
    )
    id: str | None = Field(default=None, description="On `coming`: what a device names to say how long the way is.")
    address: str | None = Field(default=None, description="On `coming`: where to travel to, if it is an address.")


class Changed(_Record):
    """The meeting shown a moment ago changed: said once, quietly."""

    kind: Literal["moved", "cancelled"] = Field(description="What happened to it.")
    title: str = Field(description="Its title.")
    was: int = Field(description="When it was to start, in epoch seconds.")
    start: int | None = Field(default=None, description="When it starts now; null for a cancelled one.")
    instead: str | None = Field(
        default=None, description="The meeting that counts again, because you had chosen the other one."
    )


class Asked(Running):
    """A meeting coming up that you have not settled: named as such, never as your next one."""

    answer: Literal["pending", "tentative"] = Field(description="Not answered yet, or you said maybe.")


class Saved(_Record):
    """A meeting you ended early: said once, kindly."""

    minutes: int = Field(description="How many minutes you gave back.")
    people: int = Field(description="To how many people, you included.")
    at: int = Field(description="When, in epoch seconds.")


class Next(_Record):
    id: str = Field(
        default="",
        description="A digest naming this meeting's start, never the provider's event id. Another meeting with the "
        "same title and time has another one.",
    )
    title: str = Field(description="The next meeting's title.")
    private: bool = Field(
        default=False, description="Whether the calendar marks it private: a window shows no title of it."
    )
    place: str | None = Field(default=None, description="Where it is, if the calendar says.")
    where: str | None = Field(
        default=None,
        description='`place` as one short line to show (the room nearest you, "+N" for other rooms, or the video '
        "service when it has no room); `place` stays the full text for a tooltip. Null when neither is known.",
    )
    join: str | None = Field(default=None, description="Its https video link, if any.")
    address: str | None = Field(
        default=None,
        description="`place` when it is somewhere to travel to, for directions; null for a link, a video service or "
        "booked rooms.",
    )
    people: int = Field(default=0, description="How many others take part, as far as the calendar says.")


class Also(_Record):
    """One more meeting at the same time, or one not settled after the running one: one quiet line."""

    id: str = Field(default="", description="A digest naming this meeting's start, as `next.id`.")
    title: str = Field(description="Its title.")
    private: bool = Field(
        default=False, description="Whether the calendar marks it private: a window shows no title of it."
    )
    start: int = Field(description="When it starts, in epoch seconds.")
    where: str | None = Field(default=None, description="Where it is as one short line; null when unknown.")
    join: str | None = Field(default=None, description="Its https video link, if any.")
    unanswered: bool = Field(default=False, description="Whether you have not answered its invitation.")
    maybe: bool = Field(default=False, description="Whether you said maybe to it.")
    aside: bool = Field(default=False, description="Whether you do not go to it, because you chose the other one.")
    own: bool = Field(default=False, description="Whether it is a block of your own that begins during the meeting.")


class Speaker(_Record):
    name: str = Field(default="Heinzel", description="Who speaks the countdown's lines.")
    hat: str = Field(default="#0f766e", description="The speaker's hat colour.")
    session: str | None = Field(
        default=None, description="The speaking Heinzel's session id, so clients draw its own look; null if unknown."
    )


HATS = {
    "red": "#E8572A",
    "rust": "#B5532F",
    "ochre": "#B7841C",
    "green": "#43A047",
    "teal": "#1F9488",
    "blue": "#1E88E5",
    "purple": "#8E5BD8",
    "slate": "#64748B",
}
"""The hat names and their colours, as `web/src/components/heinzel.ts` draws them."""


def speaker_of(found: CalendarSpeaker | None) -> Speaker | None:
    """The countdown's speaker for the Heinzel that keeps the calendar; None keeps the generic one."""
    if found is None:
        return None
    return Speaker(name=found.name, hat=HATS.get(found.hat or "", HATS["red"]), session=found.session)


class Done(_Record):
    kind: DoneKind = Field(description="How the object ended.")
    at: int = Field(description="When, in epoch seconds.")


class Given(_Record):
    """An answer given here, which counts until a fresh read of its meeting's calendar speaks for itself."""

    answer: Literal["accepted", "tentative", "declined"]
    was: str | None = None  # what the calendar said before it; `UNKNOWN` when no fresh read told
    at: float = 0.0  # when, in epoch seconds
    sending: bool = False  # on its way to the calendar: it does not count yet, and holds back another
    before: "Given | None" = None  # while on its way: the one that counts until then, and again if it fails
    start: int = 0  # when the meeting was to start then, in epoch seconds; 0 when nobody knew

    @property
    def counts(self) -> "Given | None":
        """The answer that counts now."""
        return self.before if self.sending else self


UNKNOWN = "unknown"


class State(_Record):
    """What a person's actions left on the object `id`; a record for another object is ignored."""

    id: str
    rev: int = 0
    mode: Literal["free", "going"] | None = None  # set by `ended` before a next meeting, `gonext` and `onmyway`
    target: int | None = None
    muted: bool = False
    skip: bool = False
    told: bool = False
    done: Done | None = None
    since: int | None = None  # when you set out, in epoch seconds
    announced: bool = False  # the next meeting was told that you are coming
    to: str | None = None  # the next meeting these acts were about: its name without a time, "" for none
    to_start: int = 0  # and its start then, in epoch seconds
    pause: bool = False  # a short break until it is time to go
    travel: int | None = None  # minutes to the next meeting's address, as a device found them
    extended: int = 0  # how often the running meeting was made longer
    saved: Saved | None = None  # ended before its time
    focus: str | None = None  # the focus time started after it: the key of its end
    followed: int = 0  # when a stay-longer went to others, in epoch seconds
    way: Literal["slack", "mail", "none"] | None = None  # which way its message went, once that is known
    other: bool = False  # joined the other meeting at the same time, the object's `also`


class Object(_Record):
    """The countdown object exactly as the read route serves it."""

    id: str = Field(description="A digest naming this boundary, never the provider's event id.")
    rev: int = Field(description="Raised by every action and calendar change.")
    mode: Mode = Field(
        description="The situation: free, in a meeting with or without a next one, or going to the next."
    )
    target: int = Field(description="What the clock counts to, in epoch seconds.")
    next_start: int | None = Field(description="When the next meeting starts, in epoch seconds.")
    current: Current | None = Field(description="The running meeting, if any.")
    next: Next | None = Field(description="The next meeting, if any.")
    speaker: Speaker = Field(description="Who speaks the lines.")
    told: bool = Field(description="Whether others were told of a new time.")
    muted: bool = Field(description="Whether sounds are off for this object.")
    skip: bool = Field(description="Whether this object shows no window and makes no sound.")
    quiet: bool = Field(
        description="Whether nobody waits: an unanswered invitation or a block of one's own. Small, without sound."
    )
    done: Done | None = Field(description="How it ended; null while it counts.")
    can: list[Act] = Field(
        description="The actions a request may name now. An app that knows `choices` draws those instead."
    )
    level: Level | None = Field(
        default=None,
        description="How loud the display is: full, soft (you said maybe: never the middle, one soft step at the "
        "start) or silent (not answered, or your own block).",
    )
    answer: Literal["accepted", "tentative", "pending"] | None = Field(
        default=None, description="Your answer to the next meeting; null for your own or when unknown."
    )
    organizer: str | None = Field(default=None, description="Who asks, while the invitation is unanswered.")
    choices: list[Choice] = Field(
        default_factory=list[Choice],
        description="The row to draw, in order: hz decides which acts, their order and the one filled button.",
    )
    also: Also | None = Field(
        default=None,
        description="Another meeting at the same time, or an unanswered invitation after the running meeting.",
    )
    follows: bool = Field(
        default=False,
        description="Whether a meeting comes after this one with a gap before it. `mode` is then meet-none, which an "
        "app from before the gap shows without calling anybody late; an app that knows this field reads meet-follow.",
    )
    level_after: Level | None = Field(
        default=None, description="How loud the display is once the running meeting is over; null when it is the same."
    )
    ended_at: int | None = Field(
        default=None,
        description="Between two meetings: when the one before ended by itself, in epoch seconds, so that its last "
        "step is still said when the push comes a moment late.",
    )
    after: After | None = Field(
        default=None, description="What follows the running or just ended meeting when no meeting comes right after it."
    )
    prices: list[Price] = Field(
        default_factory=list[Price], description="What each stay-longer costs, shown before it is chosen."
    )
    extended: int = Field(default=0, description="How often this meeting was made longer already.")
    go_at: int | None = Field(
        default=None,
        description="When to set out for the next meeting, in epoch seconds: 2 minutes before a call, 5 before a "
        "room, the way there plus 5 before an address.",
    )
    pause: bool = Field(
        default=False,
        description="Whether you take a short break: silent until `go_at`. `level` is the one from then on, so that "
        "an app plans the steps of the next start.",
    )
    followed: str | None = Field(
        default=None,
        description="For a minute after a stay-longer: what went to whom, which way, and what moved.",
    )
    nudge: bool = Field(
        default=False,
        description="A block of your own that begins while a meeting runs: one soft line at its start, for all that "
        "`level` is silent.",
    )
    saved: Saved | None = Field(default=None, description="That you ended the meeting early; for half a minute.")
    either: list[Choice] | None = Field(
        default=None,
        description="Set while more than one accepted meeting starts then and you have not chosen: the row to draw "
        "under the read's `overlap`, which names them all, each with its own acts. `choices` then still concerns the "
        "first of them, for an app from before the choice.",
    )
    runs_until: int | None = Field(
        default=None,
        description="While the next meeting starts before the running one ends: the running one's own end, in epoch "
        "seconds. `target` is then when to leave.",
    )
    then: Chain | None = Field(default=None, description="What follows the next meeting without a break.")
    away: bool = Field(default=False, description="Whether you are out of office when the next meeting is on.")

    @property
    def situation(self) -> Mode:
        """The mode as it is, whatever an older app is told."""
        return "meet-follow" if self.follows else self.mode


class Unread(_Record):
    """That a calendar can't be read now: its meetings are shown as they were known, and new ones are not seen."""

    since: int | None = Field(description="When it was last read, in epoch seconds; null when it never was.")
    every: bool = Field(default=True, description="Whether no calendar can be read, or only one of several.")


class Blind(_Record):
    """One calendar that can't be read now."""

    id: str = Field(description="A digest that names it.")
    title: str = Field(default="", description="Its name; empty when not even the list of calendars can be read.")
    since: int | None = Field(default=None, description="When it was last read, in epoch seconds; null: never.")


class AttentionRead(BaseModel):
    """What the countdown's read route serves."""

    v: Literal[1] = Field(default=1, description="The body's version.")
    object: Object | None = Field(default=None, description="The countdown now; null if there is none.")
    running: Running | None = Field(
        default=None, description="The meeting running now, the one that ends first; null between meetings."
    )
    coming: Running | None = Field(
        default=None, description="The meeting that starts next within the read window; null if none does."
    )
    asked: Asked | None = Field(
        default=None,
        description="A meeting you have not answered or said maybe to, starting no later than `coming`; null if none.",
    )
    invitation: Card | None = Field(
        default=None, description="Invitations to show now, small and silent; never while a countdown is shown."
    )
    hide_titles: bool = Field(
        default=False,
        description="Whether the Mac's pop-up shows no titles, places or people, by the person's setting.",
    )
    unread: Unread | None = Field(
        default=None, description="Since when a calendar can't be read: a screen with nothing to show says so."
    )
    overlap: Overlap | None = Field(
        default=None, description="Accepted meetings that overlap: the group to choose from next, chosen or not."
    )
    long_run: LongRun | None = Field(
        default=None, description="Before the day's first meeting: two hours or more of meetings without a break."
    )
    notice: Changed | None = Field(default=None, description="That the meeting shown moved or was cancelled.")


class CountdownAlert(_Record):
    """One step's alert as a push: the line and sound the iPhone's own scheduled notification has."""

    object: str = Field(description="The countdown object it belongs to.")
    offset: int = Field(description="Minutes from the target.")
    due: int = Field(description="When it alerts, in epoch seconds.")
    title: str = Field(description="Who speaks the line.")
    body: str = Field(description="The line.")
    sound: Literal["standard", "tap"] = Field(description="A sound, or `tap`: the phone only vibrates.")
    urgent: bool = Field(
        default=False,
        description="The last minute before a meeting that nobody reacted to: it may break through a Focus.",
    )


class AttentionAnswer(BaseModel):
    """The HTTP status and body that answer one action."""

    status: int = Field(description="The HTTP status.")
    body: dict[str, JsonValue] = Field(description="The JSON body.")


class CalendarEvents(BaseModel):
    """The events around now from the connected calendar; `provider` is None while none is connected."""

    provider: str | None = Field(default=None, description="The calendar adapter read; null while none is connected.")
    me: str = Field(default="", description="Your own address, to tell whether you are required or optional.")
    events: list[Event] = Field(default_factory=list[Event], description="The events around now.")
    at: datetime | None = Field(default=None, description="When reading began; null when nobody knows.")
    until: datetime | None = Field(default=None, description="How far ahead it was read; null when nobody knows.")
    complete: bool = Field(
        default=True,
        description="Whether every selected calendar is in it: read now, or its last good read where it failed.",
    )
    kept: frozenset[str] = Field(
        default=frozenset(), description="Ids of the events a failing calendar held before: shown, never evidence."
    )
    old: frozenset[str] = Field(
        default=frozenset(), description="Those of them last read so long ago that nothing is sent or moved by them."
    )
    unread: Unread | None = Field(default=None, description="Since when a calendar can't be read; null while all can.")
    blind: list[Blind] = Field(default_factory=list[Blind], description="The calendars that can't be read now.")
    home: str | None = Field(
        default=None,
        description="Your IANA time zone, whose city places a meeting's room on a day without a working "
        "location; null when not set.",
    )

"""What a person may do about a meeting coming up, in which order, and which act is the filled button.

The one place that decides it: hz serves the row with the countdown object and with the meeting cards, and the Mac
pop-up, the menu bar, the web cards, the iPhone app, its Live Activity and its notifications only draw it. Two
questions decide: is the person in a meeting, and is there a next one. An act never goes missing because of who
organises, whether the invitation is answered or how its location is written; only a write no adapter serves (telling
someone, answering an invitation) leaves its act out.

A choice carries a `word`, the key of its text in each client's message file, never the text itself.
"""

from typing import Literal

from pydantic import ConfigDict, Field

from heinzel.services.core._meeting_place import is_somewhere, street_address
from heinzel.spec._calendar import Event
from heinzel.spec._model import BaseModel

Mode = Literal["free", "meet-none", "meet-follow", "going"]
Act = Literal[
    "join",
    "late",
    "decline",
    "ended",
    "gonext",
    "extend",
    "mute",
    "skip",
    "onmyway",
    "arrived",
    "back",
    "tell",
    "accept",
    "tentative",
    "break",
    "focus",
    "travel",
    "choose",
    "stay",
    "leave",
]
Level = Literal["full", "soft", "silent"]
"""How loud the display is: `full` grows, wiggles, moves to the middle and sounds; `soft` (you said maybe) grows at the
top with one soft step at the start; `silent` (not answered, or a block of your own) stays small without a sound."""

Word = Literal[
    "join",
    "no_link",
    "onmyway",
    "start",
    "late",
    "stay",
    "extend",
    "ended",
    "decline",
    "mute",
    "hide",
    "directions",
    "arrived",
    "tell",
    "back",
    "accept",
    "maybe",
    "decline_invitation",
    "accept_join",
    "accept_onmyway",
    "break",
    "break_late",
    "focus",
    "choose",
    "choose_instead",
    "stay_here",
    "rejoin",
    "join_still",
    "join_late",
    "leave",
]


class Choice(BaseModel):
    """One act of the row."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    act: Act | Literal["directions"] = Field(
        description="What it does; `directions` is the client's own: it opens the way to the next meeting's address."
    )
    word: Word = Field(description="The key of its text in the client's message file.")
    more: bool = Field(default=False, description="Whether it is behind the More button.")
    primary: bool = Field(default=False, description="Whether it is the one filled button.")
    enabled: bool = Field(default=True, description="False for a quiet note in the act's place (no video link).")
    tells: bool = Field(
        default=False, description="Whether it first shows what someone would be told, and sends it after approval."
    )
    accept: bool = Field(
        default=False, description="Whether it also accepts the invitation; the request then says `accept`."
    )


class Can(BaseModel):
    """What the connected adapters could carry out for the next meeting."""

    model_config = ConfigDict(frozen=True)

    tell: bool = Field(default=True, description="Someone of the next meeting can be written to.")
    ask: bool = Field(default=True, description="A stay-longer is told to the next meeting's organiser.")
    follow: bool = Field(
        default=False, description="A stay-longer tells someone on chat, or moves a meeting for its guests."
    )
    answer: bool = Field(default=True, description="The invitation can be answered through the calendar.")


def level(upcoming: Event | None, *, others: bool, running: bool) -> Level:
    """How loud a countdown to `upcoming` is; `running` while the meeting before it still counts, which stays loud."""
    if upcoming is not None and upcoming.response == "tentative":
        return "soft"
    if running or upcoming is None:
        return "full"
    return "silent" if upcoming.response == "pending" or not others else "full"


class Way(BaseModel):
    """What decides the row besides the situation and the answer."""

    model_config = ConfigDict(frozen=True)

    link: bool = False  # the next meeting has a video link
    others: bool = False  # someone besides the person takes part in it
    announced: bool = False  # they were told already that the person is coming
    after: str | None = None  # what follows the running meeting when no meeting does: `After.kind`
    time_left: bool = False  # a break fits before it is time to go
    overlaps: bool = False  # the next meeting starts before the running one ends
    either: bool = False  # two start then and nobody chose: each has its own Join
    away: bool = False  # the person is out of office then


_ABOUT_ONE = frozenset({"join", "onmyway", "late", "decline", "break", "stay"})
"""The acts that concern one next meeting."""


def choices(mode: Mode, upcoming: Event | None, way: Way, can: Can | None = None) -> list[Choice]:
    """The row for one situation: first what is one click away, then what is behind More.

    At most four stand in sight. In a running meeting ending it is the easiest click, going to the next one included,
    and making it longer is never filled.
    """
    can = can or Can()
    if upcoming is not None and upcoming.response == "pending":
        can = can.model_copy(update={"tell": False})  # whoever sent an unanswered invitation gets no message
    if mode == "meet-none" or upcoming is None:
        return _nothing_next(way, can)
    if mode == "going":
        return _going(upcoming, link=way.link, others=way.others, can=can, announced=way.announced)
    if upcoming.response == "pending":
        return _unanswered(link=way.link, can=can)
    row = _coming(mode, upcoming, way, can)
    if way.either:
        # Ending the running meeting stays the easiest click, also while hz asks which one comes next.
        rest = [choice for choice in row if choice.act not in _ABOUT_ONE]
        ending = [choice.model_copy(update={"more": False}) for choice in rest if choice.act == "ended"]
        return [*ending, *(choice for choice in rest if choice.act != "ended")]
    return _declining_first(row) if way.away else row


def _nothing_next(way: Way, can: Can) -> list[Choice]:
    first = {
        "focus": [Choice(act="focus", word="focus", primary=True)],
        "back": [Choice(act="join", word="rejoin", primary=True)],
    }.get(way.after or "", [])
    return [
        *first,
        Choice(act="ended", word="ended", primary=not first),
        *([Choice(act="join", word="join_still")] if way.after == "still" else []),
        Choice(act="extend", word="extend", tells=can.follow),
        *_hiding(sounds=True),
    ]


def _declining_first(row: list[Choice]) -> list[Choice]:
    """Out of office: declining stands first, and a break is behind More."""
    decline = [choice.model_copy(update={"more": False}) for choice in row if choice.act == "decline"]
    rest = [
        choice.model_copy(update={"more": choice.more or (bool(decline) and choice.act == "break")})
        for choice in row
        if choice.act != "decline"
    ]
    return [*decline, *rest]


def _coming(mode: Mode, upcoming: Event, way: Way, can: Can) -> list[Choice]:
    link, others, time_left = way.link, way.others, way.time_left
    somewhere = is_somewhere(upcoming)
    late = [Choice(act="late", word="late", tells=True)] if others and can.tell else []
    decline = [Choice(act="decline", word="decline", more=True, tells=True)] if others and can.answer else []
    maybe = upcoming.response == "tentative" and can.answer
    row = [
        _join(link=link, primary=not somewhere),
        Choice(
            act="onmyway",
            word="onmyway" if others or somewhere else "start",
            primary=somewhere or not link,
        ),
    ]
    if maybe:
        row += [
            Choice(act="accept", word="accept"),
            Choice(act="decline", word="decline_invitation", tells=True),
        ]
        late, decline = _behind(late), []
    if mode == "meet-follow":
        # Going, or a break before it, ends the running meeting; staying longer comes last.
        row += [
            *([Choice(act="break", word="break", more=maybe)] if time_left else []),
            *([Choice(act="stay", word="stay_here", more=maybe)] if way.overlaps else []),
            Choice(act="extend", word="stay", tells=(others and can.ask) or can.follow, more=maybe or way.overlaps),
            *_behind(late),
            *([] if time_left or not late else [Choice(act="late", word="break_late", more=True, tells=True)]),
            Choice(act="ended", word="ended", more=True),
        ]
    else:
        row += late
    return [*row, *decline, *_hiding(sounds=mode == "meet-follow" or (others and not maybe))]


def _behind(row: list[Choice]) -> list[Choice]:
    return [choice.model_copy(update={"more": True}) for choice in row]


def _unanswered(*, link: bool, can: Can) -> list[Choice]:
    """Answer first; Join and On my way behind it say that they accept too, and do so where the calendar can."""
    going = [
        *(
            [Choice(act="join", word="accept_join" if can.answer else "join", accept=can.answer, more=can.answer)]
            if link
            else []
        ),
        Choice(
            act="onmyway",
            word="accept_onmyway" if can.answer else "onmyway",
            accept=can.answer,
            more=can.answer,
            primary=not can.answer,
        ),
    ]
    if not can.answer:
        return [*going, *_hiding(sounds=False)]
    return [
        Choice(act="accept", word="accept", primary=True),
        Choice(act="tentative", word="maybe"),
        Choice(act="decline", word="decline_invitation", tells=True),
        *going,
        *_hiding(sounds=False),
    ]


def _going(upcoming: Event, *, link: bool, others: bool, can: Can, announced: bool) -> list[Choice]:
    address = street_address(upcoming.location) is not None
    joins = link and not is_somewhere(upcoming)
    return [
        _join(link=link, primary=joins),
        *([Choice(act="directions", word="directions", primary=not joins)] if address else []),
        *([Choice(act="late", word="late", tells=True)] if others and can.tell else []),
        Choice(act="arrived", word="arrived", primary=not joins and not address),
        *([Choice(act="tell", word="tell", more=True, tells=True)] if others and can.tell and not announced else []),
        Choice(act="back", word="back", more=True),
        *_hiding(sounds=False),
    ]


def _join(*, link: bool, primary: bool) -> Choice:
    if link:
        return Choice(act="join", word="join", primary=primary)
    return Choice(act="join", word="no_link", enabled=False)


def _hiding(*, sounds: bool) -> list[Choice]:
    """Mute only where something would sound."""
    return [
        *([Choice(act="mute", word="mute", more=True)] if sounds else []),
        Choice(act="skip", word="hide", more=True),
    ]


def permitted(row: list[Choice]) -> list[Act]:
    """The acts a request may name now, the row's first; also what an app from before the row draws its buttons from.

    Such an app shows `gonext` where a stay-longer is told to the next meeting, and mutes whatever it shows.
    """
    named: list[Act] = [choice.act for choice in row if choice.enabled and choice.act != "directions"]
    if any(choice.act == "extend" and choice.tells for choice in row):
        named.append("gonext")
    return [*(act for act in dict.fromkeys(named) if act not in {"mute", "skip"}), "mute", "skip"]

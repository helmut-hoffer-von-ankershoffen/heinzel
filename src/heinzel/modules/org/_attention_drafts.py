"""Drafts of the meeting countdown: what `late`, `tell`, `decline` and a stay-longer would tell, shown first.

An act that tells someone only keeps a draft beside the object's state and answers it; nothing is sent and the
calendar is not written. The person sees the exact text and approves that draft by its id, signed by their paired
device (ADR 0181) at the same revision. Only then does hz send the message or decline the invitation, through the
connected mail or calendar adapter's own write mode: an act whose write isn't served is not offered. The draft is taken
out of the store before the effect, so a retry or a second device never sends it twice; a failed effect puts it back
and the answer says so. The answer says `sent` or `declined` only when the adapter confirmed it.
"""

import hashlib
import json
import math
import secrets
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Literal, Protocol

from pydantic import ConfigDict, Field, JsonValue

from heinzel import Event
from heinzel.services.core._attention import Object
from heinzel.services.core._attention_choices import Act, Can
from heinzel.spec._model import BaseModel
from heinzel.spec._text import clean_text

Effect = Literal["message", "decline", "answer"]
NAME_LIMIT = 40
MAX_GUESTS = 100
"""Most guests one message goes to: what one mail may carry."""


class Writes(BaseModel):
    """Which writes the connected adapters serve now."""

    model_config = ConfigDict(frozen=True)
    mail: bool = False
    calendar: bool = False
    notify: bool = False
    """The switch "tell the next meeting" (ADR 0185) is on, and move: "move your own meetings"."""
    move: bool = False


class Draft(BaseModel):
    """One draft waiting for the person's approval; the exact terms that are sent."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    id: str = Field(pattern=r"^d-[0-9a-f]{12}$")
    act: Literal["late", "decline", "extend", "onmyway", "tell", "accept", "tentative"]
    minutes: int | None = None
    rev: int = Field(description="The object's revision the draft was made at; approving needs the same.")
    effect: Effect
    event: str = Field(description="The provider's id of the meeting concerned; never served.")
    address: str | None = Field(default=None, description="The organiser's address for a message; never served.")
    guests: list[str] = Field(
        default_factory=list[str],
        exclude=True,
        description="The guests' addresses, when you organise it yourself: read from the calendar when the message "
        "goes out, never served and never written down.",
    )
    who: str = Field(default="", description="A digest of those addresses: whom the person saw it go to.")
    to: str = Field(default="organiser", description="Who the preview names: a display name, never an address.")
    subject: str = ""
    text: str
    mail: bool = Field(default=True, description="Whether `text` is sent as a message; else `also` is all it does.")
    also: str = Field(default="", description="What else a stay-longer does for others, in words, shown with it.")
    until: int = Field(
        default=0,
        description="The time it promises, in epoch seconds, as it was shown: a stay-longer's new end, or when a late "
        "person joins.",
    )
    gap: str = Field(default="", description="Which calendars can't be read, in words, shown with it.")
    without: list[str] = Field(
        default_factory=list[str], description="Those calendars, by digest: known to be missing. Never served."
    )
    left: list[str] = Field(
        default_factory=list[str],
        description="Ids of meetings a stay-longer leaves alone, since their calendar can't be read. Never served.",
    )
    key: str = Field(
        default="",
        description="A digest of all it does: to whom, the text, the times and what moves. Never served; an approval "
        "holds only for the same one.",
    )

    @property
    def addresses(self) -> list[str]:
        """Everyone the message goes to."""
        return [self.address] if self.address else self.guests

    def shown(self) -> dict[str, JsonValue]:
        """What the client shows before the person approves."""
        text = "\n\n".join(part for part in (self.text if self.mail else "", self.also, self.gap) if part)
        return {"id": self.id, "to": self.to, "subject": self.subject, "text": text, "effect": self.effect}


def _organiser(event: Event) -> str | None:
    """The address to tell, if someone other than the person organises `event`."""
    if event.organized_by_user or event.organizer is None:
        return None
    return event.organizer.email or None


def _guests(event: Event) -> list[str]:
    """The guests to tell of a meeting the person organises: not the person, nobody who declined; none when unsure."""
    me = (event.organizer.email if event.organizer else None) or ""
    if not event.organized_by_user or not me:
        return []
    found = {
        guest.email.casefold(): guest.email for guest in event.attendees if guest.email and guest.response != "declined"
    }
    found.pop(me.casefold(), None)
    return list(found.values()) if len(found) <= MAX_GUESTS else []


def _digest(addresses: list[str]) -> str:
    return (
        hashlib.sha256("\0".join(sorted(map(str.casefold, addresses))).encode()).hexdigest()[:16] if addresses else ""
    )


def addressed(draft: Draft, event: Event | None) -> Draft | None:
    """The approved draft with its guests' addresses; None when they are no longer the ones the person saw."""
    if not draft.who:
        return draft
    guests = [] if event is None or event.id != draft.event else _guests(event)
    return draft.model_copy(update={"guests": guests}) if _digest(guests) == draft.who else None


def _bound(draft: Draft, event: Event | None, does: Sequence[str] = ()) -> Draft:
    """`draft` with the digest of what it does. Its `to` and `also` are words for people and are not in it."""
    about: list[str | int] = []
    if event is not None and draft.mail:  # which meeting, when it is, and who organises it
        times = [int(at.timestamp()) for at in (event.start, event.end)]
        about = [event.id, *times, (_organiser(event) or "").casefold()]
    parts = [draft.act, draft.effect, draft.mail, draft.until, draft.who, draft.subject, draft.text]
    whole = json.dumps([*parts, about, *does], ensure_ascii=False)
    return draft.model_copy(update={"key": hashlib.sha256(whole.encode()).hexdigest()[:32]})


def _addressee(event: Event) -> str:
    """Who gets a message, in words: the guests of one's own meeting by number, else the organiser."""
    if (guests := len(_guests(event))) > 0:
        return f"{guests} guest{'' if guests == 1 else 's'}"
    return _named_organiser(event)


def _named_organiser(event: Event) -> str:
    """The organiser as the preview names them: their display name, cleaned and cut, and never an address.

    The name is the inviter's own word: one that holds an address could pass for the recipient, so it is not shown.
    """
    name = " ".join(clean_text((event.organizer.name if event.organizer else None) or "").split())[:NAME_LIMIT].strip()
    return f"{name} (organiser)" if name and "@" not in name else "organiser"


LONGEST = 15 * 60
"""The longest stay-longer, in seconds."""


def able(item: Object, event: Event | None, writes: Writes, now: datetime, *, follow: bool = False) -> Can:
    """What the connected adapters could carry out for `event`, the meeting after `item`'s boundary.

    A stay-longer is told only to a meeting it can make the person late for and that has not begun; `follow` says
    whether it does anything else for others.
    """
    if event is None:
        return Can(tell=False, ask=False, answer=False, follow=follow)
    asks = now < event.start and item.target + LONGEST > event.start.timestamp()
    found = reach(event, writes)
    return found.model_copy(update={"ask": found.ask and asks, "follow": follow})


def reach(event: Event, writes: Writes) -> Can:
    """What the connected adapters could carry out for `event`, whatever runs before it."""
    outside = _organiser(event) is not None
    return Can(
        tell=writes.mail and (outside or bool(_guests(event))),
        ask=writes.mail and outside,
        answer=writes.calendar and event.response is not None and not event.organized_by_user,
    )


def needs_draft(act: str, item: Object) -> bool:
    """Whether `act` on `item` first shows what someone would be told."""
    return any(choice.act == act and choice.tells for choice in item.choices)


def arrival(act: str, minutes: int | None, item: Object, now: datetime) -> int:
    """When the person joins the next meeting, in epoch seconds, once `minutes` are added.

    Late counts from that meeting's start, or from the time already told; a stay-longer from the running one's end.
    """
    since = item.target
    if act == "late" and not item.told and item.next_start is not None:
        since = item.next_start
    return max(since, int(now.timestamp())) + (minutes or 0) * 60


def _delay(until: int, event: Event) -> int:
    """Whole minutes after `event` starts at which the person joins when they do so at `until`; never negative."""
    return max(0, math.ceil((until - event.start.timestamp()) / 60))


def answering(act: Literal["accept", "tentative"], item: Object, event: Event) -> Draft:
    """The invitation's answer, carried out at once: the person's click on Accept or Maybe is its confirmation."""
    return Draft(
        id=f"d-{secrets.token_hex(6)}", act=act, rev=item.rev, effect="answer", event=event.id, text=RESPONSES[act]
    )


RESPONSES: dict[Act, Literal["accepted", "tentative"]] = {"accept": "accepted", "tentative": "tentative"}
"""The calendar's word for each answer."""


class Does(Protocol):
    """What a stay-longer to an epoch second does for others beside the mail, in words (`_extend_preview.Longer`)."""

    @property
    def writes(self) -> Writes: ...
    def says(self, seconds: int, now: datetime) -> str: ...
    def binds(self, seconds: int, now: datetime) -> list[str]: ...
    def leaves(self, event: Event) -> bool: ...
    def gaps(self, seconds: int, now: datetime) -> dict[str, object]: ...


def _at(seconds: int) -> datetime:
    return datetime.fromtimestamp(seconds, UTC)


def longer(  # noqa: PLR0913, PLR0917 - how long, what it is about and what it does
    minutes: int, item: Object, event: Event | None, now: datetime, does: Does, until: int = 0
) -> Draft:
    """The draft of a stay-longer: the mail to the next meeting, if it makes one late, and what else it does.

    `until` is the new end an earlier draft named; without it, `minutes` from now on. A next meeting whose calendar
    can't be read hears nothing.
    """
    until = until or arrival("extend", minutes, item, now)
    also = does.says(until, now)
    base = {"act": "extend", "minutes": minutes, "rev": item.rev, "until": until, "also": also, **does.gaps(until, now)}
    if (
        event is not None
        and not does.leaves(event)
        and does.writes.mail
        and not does.writes.notify
        and _organiser(event) is not None
        and now < event.start < _at(until)
    ):
        mail = compose("extend", minutes, item, event, now, until).model_copy(update=base)
        return _bound(mail, event, does.binds(until, now))
    draft = Draft.model_validate(
        {
            **base,
            "id": f"d-{secrets.token_hex(6)}",
            "effect": "message",
            "event": "" if event is None else event.id,
            "to": "others",
            "text": "",
            "mail": False,
            "also": also or "Nobody is told, and nothing moves.",
        }
    )
    return _bound(draft, event, does.binds(until, now))


def compose(  # noqa: PLR0913, PLR0917 - the act, what it is about and the time it promised
    act: str, minutes: int | None, item: Object, event: Event, now: datetime, until: int = 0
) -> Draft:
    """The draft for `act` concerning `event`, the meeting after `item`'s boundary, as it reads at `now`.

    A message names the whole delay after the meeting's start, not the minutes just added: time already gone and a
    delay told before count too. `until` is when an earlier draft said the person joins: reading a preview for a minute
    changes nothing it says.
    """
    title = item.next.title if item.next else event.title
    until = until or arrival(act, minutes, item, now)
    delay = _delay(until, event)
    terms: dict[str, object]
    if act == "decline":
        # Read after "To organiser": what they get, and that it is the calendar's answer only.
        terms = {
            "effect": "decline",
            "text": f'Your answer "declined" to {title}, through the calendar. No message is sent.',
        }
    elif act == "tell":
        terms = {"effect": "message", "subject": f"On my way: {title}", "text": f"I'm on my way to {title}."}
    elif act == "late":
        terms = {
            "effect": "message",
            "subject": f"Running {delay} min late: {title}",
            "text": f"I'm running {delay} min late for {title}. Please start without me.",
        }
    else:
        joining = f"about {delay} min late" if delay else "at the last minute"
        terms = {
            "effect": "message",
            "subject": f"Joining {joining.removeprefix('about ')}: {title}",
            # Never the running meeting's title: who gets this need not know of it.
            "text": f"I'll join {title} {joining}.",
        }
    message = terms["effect"] == "message"
    draft = Draft.model_validate(
        {
            **terms,
            "until": until if act == "late" else 0,
            "id": f"d-{secrets.token_hex(6)}",
            "act": act,
            "minutes": minutes,
            "rev": item.rev,
            "event": event.id,
            "to": _addressee(event) if message else _named_organiser(event),
            "address": _organiser(event) if message else None,
            "who": _digest(_guests(event)) if message else "",
        }
    )
    return _bound(draft, event)

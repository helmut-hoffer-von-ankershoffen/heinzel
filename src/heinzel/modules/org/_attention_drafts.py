"""Drafts of the meeting countdown: what `late`, `tell`, `decline` and a stay-longer would tell, shown first.

An act that tells someone only keeps a draft beside the object's state and answers it; nothing is sent and the
calendar is not written. The person sees the exact text and approves that draft by its id, signed by their paired
device (ADR 0181) at the same revision. Only then does hz send the message or decline the invitation, through the
connected mail or calendar adapter's own write mode: an act whose write isn't served is not offered. The draft is taken
out of the store before the effect, so a retry or a second device never sends it twice; a failed effect puts it back
and the answer says so. The answer says `sent` or `declined` only when the adapter confirmed it.
"""

import hashlib
import math
import secrets
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, JsonValue

from heinzel import Event
from heinzel.services.core._attention import Object
from heinzel.services.core._attention_choices import Act, Can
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

    @property
    def addresses(self) -> list[str]:
        """Everyone the message goes to."""
        return [self.address] if self.address else self.guests

    def shown(self) -> dict[str, JsonValue]:
        """What the client shows before the person approves."""
        return {"id": self.id, "to": self.to, "subject": self.subject, "text": self.text, "effect": self.effect}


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


LONGEST = 10 * 60
"""The longest stay-longer, in seconds."""


def able(item: Object, event: Event | None, writes: Writes) -> Can:
    """What the connected adapters could carry out for `event`, the meeting after `item`'s boundary.

    A stay-longer that always ends before the next meeting starts is told to nobody.
    """
    if event is None:
        return Can(tell=False, ask=False, answer=False)
    outside = _organiser(event) is not None
    return Can(
        tell=writes.mail and (outside or bool(_guests(event))),
        ask=writes.mail and outside and item.target + LONGEST > event.start.timestamp(),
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


def _delay(act: str, minutes: int | None, item: Object, event: Event, now: datetime) -> int:
    """Whole minutes after `event` starts at which the person joins once `minutes` are added; never negative."""
    return max(0, math.ceil((arrival(act, minutes, item, now) - event.start.timestamp()) / 60))


def answering(act: Literal["accept", "tentative"], item: Object, event: Event) -> Draft:
    """The invitation's answer, carried out at once: the person's click on Accept or Maybe is its confirmation."""
    return Draft(
        id=f"d-{secrets.token_hex(6)}", act=act, rev=item.rev, effect="answer", event=event.id, text=RESPONSES[act]
    )


RESPONSES: dict[Act, Literal["accepted", "tentative"]] = {"accept": "accepted", "tentative": "tentative"}
"""The calendar's word for each answer."""


def compose(act: str, minutes: int | None, item: Object, event: Event, now: datetime) -> Draft:
    """The draft for `act` concerning `event`, the meeting after `item`'s boundary, as it reads at `now`.

    A message names the whole delay after the meeting's start, not the minutes just added: time already gone and a
    delay told before count too.
    """
    title = item.next.title if item.next else event.title
    delay = _delay(act, minutes, item, event, now)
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
        running = item.current.title if item.current else "My meeting"
        joining = f"about {delay} min late" if delay else "at the last minute"
        terms = {
            "effect": "message",
            "subject": f"Joining {joining.removeprefix('about ')}: {title}",
            "text": f"{running} is running over. I'll join {title} {joining}.",
        }
    message = terms["effect"] == "message"
    return Draft.model_validate(
        {
            **terms,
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

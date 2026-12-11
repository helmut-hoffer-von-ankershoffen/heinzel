"""Drafts of the meeting countdown: what `late`, `onmyway`, `decline` and a stay-longer would tell, shown first.

An act that tells someone only keeps a draft beside the object's state and answers it; nothing is sent and the
calendar is not written. The person sees the exact text and approves that draft by its id, signed by their paired
device (ADR 0181) at the same revision. Only then does hz send the message or decline the invitation, through the
connected mail or calendar adapter's own write mode: an act whose write isn't served is not offered. The draft is taken
out of the store before the effect, so a retry or a second device never sends it twice; a failed effect puts it back
and the answer says so. The answer says `sent` or `declined` only when the adapter confirmed it.
"""

import math
import secrets
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, JsonValue

from heinzel import Event
from heinzel.services.core._attention import Object
from heinzel.spec._text import clean_text

Effect = Literal["message", "decline"]
NAME_LIMIT = 40


class Writes(BaseModel):
    """Which writes the connected adapters serve now."""

    model_config = ConfigDict(frozen=True)
    mail: bool = False
    calendar: bool = False


class Draft(BaseModel):
    """One draft waiting for the person's approval; the exact terms that are sent."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    id: str = Field(pattern=r"^d-[0-9a-f]{12}$")
    act: Literal["late", "decline", "extend", "onmyway"]
    minutes: int | None = None
    rev: int = Field(description="The object's revision the draft was made at; approving needs the same.")
    effect: Effect
    event: str = Field(description="The provider's id of the meeting concerned; never served.")
    address: str | None = Field(default=None, description="The organiser's address for a message; never served.")
    to: str = Field(default="organiser", description="Who the preview names: a display name, never an address.")
    subject: str = ""
    text: str

    def shown(self) -> dict[str, JsonValue]:
        """What the client shows before the person approves."""
        return {"id": self.id, "to": self.to, "subject": self.subject, "text": self.text, "effect": self.effect}


def _organiser(event: Event) -> str | None:
    """The address to tell, if someone other than the person organises `event`."""
    if event.organized_by_user or event.organizer is None:
        return None
    return event.organizer.email or None


def _addressee(event: Event) -> str:
    """The organiser as the preview names them: their display name, cleaned and cut, and never an address.

    The name is the inviter's own word: one that holds an address could pass for the recipient, so it is not shown.
    """
    name = " ".join(clean_text((event.organizer.name if event.organizer else None) or "").split())[:NAME_LIMIT].strip()
    return f"{name} (organiser)" if name and "@" not in name else "organiser"


def needs_draft(act: str, item: Object, event: Event | None = None, writes: Writes | None = None) -> bool:
    """Whether `act` on `item` tells someone; `extend` does exactly while a next meeting with others follows.

    `onmyway` tells the organiser exactly where mail can be written, someone else organises `event` and the invitation
    is answered (whoever sent an unanswered one gets no message); otherwise it only switches the countdown to going.
    """
    if act == "onmyway":
        return (
            writes is not None
            and writes.mail
            and event is not None
            and event.response != "pending"
            and _organiser(event) is not None
        )
    # The planner offers `gonext` exactly while a next meeting with someone to tell follows the current one.
    return act in {"late", "decline"} or (act == "extend" and "gonext" in item.can)


def offerable(act: str, item: Object, event: Event | None, writes: Writes) -> bool:
    """Whether a draft for `act` could be approved and carried out at all."""
    if not needs_draft(act, item, event, writes):
        return True
    if event is None:
        return False
    if act == "decline":
        return writes.calendar and event.response is not None and not event.organized_by_user
    return writes.mail and _organiser(event) is not None


def _delay(minutes: int | None, item: Object, event: Event, now: datetime) -> int:
    """Whole minutes after `event` starts at which the person joins once `minutes` are added; never negative."""
    arrival = max(item.target, int(now.timestamp())) + (minutes or 0) * 60
    return max(0, math.ceil((arrival - event.start.timestamp()) / 60))


def compose(act: str, minutes: int | None, item: Object, event: Event, now: datetime) -> Draft:
    """The draft for `act` concerning `event`, the meeting after `item`'s boundary, as it reads at `now`.

    A message names the whole delay after the meeting's start, not the minutes just added: time already gone and a
    delay told before count too.
    """
    title = item.next.title if item.next else event.title
    delay = _delay(minutes, item, event, now)
    terms: dict[str, object]
    if act == "decline":
        # Read after "To organiser": what they get, and that it is the calendar's answer only.
        terms = {
            "effect": "decline",
            "text": f'Your answer "declined" to {title}, through the calendar. No message is sent.',
        }
    elif act == "onmyway":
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
    return Draft.model_validate(
        {
            **terms,
            "id": f"d-{secrets.token_hex(6)}",
            "act": act,
            "minutes": minutes,
            "rev": item.rev,
            "event": event.id,
            "to": _addressee(event),
            "address": _organiser(event) if terms["effect"] == "message" else None,
        }
    )

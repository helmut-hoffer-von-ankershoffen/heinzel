"""What one act of the meeting countdown leaves on its state, once it was accepted or carried out."""

from datetime import datetime
from typing import Protocol

from heinzel.modules.org._attention_drafts import Draft, arrival
from heinzel.services.core._attention import CalendarEvents, Done, Known, Object, Saved, State, end_key, ending
from heinzel.services.core._meeting_events import people


class Request(Protocol):
    """The parts of a request an effect needs."""

    @property
    def act(self) -> str: ...
    @property
    def on(self) -> bool | None: ...
    @property
    def minutes(self) -> int | None: ...
    @property
    def other(self) -> bool | None: ...
    @property
    def until(self) -> int | None: ...


def applied(item: Object, state: State, request: Request, now: datetime) -> State:
    """The state after `request`, which `item` offers."""
    instant = int(now.timestamp())
    kept = state.target if state.told else None
    changes: dict[str, object]
    match request.act:
        case "mute":
            changes = {"muted": request.on}
        case "skip":
            changes = {"skip": request.on}
        case "onmyway" if any(choice.word == "start" for choice in item.choices):
            changes = {"done": Done(kind="joined", at=instant)}  # a block of one's own with nowhere to go: begun
        case "gonext" | "onmyway":  # nobody is told: the running meeting counts as ended, nothing presses any more
            changes = {"mode": "going", "target": kept, "since": instant}
        case "back":
            changes = {"mode": None, "since": None, "pause": False, "saved": None}
        case "ended" | "break" if item.mode == "meet-follow":
            # Ended after the next one began: on the way to it and still to join, not late for it or missed.
            began = item.next_start is not None and instant >= item.next_start
            pause = request.act == "break" and not began
            changes = {"mode": "going" if began else "free", "target": kept, "since": instant, "pause": pause}
        case "extend":
            target = request.until or max(item.target, instant) + (request.minutes or 0) * 60
            changes = {"target": target, "extended": state.extended + 1}
        case "join" | "arrived":
            changes = {"done": Done(kind="joined", at=instant), "other": request.other is True}
        case _:  # `ended` with nothing after it; `late` and `decline` only ever keep a draft
            changes = {"done": Done(kind="ended", at=instant)}
    return state.model_copy(update=changes)


ENDING = frozenset({"ended", "break", "join", "onmyway", "gonext", "focus"})
"""The acts that end the running meeting."""


def saved(found: CalendarEvents, item: Object, state: State, act: str, now: datetime) -> Saved | None:
    """What ending the running meeting now gives back: whole minutes before its planned end, to everyone in it."""
    if act not in ENDING or item.current is None or item.current.kind != "meeting":
        return state.saved
    current = ending(Known(found.events, found.provider or ""), now, item.id)
    minutes = 0 if current is None else int((current.end - now).total_seconds() // 60)
    if current is None or minutes < 1:
        return None
    return Saved(minutes=minutes, people=people(current) + 1, at=int(now.timestamp()))


def _focus_key(found: CalendarEvents, item: Object) -> str | None:
    """The end of the focus time that follows `item`, which starting it lets call once, softly."""
    start = None if item.after is None or item.after.kind != "focus" else item.after.start
    event = next((e for e in found.events if e.kind == "focus_time" and int(e.start.timestamp()) == start), None)
    return None if event is None else end_key(event, found.provider or "")


def acted(found: CalendarEvents, item: Object, state: State, request: Request, now: datetime) -> State:
    """The state after `request`, with what ending the running meeting early gave back and the focus time it started."""
    after = applied(item, state, request, now)
    if request.act == "focus":
        after = after.model_copy(update={"focus": _focus_key(found, item)})
    if request.act in ENDING:
        after = after.model_copy(update={"saved": saved(found, item, state, request.act, now)})
    return after


def approved(item: Object, state: State, draft: Draft, now: datetime) -> State:
    """The state once a draft was carried out: someone was told of a new time or that you come, or it is declined.

    An answer to the invitation is kept by meeting (`_attention_answers`), not with the object.
    """
    if draft.effect == "answer" or (draft.effect == "decline" and item.mode == "meet-follow"):
        return state  # the running meeting goes on, with what follows it now
    if draft.effect == "decline":
        return state.model_copy(update={"done": Done(kind="declined", at=int(now.timestamp()))})
    if draft.act in {"tell", "onmyway"}:
        return state.model_copy(update={"announced": True})
    longer = state.extended + (draft.act == "extend")
    target = draft.until or arrival(draft.act, draft.minutes, item, now)
    # "They expect you now" is true only where the next meeting itself was told.
    return state.model_copy(update={"target": target, "told": draft.mail or state.told, "extended": longer})

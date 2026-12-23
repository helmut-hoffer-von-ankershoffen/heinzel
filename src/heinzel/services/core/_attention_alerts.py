"""The countdown's steps as pushes: which steps of an object alert, with the line and sound the apps have for them."""

import math
from typing import Literal

from heinzel.services.core._attention import CountdownAlert, Object

ALERT_OFFSETS = (-5, -2, -1, 0, 2)
"""Minutes from the target at which a step alerts, as the apps schedule them."""
SHORT_TITLE = 40
"""A title as a line shows it."""
PRIVATE_TITLE = "Private meeting"
"""What a notification calls a meeting the calendar marks private: it stands on a locked screen."""


def alerts(item: Object) -> list[CountdownAlert]:
    """The alerting steps of `item`, as `AttentionNotifications.plan` and `AttentionPresentation` of the apps have them.

    None for a muted, skipped, quiet or finished object, or once you are going.
    A meeting's end says so softly 5 and 2 minutes before, so that it can end in time, and rings at zero; the end of a
    block of one's own, and the start of a meeting you said maybe to, are one soft step. A meeting that ends before the
    next one starts has no late step: nobody is late yet. A longer way has a step of its own when it is time to leave,
    and a break is silent until it is time to go.
    """
    if item.done is not None or item.skip or item.muted or item.situation not in {"free", "meet-none", "meet-follow"}:
        return []
    item = _veiled(item)
    return [*_over(item), *_own(item), *([] if item.quiet else _steps(item))]


def _veiled(item: Object) -> Object:
    """The countdown without the titles of private meetings."""
    hidden = {
        name: part.model_copy(update={"title": PRIVATE_TITLE})
        for name in ("current", "next", "also")
        if (part := getattr(item, name)) is not None and part.private
    }
    return item.model_copy(update=hidden) if hidden else item


def _own(item: Object) -> list[CountdownAlert]:
    """One soft line when a block of one's own begins while a meeting runs."""
    if item.nudge:
        title, start = (item.next.title if item.next else None), item.target
    elif item.also is not None and item.also.own:
        title, start = item.also.title, item.also.start
    else:
        return []
    body = f"{_short(title)} starts now."
    return [CountdownAlert(object=item.id, offset=0, due=start, title=item.speaker.name, body=body, sound="tap")]


def _over(item: Object) -> list[CountdownAlert]:
    """The end of the meeting before a gap: over when a push looks a moment later, and said all the same."""
    if item.ended_at is None:
        return []
    minutes = _minutes(max(1, math.ceil((item.target - item.ended_at) / 60)))
    body = f"Time is up. {_short(item.next.title if item.next else None)} in {minutes}."
    return [
        CountdownAlert(
            object=item.id, offset=0, due=item.ended_at, title=item.speaker.name, body=body, sound="standard"
        )
    ]


def _steps(item: Object) -> list[CountdownAlert]:
    offsets: tuple[int, ...] = ALERT_OFFSETS
    if item.level == "soft":
        offsets = (0,)
    elif item.situation == "meet-none":
        offsets = (-5, -2, 0)
    elif _gap(item):
        offsets = tuple(offset for offset in offsets if offset <= 0)
    elif item.situation == "free" and (way := leaving(item)) is not None:
        offsets = (way, *offsets)
    return [
        CountdownAlert(
            object=item.id,
            offset=offset,
            due=item.target + offset * 60,
            title=item.speaker.name,
            body=_spoken(item, offset),
            sound=_sound(item, offset),
            urgent=offset == -1 and not _gap(item),
        )
        for offset in offsets
        if not item.pause or item.go_at is None or item.target + offset * 60 >= item.go_at
    ]


def _minutes(count: int) -> str:
    return f"{count} minute{'' if count == 1 else 's'}"


def leaving(item: Object) -> int | None:
    """The step at which to leave for a meeting further away than the usual first step; None for a call or a room."""
    if item.go_at is None or item.next_start is None or item.told:
        return None
    way = (item.go_at - item.next_start) // 60
    return way if way < min(ALERT_OFFSETS) else None


def _sound(item: Object, offset: int) -> Literal["standard", "tap"]:
    """00:00 of a meeting that ends rings; the free 00:00 and the other follow-up steps tap as before."""
    if item.level == "soft":
        return "tap"
    if item.situation == "free":
        return "tap" if offset == 0 else "standard"
    return "standard" if offset == 0 else "tap"


def _gap(item: Object) -> int:
    """Whole minutes between the running meeting's end and the next start, rounded up; 0 when they touch."""
    if item.situation != "meet-follow" or item.next_start is None:
        return 0
    return max(0, math.ceil((item.next_start - item.target) / 60))


def _short(title: str | None) -> str:
    text = "(no title)" if title is None else title
    return text if len(text) <= SHORT_TITLE else text[: SHORT_TITLE - 1].strip() + "…"


def _following(item: Object) -> str:
    """The next meeting's title; both when two start then and nobody chose."""
    title = _short(item.next.title if item.next else None)
    return title if item.either is None or item.also is None else f"{title} or {_short(item.also.title)}"


def _leaving_early(offset: int, following: str, running: str) -> str:
    """The steps before the next meeting starts while the running one goes on: when to leave it."""
    return {
        -5: f"Leave in 5 minutes for {following}.",
        -2: f"2 minutes. Say goodbye, then {following}.",
        -1: f"One minute, then {following}.",
        0: f"{following} now. {running} is still on.",
        2: f"2 min late for {following}.",
    }[offset]


def _ending(item: Object, offset: int) -> str:
    if item.current is not None and item.current.kind == "focus":
        return "Focus time is over."
    return {-5: "5 minutes left. Decide, and who does what.", -2: "2 minutes. Wrap up."}.get(offset, "Time is up.")


def _before(item: Object, offset: int, title: str) -> str:
    if item.level == "soft":
        return f"{title} starts now. You said maybe."
    if offset == leaving(item):
        return f"Time to leave for {title}."
    return {
        -5: f"{title} in 5 minutes.",
        -2: f"2 minutes. Time to get up for {title}.",
        -1: f"One minute to {title}. They are waiting.",
        0: f"{title} now.",
        2: f"2 min late for {title}.",
    }[offset]


def _spoken(item: Object, offset: int) -> str:
    """The line of the free or follow-up countdown at an alerting step (`-offset` minutes left)."""
    if item.situation == "meet-none":
        return _ending(item, offset)
    if item.situation == "meet-follow" and item.level == "soft":
        return f"Time is up. {_short(item.next.title if item.next else None)} is next, you said maybe."
    current = _short(item.current.title if item.current else None)
    following_title = _following(item)
    if item.situation == "free":
        return _before(item, offset, following_title)
    if item.runs_until is not None and not item.told:
        return _leaving_early(offset, following_title, current)
    gap = _gap(item)
    up = f"{following_title} now. {current} is over time."
    if item.told:
        up = f"Time is up. They expect you in {following_title} now."
    if gap:
        up = f"Time is up. {following_title} in {_minutes(gap)}."
    return {
        -5: f"5 minutes left. Decide, and who does what. {following_title} is next.",
        -2: f"2 minutes. Wrap up, then {following_title}.",
        -1: f"One minute, then {following_title}.",
        0: up,
        2: f"2 min late for {following_title}.",
    }[offset]

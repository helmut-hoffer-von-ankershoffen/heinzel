"""The countdown's steps as pushes: which steps of an object alert, with the line and sound the apps have for them."""

import math
from typing import Literal

from heinzel.services.core._attention import CountdownAlert, Object

ALERT_OFFSETS = (-5, -2, -1, 0, 2)
"""Minutes from the target at which a step alerts, as the apps schedule them."""
SHORT_TITLE = 40
"""A title as a line shows it."""


def alerts(item: Object) -> list[CountdownAlert]:
    """The alerting steps of `item`, as `AttentionNotifications.plan` and `AttentionPresentation` of the apps have them.

    None for a muted, skipped, quiet or finished object, or once you are going.
    With nothing after the meeting only its end alerts; before a meeting you said maybe to, only its start, softly.
    A meeting that ends before the next one starts has no late step: nobody is late yet.
    """
    if item.done is not None or item.skip or item.muted or item.situation not in {"free", "meet-none", "meet-follow"}:
        return []
    return [*_over(item), *([] if item.quiet else _steps(item))]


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
    # Nothing after the meeting: only its end is worth a push.
    offsets: tuple[int, ...] = (0,) if item.situation == "meet-none" or item.level == "soft" else ALERT_OFFSETS
    if _gap(item):
        offsets = tuple(offset for offset in offsets if offset <= 0)
    return [
        CountdownAlert(
            object=item.id,
            offset=offset,
            due=item.target + offset * 60,
            title=item.speaker.name,
            body=_spoken(item, offset),
            sound=_sound(item, offset),
        )
        for offset in offsets
    ]


def _minutes(count: int) -> str:
    return f"{count} minute{'' if count == 1 else 's'}"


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


def _spoken(item: Object, offset: int) -> str:
    """The line of the free or follow-up countdown at an alerting step (`-offset` minutes left)."""
    if item.situation == "meet-none":
        return "Time is up."
    if item.situation == "meet-follow" and item.level == "soft":
        return f"Time is up. {_short(item.next.title if item.next else None)} is next, you said maybe."
    current = _short(item.current.title if item.current else None)
    following_title = _short(item.next.title if item.next else None)
    if item.situation == "free":
        if item.level == "soft":
            return f"{following_title} starts now. You said maybe."
        return {
            -5: f"{following_title} in 5 minutes.",
            -2: "2 minutes. Time to get up.",
            -1: "One minute. They are waiting.",
            0: "Now.",
            2: "2 min late.",
        }[offset]
    gap = _gap(item)
    up = "Time is up. They expect you now." if item.told else f"{following_title} now. {current} is over time."
    if gap:
        up = f"Time is up. {following_title} in {_minutes(gap)}."
    return {
        -5: f"5 minutes left here. {following_title} is next.",
        -2: f"2 minutes, then {following_title}.",
        -1: f"One minute, then {following_title}.",
        0: up,
        2: f"2 min late for {following_title}.",
    }[offset]

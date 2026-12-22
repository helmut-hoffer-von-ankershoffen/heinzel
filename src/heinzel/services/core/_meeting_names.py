"""Digests that name a meeting or one of its two moments, so that no provider id is ever served or stored."""

import hashlib
from datetime import UTC

from heinzel.spec._calendar import Event


def _digest(*parts: str) -> str:
    return hashlib.sha256("\0".join(parts).encode()).hexdigest()[:16]


def moment_key(event: Event, provider: str, kind: str) -> str:
    """The name of one meeting's `start` or `end`: another one once it moves."""
    return _digest(provider, event.id, event.start.astimezone(UTC).isoformat(), kind)


def start_key(event: Event, provider: str = "") -> str:
    """The name of one meeting's start, by which an answer given here finds it again."""
    return moment_key(event, provider, "start")


def end_key(event: Event, provider: str = "") -> str:
    """The name of one entry's end."""
    return moment_key(event, provider, "end")


def moment_anchor(event: Event, provider: str, kind: str) -> str:
    """The name of a meeting's `start` or `end` that a new time does not change."""
    return _digest(provider, event.id, kind)


def anchor_of(event: Event, provider: str = "") -> str:
    """The name of a meeting that a new time does not change."""
    return anchor_name(event.id, provider)


def anchor_name(event_id: str, provider: str = "") -> str:
    """`anchor_of` the meeting with this id."""
    return _digest(provider, event_id, "meeting")

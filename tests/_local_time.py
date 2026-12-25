"""A moment as hz says it to a person: on this machine's own clock, whatever zone the tests run in."""

from datetime import UTC, datetime


def local(utc: str) -> str:
    """`2026-12-22 19:48` in UTC, as hz writes it here: `2026-12-22 20:48 CET` in Berlin."""
    return f"{datetime.strptime(utc, '%Y-%m-%d %H:%M').replace(tzinfo=UTC).astimezone():%Y-%m-%d %H:%M %Z}"

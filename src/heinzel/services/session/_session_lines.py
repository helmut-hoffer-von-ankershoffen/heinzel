"""Verify a session's lines one after the other (ADR 0049).

A file of its own: a published hz that finishes its update on this version holds its own `_session_io` in memory, which
has no `follow`, while it loads what is new from here.
"""

import hashlib
from collections.abc import Generator
from typing import BinaryIO

from pydantic import ValidationError

from heinzel.spec._session import SessionEvent, SessionRead

MAX_LINE = 64 * 1024


def follow(handle: BinaryIO, result: SessionRead, after: tuple[int, str | None] = (0, None)) -> Generator[bytes]:
    """Verify the lines from where `handle` stands as those that come after `result`, and add their events to it.

    `after`: how many lines there are before the first event of `result`, and the hash of the last of them.

    Yields:
        Each line that is good, once its event stands in `result`.
    """
    before, previous = after
    previous = result.hashes[-1] if result.hashes else previous
    while line := handle.readline(MAX_LINE + 1):
        number = before + len(result.events) + 1
        if len(line) > MAX_LINE:
            result.problem = f"Session line {number} is oversized"
            break
        if not line.endswith(b"\n"):
            break
        try:
            event = SessionEvent.model_validate_json(line)
        except ValidationError:
            result.problem = f"Session line {number} is not a supported event envelope"
            break
        if event.seq != number or event.prev != previous:
            result.problem = f"Session chain is broken at line {number}"
            break
        previous = hashlib.sha256(line).hexdigest()
        result.events.append(event)
        result.hashes.append(previous)
        yield line

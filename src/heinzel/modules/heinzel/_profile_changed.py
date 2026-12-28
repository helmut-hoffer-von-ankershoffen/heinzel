"""What hz answers when somebody saves a Heinzel's name, look or level over one they have not seen yet.

A file of its own, which no published hz has loaded (ADR 0180).
"""

from typing import Final

from heinzel import HeinzelError


class ProfileChangedError(HeinzelError):
    """The profile is another one by now. The web app tells it from every other refusal by its code."""

    code: Final = "profile_changed"


def require_newest(seen: int | None, newest: int, *, before: str) -> None:
    """Let a change through only over the `newest` revision; `before` says what has to wait until it was read.

    Raises:
        ProfileChangedError: If the revision that was `seen` is another one.
    """
    if type(seen) is not int or seen != newest:
        msg = f"This Heinzel's profile changed; reload before {before}"
        raise ProfileChangedError(msg)

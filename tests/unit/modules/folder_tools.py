"""What the tests of a Heinzel in a folder share: a person who answers their Mac, and a Mac that has a fence."""

import pytest

from heinzel.modules.heinzel import _command_fence
from heinzel.services.core._person_here import PersonHere


def person_here(answer: str | None = "yes", heard: list[str] | None = None) -> PersonHere:
    """A Mac whose person gives this answer when hz asks for them; `heard` keeps what they read."""

    def asks(does: str, _seconds: float) -> str | None:
        if heard is not None:
            heard.append(does)
        return answer

    return PersonHere(asks, system="darwin")


def with_a_fence(monkeypatch: pytest.MonkeyPatch) -> None:
    """Let hz think that this computer has a fence, also when the tests run on one that has none."""
    monkeypatch.setattr(_command_fence, "missing", str)

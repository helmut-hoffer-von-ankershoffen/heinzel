"""Speaking instead of typing: what the page asks when a person uses the microphone beside Send (ADR 0230).

Only the person uses these, never an agent. The recording comes with the request, stays in memory and is gone with the
answer; hz keeps neither it nor the words.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = ["heinzel.modules.heinzel._job_operations"]

import base64
import binascii
from typing import Annotated, Final

from pydantic import Field

from heinzel import CurrentUser, HeinzelError, Module
from heinzel.modules.heinzel._hearing import (
    MOST_BYTES,
    MOST_SECONDS,
    Language,
    fetch,
    fetching,
    here,
    stop_fetch,
    switched_on,
    words_of,
)
from heinzel.modules.heinzel._job_operations import owner_only
from heinzel.spec._model import BaseModel

HEADS: Final = frozenset({"web"})
_ENCODED: Final = 4 * (MOST_BYTES // 3 + 1)
_BODY: Final = _ENCODED + 1024


class Getting(BaseModel):
    """A language on its way from Apple to this Mac."""

    language: Language = Field(description="Which language.")
    part: float = Field(ge=0, le=1, description="How much of it is here.")
    over: bool = Field(description="Whether it has ended, well or not.")
    problem: str = Field(description="Empty, `stopped` or `failed`.")


class Hearing(BaseModel):
    """Whether a person can speak instead of typing here."""

    ready: bool = Field(description="Whether this Mac can turn speech into words now.")
    most_seconds: int = Field(ge=1, description="How long one recording may be.")
    languages: list[Language] = Field(description="What it understands.")
    missing: list[Language] = Field(description="What Apple offers and this Mac has not got.")
    getting: Getting | None = Field(default=None, description="The language on its way, or how the last one ended.")
    unsure: bool = Field(default=False, description="Whether the Mac could not be asked just now.")


class Words(BaseModel):
    """What was said."""

    text: str = Field(description="The words; empty when none was heard.")
    perhaps: Language | None = Field(
        default=None, description="The language it was perhaps said in, which this Mac has not got."
    )


def _person_only(current: CurrentUser) -> None:
    """Hold to the person whose hz it is.

    Raises:
        HeinzelError: If somebody else asks, or an agent.
    """
    try:
        owner_only(current)
    except HeinzelError:
        msg = "Only you speak to your Heinzels here, and no agent does it for you"
        raise HeinzelError(msg) from None


def _allowed(current: CurrentUser) -> None:
    """Hold to the person, and to the switch.

    Raises:
        HeinzelError: If somebody else asks, or it is off.
    """
    _person_only(current)
    if not switched_on():
        msg = "Speaking instead of typing is not switched on here"
        raise HeinzelError(msg)


def _now() -> Hearing:
    mac = here()
    now = fetching()
    return Hearing(
        ready=bool(mac.there or mac.missing),
        most_seconds=MOST_SECONDS,
        languages=list(mac.there),
        missing=list(mac.missing),
        getting=Getting(language=now.language, part=now.part, over=now.over, problem=now.problem) if now else None,
        unsure=mac.unsure,
    )


def register_hearing_operations(module: Module) -> None:
    """Declare how speech becomes words."""

    @module.operation(private=True, heads=HEADS, audience="everyday")
    def hearing(current: CurrentUser) -> Hearing:
        """Say whether you can speak instead of typing here, and for how long at once."""
        _person_only(current)
        return _now() if switched_on() else Hearing(ready=False, most_seconds=MOST_SECONDS, languages=[], missing=[])

    @module.operation(private=True, read_only=False, heads=HEADS, audience="everyday", agents="never")
    def hearing_get(
        current: CurrentUser, language: Annotated[Language, Field(description="Which language.")]
    ) -> Hearing:
        """Have macOS get a language for speech from Apple; `hearing` says how far it is."""
        _allowed(current)
        fetch(language)
        return _now()

    @module.operation(private=True, read_only=False, heads=HEADS, audience="everyday", agents="never")
    def hearing_stop(current: CurrentUser) -> Hearing:
        """Stop getting a language from Apple."""
        _person_only(current)
        stop_fetch()
        return _now()

    @module.operation(
        private=True, read_only=False, heads=HEADS, audience="everyday", agents="never", request_body_limit=_BODY
    )
    def hear(
        current: CurrentUser,
        sound: Annotated[
            str, Field(max_length=_ENCODED, description="16 kHz, 16-bit sound with one channel, in base64.")
        ],
    ) -> Words:
        """Turn what you said into words on this Mac; hz keeps neither the recording nor the words.

        Raises:
            HeinzelError: If the recording did not arrive whole.
        """
        _allowed(current)
        try:
            raw = base64.b64decode(sound, validate=True)
        except (binascii.Error, ValueError):
            msg = "The recording did not arrive whole. Try again."
            raise HeinzelError(msg) from None
        text, perhaps = words_of(raw)
        return Words(text=text, perhaps=perhaps)


__all__ = ["Getting", "Hearing", "Words", "register_hearing_operations"]

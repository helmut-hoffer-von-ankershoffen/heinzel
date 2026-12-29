"""Turns a recording into words on this Mac, with the recognition macOS brings along (ADR 0230).

A small program of hz's own (`hearing/main.swift`) does it for one recording and ends. It gets the sound through a pipe
and gives the words back through another: neither is ever a file, and neither goes into a log. It runs in a sandbox
without a network and without a folder to write to.

Nobody says which language they speak: those of German and English that are on this Mac are tried side by side, and the
more certain one is kept. With one of them missing, words that came out uncertain were perhaps said in the other: hz
says so. It gets a language from Apple only when the person presses the button for it.

A file of its own, which no published hz has loaded (ADR 0180).
"""

import base64
import logging
import platform
import sys
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Annotated, Final, Literal

from pydantic import Field, ValidationError

from heinzel import HeinzelError
from heinzel.services.core._bounded_process import ProcessOutcome, run_bounded_process
from heinzel.services.core._logging import log_event
from heinzel.services.core._user_features import users_feature_enabled
from heinzel.spec._model import BaseModel

logger = logging.getLogger(__name__)

FEATURE: Final = "heinzel_voice"
RATE: Final = 16_000
"""Samples a second, of two bytes each, one channel."""
MOST_SECONDS: Final = 120
LEAST_SECONDS: Final = 0.3
MOST_BYTES: Final = 2 * RATE * (MOST_SECONDS + 1)
"""One second more than a person gets: the page stops on a clock, the sound on a sample."""
type Language = Literal["de", "en"]
SPOKEN: Final[dict[Language, tuple[str, ...]]] = {
    "de": ("de-DE", "de-AT", "de-CH"),
    "en": ("en-US", "en-GB", "en-AU", "en-CA", "en-IE", "en-IN", "en-NZ", "en-ZA"),
}
"""The languages people speak to hz, each with the kinds of it that will do, the best first."""
PROGRAM: Final = Path(__file__).parent / "hearing" / "heinzel-hearing"
SANDBOX: Final = "/usr/bin/sandbox-exec"
RULES: Final = "(version 1)(allow default)(deny network*)(deny file-write*)"
FIRST_MACOS: Final = 26
SECONDS: Final = 60.0
AT_ONCE: Final = 2
WAITS: Final = 20.0
"""How long a recording waits for the ones before it."""
KNOWN_SECONDS: Final = 300.0
"""How long hz believes what the Mac said about its languages."""
UNSURE: Final = 0.7
"""Below this the words were perhaps said in a language this Mac lacks. With English alone, six German sentences came
out at 0.39 to 0.65 and six English ones at 0.88 to 0.98 (macOS 27.2, voices of the system)."""
FETCH_SECONDS: Final = 3600.0
_ANSWER: Final = 256 * 1024
_waiting = threading.BoundedSemaphore(AT_ONCE)

_NOT_HERE: Final = "hz can't turn speech into words on this computer"
_FAILED: Final = "This Mac could not turn that into words."


class _Heard(BaseModel):
    language: str
    text: Annotated[str, Field(max_length=20_000)] = ""
    sure: Annotated[float, Field(ge=0, le=1)] = 0
    reads: Annotated[float, Field(ge=0, le=1)] = 0


class _Said(BaseModel):
    problem: str = ""
    languages: list[str] = Field(default_factory=list)
    offered: list[str] = Field(default_factory=list)
    part: Annotated[float, Field(ge=0, le=1)] | None = None
    heard: list[_Heard] = Field(default_factory=list[_Heard])


@dataclass(frozen=True, slots=True)
class Here:
    """What this Mac can turn into words: each language with the kind of it that will do."""

    there: dict[Language, str] = field(default_factory=dict[Language, str])
    missing: dict[Language, str] = field(default_factory=dict[Language, str])
    """What Apple offers and this Mac has not got."""
    unsure: bool = False
    """The Mac gave no answer: nothing is known, which is not the same as nothing there."""


@dataclass(slots=True)
class Fetch:
    """A language on its way from Apple, or how that ended."""

    language: Language
    part: float = 0
    problem: str = ""
    over: bool = False
    stop: threading.Event = field(default_factory=threading.Event)


@dataclass(slots=True)
class _Mac:
    """What this process knows of its Mac."""

    lock: threading.Lock = field(default_factory=threading.Lock)
    known: tuple[float, Here] | None = None
    fetch: Fetch | None = None


_mac = _Mac()


def switched_on() -> bool:
    """Whether people can speak to their Heinzels here."""
    return users_feature_enabled(FEATURE)


def _possible() -> bool:
    if str(sys.platform) != "darwin" or not PROGRAM.is_file() or not Path(SANDBOX).is_file():
        return False
    first = platform.mac_ver()[0].split(".")[0]
    return first.isdigit() and int(first) >= FIRST_MACOS


def _run(*words: str, sound: str | None = None) -> _Said:
    """Ask the program; what goes wrong is named without a word of what was said.

    Raises:
        HeinzelError: If it gave no answer.
    """
    done: ProcessOutcome = run_bounded_process(
        [SANDBOX, "-p", RULES, str(PROGRAM), *words],
        input=sound,
        cwd=Path("/"),
        env={"HOME": str(Path.home()), "LANG": "C.UTF-8"},
        timeout=SECONDS,
        limit=_ANSWER,
    )
    if done.timed_out:
        msg = "Turning it into words took too long."
        raise HeinzelError(msg)
    try:
        if done.returncode == 0 and not done.truncated:
            return _Said.model_validate_json(done.stdout)
    except ValidationError:
        pass  # its text could quote what was said, so it is dropped here
    log_event(logger, "heinzel.hearing.no_answer", level=logging.WARNING, exit_code=done.returncode)
    raise HeinzelError(_FAILED) from None


def here() -> Here:
    """Which languages this Mac has, and which Apple offers besides; neither where this can't be done at all."""
    if not _possible():
        return Here()
    if (known := _mac.known) is not None and time.monotonic() - known[0] < KNOWN_SECONDS:
        return known[1]
    try:
        said = _run("languages")
    except HeinzelError:
        # A slow start is not believed: the next one who asks looks again.
        return known[1] if known else Here(unsure=True)
    there: dict[Language, str] = {}
    missing: dict[Language, str] = {}
    for language, kinds in SPOKEN.items():
        if kind := next((each for each in kinds if each in said.languages), ""):
            there[language] = kind
        elif kind := next((each for each in kinds if each in said.offered), ""):
            missing[language] = kind
    found = Here(there, missing)
    _mac.known = (time.monotonic(), found)
    return found


def fetching() -> Fetch | None:
    """The language that is on its way, or how the last one ended."""
    return _mac.fetch


def fetch(language: Language) -> Fetch:
    """Have macOS get a language from Apple, beside everything else; the person pressed the button for it.

    Raises:
        HeinzelError: If there is nothing to get.
    """
    with _mac.lock:
        if (now := _mac.fetch) is not None and not now.over:
            return now
        # Said before the look, which may take a while: Stop pressed meanwhile finds it.
        begun = _mac.fetch = Fetch(language)
        kind = None
        try:
            kind = here().missing.get(language)
        finally:
            if kind is None:  # also when the look itself broke: nothing runs, so nothing may seem to
                _mac.fetch = now
        if kind is None:
            msg = "There is nothing to get: this Mac has that language, or Apple doesn't offer it for this Mac"
            raise HeinzelError(msg)
        if begun.over:
            return begun
    threading.Thread(target=_fetch, args=(begun, kind), name="heinzel-hearing-fetch", daemon=True).start()
    return begun


def stop_fetch() -> None:
    """Call it off: it is over at once, though the program takes a moment to end."""
    if (now := _mac.fetch) is not None and not now.over:
        now.stop.set()
        now.problem, now.over = "stopped", True


def _fetch(now: Fetch, kind: str) -> None:
    last = _Said(problem="failed")

    def step(line: str) -> None:
        nonlocal last
        last = _Said.model_validate_json(line)
        now.part = last.part or now.part

    done = None
    try:
        # Not in the sandbox: it hears nothing, and macOS itself gets and keeps the language.
        done = run_bounded_process(
            [str(PROGRAM), "fetch", kind],
            input=None,
            cwd=Path("/"),
            env={"HOME": str(Path.home()), "LANG": "C.UTF-8"},
            timeout=FETCH_SECONDS,
            on_line=step,
            cancel=now.stop,
        )
    except OSError:
        logger.warning("heinzel-hearing could not start")
    if done is None or done.returncode != 0 or last.problem or last.part != 1:
        now.problem = "stopped" if now.stop.is_set() else "failed"
    if _mac.known is not None:
        _mac.known = (-KNOWN_SECONDS, _mac.known[1])  # look again; should that fail, what was known still holds
    now.over = True


def surest(heard: list[_Heard]) -> _Heard | None:
    """The language that was most likely spoken; none when no word was heard."""
    return max((each for each in heard if each.text.strip()), key=lambda each: each.sure * each.reads, default=None)


def words_of(sound: bytes) -> tuple[str, Language | None]:
    """What was said in a recording (16 kHz, 16 bit, one channel); empty when no word was heard.

    With it, the language this Mac lacks and the person perhaps spoke.

    Raises:
        HeinzelError: If it is no such recording, or this Mac can't do it now.
    """
    if len(sound) > MOST_BYTES:
        msg = "That was longer than two minutes. Say it in two parts."
        raise HeinzelError(msg)
    if len(sound) % 2 or len(sound) < 2 * RATE * LEAST_SECONDS:
        msg = "That was too short to hear a word."
        raise HeinzelError(msg)
    if not (mac := here()).there:
        raise HeinzelError(_NOT_HERE)
    if not _waiting.acquire(timeout=WAITS):
        msg = "This Mac is still busy with another recording. Try again in a moment."
        raise HeinzelError(msg)
    try:
        said = _run("hear", *mac.there.values(), sound=base64.b64encode(sound).decode("ascii"))
    finally:
        _waiting.release()
    if said.problem or not said.heard:
        log_event(logger, "heinzel.hearing.failed", level=logging.WARNING, problem=said.problem[:40])
        raise HeinzelError(_FAILED)
    if (best := surest(said.heard)) is None:
        return "", None
    return best.text.strip(), next(iter(mac.missing), None) if best.sure < UNSURE else None


__all__ = [
    "MOST_BYTES",
    "MOST_SECONDS",
    "Fetch",
    "Here",
    "Language",
    "fetch",
    "fetching",
    "here",
    "stop_fetch",
    "surest",
    "switched_on",
    "words_of",
]

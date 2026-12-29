"""What stands fixed for every run of a job: words for its commands, and one command that is asked before (ADR 0194).

A project may want to know who starts something, which run it is, or that this is only a rehearsal. hz puts such words
into the environment of each command of a run; the model never sets them. And one command can be asked before a run
begins: ends it with anything but 0, the run is left out, at no cost.

A Heinzel can propose both. They count only by its person's yes on a card, and another value is a new yes: `needs_a_yes`
is asked where a job is saved, whoever wants to save it, and `undo_needs_a_press` where a change is taken back.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = ["heinzel.modules.heinzel._job_records"]

import re
from collections.abc import Mapping, Sequence
from typing import TYPE_CHECKING, Annotated, Any, Final

from pydantic import ConfigDict, Field, JsonValue, StringConstraints, ValidationError, field_validator, model_validator

from heinzel import HeinzelError
from heinzel.modules.heinzel._job_records import PRESSES
from heinzel.spec._model import BaseModel

if TYPE_CHECKING:
    from heinzel.modules.heinzel._change_models import Author
    from heinzel.modules.heinzel._job_models import HeinzelJob, JobRun

MOST: Final = 12
"""How many words one job carries at most."""
RUN: Final = "{run}"
"""Stands in a value for hz's own sign of the run, another one each time."""
FIELDS: Final = frozenset({"fixed", "ask_first"})
"""What the tools of a Heinzel say about it."""
SETUP_TOOLS: Final[dict[str, JsonValue]] = {
    "fixed": {
        "type": "array",
        "items": {"type": "string"},
        "maxItems": MOST,
        "description": "Only if they asked for it: words of the environment that every command of each run has, like "
        "REHEARSAL=1. {run} in a value is the sign of that run. hz sets them, on a card with their yes; all of them "
        "anew, and an empty list takes them away. Never a key or a password.",
    },
    "ask_first": {
        "type": "string",
        "maxLength": 1000,
        "description": "Only if they asked for it: one command hz runs before each run, as in `run`. Ends it with "
        "another code than 0, the run is left out, and what it printed is the reason; "
        "in a folder that stays in the list of commands. Empty: none any more.",
    },
}
_OF_HZ: Final = frozenset(
    {
        *("PATH", "HOME", "TMPDIR", "LANG", "TERM", "PAGER", "TZ", "FILES", "NOTES", "SKILLS", "SHELL", "USER"),
        *("ENV", "IFS", "CDPATH", "PS4", "PROMPT_COMMAND", "SHELLOPTS", "GLOBIGNORE", "SSL_CERT_FILE"),
        "CURL_CA_BUNDLE",
    }
)
_OF_PROGRAMS: Final = re.compile(
    r"(?:HZ|HEINZEL|GIT|LC|LD|DYLD|BASH|PYTHON|NODE|PERL|PERL5|RUBY|NPM|SSH)(?:_.*|OPT|LIB|HOME|PATH)?"
    r"|PYTHON.*|(?:GNU)?MAKEFLAGS|MFLAGS"
)
"""How the names begin that hz sets itself, or by which a program would load something else."""
_A_SECRET: Final = re.compile(r"(?:^|_)(?:KEY|TOKEN|SECRET|PASSWORD|PASSWD|PASSPHRASE|CREDENTIALS?)(?:_|$)")
_ONE_LINE: Final = r"^[^\x00-\x1f\x7f\x85\u2028\u2029]*$"


class FixedWord(BaseModel):
    """One name and its value, as every command of a run finds it."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    name: Annotated[str, StringConstraints(pattern=r"^[A-Z][A-Z0-9_]{0,63}$")] = Field(
        description="The name of the environment variable, such as REHEARSAL."
    )
    value: Annotated[str, StringConstraints(max_length=200, pattern=_ONE_LINE)] = Field(
        description="Its value; `{run}` in it is hz's own sign of the run."
    )

    @field_validator("name")
    @classmethod
    def nobodys(cls, name: str) -> str:
        """Leave out names that mean something else, and what belongs in no plain text.

        Raises:
            ValueError: If hz or a program uses the name, or it sounds like a secret.
        """
        if name in _OF_HZ or _OF_PROGRAMS.fullmatch(name):
            msg = f"{name} means something to hz or to programs themselves; choose another name"
            raise ValueError(msg)
        if _A_SECRET.search(name):
            msg = f"{name} sounds like a secret, and these words are plain text; hz keeps no key in a job"
            raise ValueError(msg)
        return name


class JobSetup(BaseModel):
    """What hz sets and asks for each run of a job, as its person approved it."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    fixed: list[FixedWord] = Field(
        default_factory=list[FixedWord], max_length=MOST, description="Words every command of a run has."
    )
    ask_first: Annotated[str, StringConstraints(max_length=1000, pattern=_ONE_LINE)] = Field(
        default="",
        description="A command that is asked before each run; ends it with another code than 0, the run is left out. "
        "Empty: none.",
    )

    @model_validator(mode="after")
    def each_once(self) -> "JobSetup":
        """Every name once, and at least one thing.

        Raises:
            ValueError: If a name is there twice, or nothing is said at all.
        """
        if len({each.name for each in self.fixed}) != len(self.fixed):
            msg = "Name each fixed word once"
            raise ValueError(msg)
        if not self.fixed and not self.ask_first.strip():
            msg = "Say a fixed word or a command to ask first"
            raise ValueError(msg)
        return self


def setup_of(job: "HeinzelJob | None") -> JobSetup | None:
    """What stands fixed for a job; an hz in memory may hold one from before there was such a thing."""
    return getattr(job, "setup", None)


def changed_setup(before: JobSetup | None, fixed: "Sequence[str] | None", ask_first: str | None) -> JobSetup | None:
    """The same after a change that names only a part of it; None when nothing is left. `fixed`: like REHEARSAL=1.

    Raises:
        HeinzelError: If a word is not written like that, or does not fit; the text says which.
    """
    words: list[dict[str, Any]] = [each.model_dump() for each in before.fixed] if before is not None else []
    if fixed is not None:
        words.clear()
        for each in fixed:
            name, there, value = each.partition("=")
            if not there:
                msg = f"Write a fixed word like NAME=value, not “{each}”"
                raise HeinzelError(msg)
            words.append({"name": name.strip(), "value": value.strip()})
    first = (before.ask_first if before is not None else "") if ask_first is None else ask_first.strip()
    if not words and not first:
        return None
    try:
        return JobSetup.model_validate({"fixed": words, "ask_first": first})
    except ValidationError as exc:
        raise HeinzelError(exc.errors()[0]["msg"].removeprefix("Value error, ")) from None


def with_setup(before: "HeinzelJob | None", fields: Mapping[str, Any]) -> dict[str, Any]:
    """The fields of a job a Heinzel names, with its two about this as the one that a job has."""
    rest = {name: value for name, value in fields.items() if name not in FIELDS}
    if len(rest) == len(fields):
        return rest
    now = changed_setup(setup_of(before), fields.get("fixed"), fields.get("ask_first"))
    return rest | {"setup": now.model_dump() if now is not None else None}


def needs_a_yes(before: "HeinzelJob | None", job: "HeinzelJob", author: "Author", way: str) -> None:
    """Refuse to save other fixed words than its person has seen, whoever forgot to ask. `way`: how this one came in.

    Raises:
        HeinzelError: If they come from a Heinzel, a talk with one or a terminal, without a yes on a card with them.
    """
    if setup_of(before) == setup_of(job) or author.asked or author.born_in is not None:
        return
    by_hand = author.by == "person" and author.turn is None and author.said_to is None and not author.birth
    if by_hand and way in PRESSES:
        return
    msg = "What stands fixed for the runs of a job changes only by your person's yes on a card; propose it there"
    raise HeinzelError(msg)


def undo_needs_a_press(way: str, *, same: bool) -> None:
    """Refuse an Undo that brings other fixed words, unless it is a press. `way`: how it came in; `same`: it does not.

    Raises:
        HeinzelError: If it was said in a chat or typed at a terminal; the text is for whoever did.
    """
    if not same and way not in PRESSES:
        msg = (
            "Nothing was taken back: with it, other words would stand fixed for the runs of a job, and only your "
            "person's press does that. The Undo button is with this change in the app, inside the Heinzel, under Done"
        )
        raise HeinzelError(msg)


def words_for(job: "HeinzelJob", run: "JobRun") -> dict[str, str]:
    """The environment that the commands of this run have beside hz's own."""
    setup = setup_of(job)
    return {each.name: each.value.replace(RUN, run.run_id) for each in setup.fixed} if setup is not None else {}


def setup_lines(setup: JobSetup | None) -> list[str]:
    """What stands fixed, a line for each, as the person and the Heinzel read it."""
    if setup is None:
        return []
    return [
        *(f"{each.name}={each.value}" for each in setup.fixed),
        *([f"asks first: {setup.ask_first}"] if setup.ask_first else []),
    ]


def in_a_run(job: "HeinzelJob") -> list[str]:
    """What the Heinzel hears of it in a run: that hz has set it, so that it does not do so once more."""
    setup = setup_of(job)
    if setup is None or not setup.fixed:
        return []
    words = ", ".join(f"{each.name}={each.value}" for each in setup.fixed)
    return [f"hz has set these for every command of this run, as your person decided; never change them: {words}"]


__all__ = [
    "FIELDS",
    "SETUP_TOOLS",
    "FixedWord",
    "JobSetup",
    "changed_setup",
    "in_a_run",
    "needs_a_yes",
    "setup_lines",
    "setup_of",
    "undo_needs_a_press",
    "with_setup",
    "words_for",
]

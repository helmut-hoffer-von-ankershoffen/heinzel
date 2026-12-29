"""How a workspace is, in a few typed facts, and how they are said (ADR 0265).

What another workspace says of itself is data. Each fact is a number, a version or a word from a closed list, and one
that is anything else is left out by itself: nothing that comes over can be a sentence. The names of workspaces are cut
to what a name needs before a Heinzel hears them.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._turn_talk",
]

import re
from collections.abc import Iterable, Sequence
from contextlib import suppress
from datetime import datetime
from typing import Annotated, Any, Final, Literal, cast, get_args

from packaging.version import InvalidVersion, Version
from pydantic import AfterValidator, ConfigDict, Field, JsonValue, ValidationError

from heinzel.modules.heinzel._turn_talk import moment_said
from heinzel.spec._model import BaseModel

FIRST: Final = "0.9.99rc94"
"""The first hz that tells more of itself than its version."""
FRESH: Final = 180.0
"""Seconds since a workspace was last heard for which it still counts as there; it is asked every minute."""
MOST_LINES: Final = 5
"""With more connected workspaces than this the lines are summed up, and only so many are named."""
WHERE: Final = (
    "Only workspaces your person has connected can be known, and this says nothing of any other computer. To connect "
    "one: Settings, Workspaces, “Make a code” on one computer and “I have a code” on the other."
)
"""What a Heinzel says about a computer that is not in the list, in the words of the page."""

Trouble = Literal["disk-low", "battery-low", "service-off", "busy"]
Channel = Literal["stable", "beta", "dev", "main"]
Update = Literal["none", "waits", "failed"]
Compared = Literal["same", "behind", "ahead"]
Unheard = Literal["", "unreadable", "refuses"]
"""Why a workspace that answers tells nothing: the two don't understand each other, or it says no."""

_TROUBLES: Final[tuple[str, ...]] = get_args(Trouble)
_IN_WORDS: Final[dict[str, str]] = {
    "busy": "busy",
    "disk-low": "low on disk",
    "battery-low": "on battery and low",
    "service-off": "background service not running",
}
_NAME_WORDS: Final = re.compile(
    r"(?:[\W_]*(?:[DdLlOo]['\u2019](?=[^\W_]{2}))?[^\W_]+(?:['\u2019][Ss](?![^\W_]))?){1,4}"  # D'Almeida's is one word
)
"""Four words at most. What stands between hyphens, underscores or apostrophes is a word too, else a sentence fits into
one; only the D', L' or O' of a name and the 's behind it belong to their word."""
_NAME: Final = 40


def _public(said: str) -> str:
    """A version in its one spelling, without the part where any word could stand.

    Raises:
        ValueError: If it is none.
    """
    return Version(said).public


def version_of(said: str) -> str:
    """The same, and empty for what is no version."""
    try:
        return _public(said) if len(said) <= _NAME else ""
    except InvalidVersion:
        return ""


_Version = Annotated[str, Field(max_length=_NAME), AfterValidator(_public)]


class Facts(BaseModel):
    """What a workspace says of itself: no address, no name of a person, no path, no serial number, no town."""

    model_config = ConfigDict(extra="ignore", strict=True, frozen=True)

    runs: _Version | None = None
    installed: _Version | None = None
    channel: Channel | None = None
    update: Update | None = None
    newest: _Version | None = None
    mac: Annotated[str, Field(pattern=r"^(MacBook( Air| Pro)?|iMac|Mac( mini| Studio| Pro)?)$")] | None = None
    chip: Annotated[str, Field(pattern=r"^Apple M[0-9]{1,2}( Pro| Max| Ultra)?$")] | None = None
    memory_gb: Annotated[int, Field(ge=1, le=9_999)] | None = None
    system: Literal["macOS", "Linux"] | None = None
    system_version: Annotated[str, Field(pattern=r"^[0-9]{1,3}(\.[0-9]{1,3}){0,3}$")] | None = None
    troubles: Annotated[list[Trouble], Field(max_length=len(_TROUBLES))] | None = None
    """What is not well; empty when it looked and all is fine."""
    heinzels: Annotated[int, Field(ge=0, le=9_999)] | None = None
    at_work: Annotated[int, Field(ge=0, le=9_999)] | None = None


def read_facts(said: JsonValue) -> Facts | None:
    """What of `said` is a fact; each one alone, so a word of a later hz costs only itself. None when nothing is."""
    if not isinstance(said, dict):
        return None
    found = dict[str, Any]()
    for name in Facts.model_fields:
        value = said.get(name)
        if name == "troubles" and isinstance(value, list):
            known: list[JsonValue] = [each for each in _TROUBLES if each in value[:20]]
            value = known if known or not value else None  # a trouble of a later hz is not "all is fine"
        with suppress(ValidationError):
            if value is not None:
                found[name] = getattr(Facts.model_validate({name: value}), name)
    return Facts.model_validate(found) if found else None


class WorkspaceFacts(BaseModel):
    """How a workspace is, as it said last. What is not known is null, never guessed."""

    at: datetime | None = Field(description="When it said so, in UTC; null when it never did.")
    tells: bool = Field(description="Whether it tells more than its version; an hz before 0.9.99rc94 does not.")
    runs: str | None = Field(default=None, description="The version of hz that runs there.")
    compared: Compared | None = Field(default=None, description="That version beside the one that runs here.")
    steps: int | None = Field(default=None, description="By how many release candidates, where they can be counted.")
    installed: str | None = Field(default=None, description="The version installed there; it may wait for a restart.")
    channel: Channel | None = Field(default=None, description="The channel its updates come from.")
    update: Update | None = Field(default=None, description="Whether an update waits there, or the last one failed.")
    newest: str | None = Field(default=None, description="The version that waits there.")
    mac: str | None = Field(default=None, description="What kind of Mac it is, never which one.")
    chip: str | None = Field(default=None, description="Its chip.")
    memory_gb: int | None = Field(default=None, description="Its memory in GB.")
    system: Literal["macOS", "Linux"] | None = Field(default=None, description="Its system.")
    system_version: str | None = Field(default=None, description="The version of its system.")
    troubles: list[Trouble] | None = Field(default=None, description="What is not well there; empty when all is fine.")
    heinzels: int | None = Field(default=None, description="How many Heinzels live there.")
    at_work: int | None = Field(default=None, description="How many of them work right then.")


class WorkspaceNow(BaseModel):
    """One workspace, for a Heinzel and for a rule: `there` counts now, and the rest is as old as `facts.at`."""

    name: str
    here: bool = False
    """Whether it is the one that is asked."""
    state: Literal["invited", "asks", "asked", "joined", "ended"] = "joined"
    """As the connection stands (`_between_models.Stand`)."""
    there: bool = True
    heard: datetime | None = None
    unheard: Unheard = ""
    facts: WorkspaceFacts

    @property
    def is_old(self) -> bool:
        """Whether it is there, but told its facts well before it was heard last: it woke and was not asked yet."""
        told, heard = self.facts.at, self.heard
        if not self.there or told is None or heard is None:
            return False
        return (heard - told).total_seconds() > FRESH


def beside(theirs: str, ours: str) -> tuple[Compared | None, int | None]:
    """A version beside another one: rc92 is before rc93, and both before the final one."""
    try:
        there, here = Version(theirs), Version(ours)
    except InvalidVersion:
        return None, None
    there, here = Version(there.public), Version(here.public)
    if there == here:
        return "same", None
    steps = None
    if there.pre and here.pre and (there.release, there.pre[0]) == (here.release, here.pre[0]):
        steps = abs(there.pre[1] - here.pre[1]) or None
    return ("behind" if there < here else "ahead"), steps


def as_seen(facts: Facts | None, hz: str, at: datetime | None, ours: str) -> WorkspaceFacts:
    """The facts for whoever reads them here; `hz`: the version it always said, `ours`: the one that runs here."""
    known = facts.model_dump() if facts is not None else {}
    runs = known.pop("runs", None) or version_of(hz) or None
    compared, steps = beside(runs, ours) if runs else (None, None)
    return WorkspaceFacts(at=at, tells=facts is not None, runs=runs, compared=compared, steps=steps, **known)


# In words -------------------------------------------------------------------------------------------------------------


def only_names(names: Iterable[str]) -> list[str]:
    """Each as a name alone, four words at most, and no two the same: there is no room for an order in it."""
    said = list[str]()
    for each in names:
        plain = " ".join(re.sub(r"[^\w' \u2019-]", " ", each).split())
        words = _NAME_WORDS.match(plain)
        name = again = (words[0] if words else "")[:_NAME].strip(" -_") or "a workspace"
        number = 2
        while again.casefold() in {one.casefold() for one in said}:
            again, number = f"{name} {number}", number + 1
        said.append(again)
    return said


def _version_words(facts: WorkspaceFacts) -> str:
    if facts.runs is None:
        silent = facts.at is not None and not facts.tells  # one that was never asked is not older for it
        return f"older than {FIRST}, says no more" if silent else "version not known"
    if facts.compared in {None, "same"}:
        return f"{facts.runs}, the same as this one" if facts.compared else facts.runs
    count = "" if facts.steps is None else "one " if facts.steps == 1 else f"{facts.steps} "
    return f"{facts.runs}, {count}{facts.compared} {'of ' if facts.compared == 'ahead' else ''}this one"


def _says_no_more(facts: WorkspaceFacts) -> str:
    if facts.tells or facts.runs is None:
        return ""
    old = Version(facts.runs) < Version(FIRST)
    return f"older than {FIRST}, says no more" if old else "says no more that can be read here"


def _does(facts: WorkspaceFacts) -> list[str]:
    said = [_IN_WORDS[each] for each in facts.troubles or []]
    if facts.update == "failed":
        said.append("its last update failed")
    if facts.update == "waits":
        said.append(f"an update waits{f' ({facts.newest})' if facts.newest else ''}")
    if facts.installed and facts.runs and facts.installed != facts.runs:
        said.append(f"{facts.installed} is installed and runs after a restart")
    return said


def line_of(one: WorkspaceNow) -> str:
    """One workspace in one short line; how old it is stands there when it is not from now."""
    facts, does = one.facts, _does(one.facts)
    fine = ["fine"] if facts.troubles == [] and facts.update != "failed" else []
    if one.here:
        return f"{one.name}, this one: " + ", ".join([facts.runs or "version not known", *fine, *does])
    waits = {
        "asks": "wants to be connected; it needs your person's press here in Settings, Workspaces",
        "asked": "not connected yet; it needs your person's press there in Settings, Workspaces",
        "ended": "cut the connection, so nothing is known of it now",
    }.get(one.state)
    if waits:
        return f"{one.name}: {waits}"
    if one.unheard:
        why = "refuses to say more" if one.unheard == "refuses" else "it can't be read here, one needs an update"
        return f"{one.name}: answers, but {why}"
    more = [each for each in (_says_no_more(facts),) if each]
    if one.there and not one.is_old:
        return f"{one.name}: there, " + ", ".join([_version_words(facts), *more, *fine, *does])
    was = [each for each in does if each != "busy"]  # nobody knows whether it still is
    if one.there:
        before = ", ".join([_version_words(facts), *more, *fine, *was])
        asked = moment_said(facts.at) if facts.at else ""
        return f"{one.name}: there, not asked anew yet; as of {asked}: {before}"
    heard = f"last heard {moment_said(one.heard)}" if one.heard else "never heard yet"
    then = f"then {', '.join([_version_words(facts), *was])}" if facts.at else "nothing more is known"
    return f"{one.name}: not there now, so asleep, off or out of reach; {heard}, {then}"


def lines_of(known: Sequence[WorkspaceNow]) -> list[str]:
    """The lines a Heinzel hears of them; none for somebody with a single workspace."""
    own, others = [each for each in known if each.here], [each for each in known if not each.here]
    if not others:
        return []
    if len(others) <= MOST_LINES:
        return [line_of(each) for each in [*own, *others]]
    odd = [each for each in others if not _is_well(each)]
    there, same = sum(each.there for each in others), sum(each.facts.compared == "same" for each in others)
    told = (
        f"{len(others)} others: {there} there now, {len(others) - there} not; {same} with the same version as this one"
    )
    more = [f"and {len(odd) - MOST_LINES} more that differ"] if len(odd) > MOST_LINES else []
    return [*(line_of(each) for each in own), told, *(line_of(each) for each in odd[:MOST_LINES]), *more]


def _is_well(one: WorkspaceNow) -> bool:
    return (
        one.there
        and not one.is_old
        and one.facts.compared == "same"
        and not [each for each in _does(one.facts) if each != "busy"]
    )


def differ(now: Sequence[str], before: object) -> bool:
    """Whether these lines are worth being said again: that a Mac is busy for a while is not."""

    def calm(lines: Sequence[object]) -> list[str]:
        return [re.sub(", (busy|fine)(?=,|$)", "", str(each)) for each in lines]

    return not isinstance(before, list) or calm(now) != calm(cast("list[object]", before))


__all__ = [
    "FIRST",
    "FRESH",
    "MOST_LINES",
    "WHERE",
    "Facts",
    "WorkspaceFacts",
    "WorkspaceNow",
    "as_seen",
    "beside",
    "differ",
    "line_of",
    "lines_of",
    "only_names",
    "read_facts",
    "version_of",
]

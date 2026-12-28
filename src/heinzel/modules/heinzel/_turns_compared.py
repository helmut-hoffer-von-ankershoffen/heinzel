"""How a Heinzel's turns went by model, version and effort: for itself as a tool, and the same for people.

Turns are counted together when they were the same kind of work on the same model, version and effort; the runs of each
job stand by themselves, for a job that reads mail takes longer than one that says good morning. Every number says from
how many turns it comes. hz draws no conclusion, and says so where one side has too few turns for anybody to draw one.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._job_journal",
    "heinzel.modules.heinzel._model_names",
    "heinzel.modules.heinzel._turn_tracked",
]

import math
from collections import Counter, defaultdict
from collections.abc import Iterable, Sequence
from datetime import datetime, timedelta
from statistics import median
from typing import TYPE_CHECKING, Final

from pydantic import ConfigDict, Field, JsonValue, ValidationError

from heinzel import HeinzelError
from heinzel.kernel import Effort
from heinzel.modules.heinzel._job_journal import JobJournal
from heinzel.modules.heinzel._model_names import title_of
from heinzel.modules.heinzel._turn_tracked import Kind, TurnRan, turns_of
from heinzel.spec._model import BaseModel

if TYPE_CHECKING:
    from heinzel.modules.heinzel._session_crud import SessionCrud

NAME: Final = "turns_compare"
TURNS_SAY: Final = (
    "How your own turns went by model, version and effort is in turns_compare: use it when you are asked how you do, "
    "and before you propose another model or effort for a job of yours. "
)
"""Part of what every turn of a chat hears."""
ENOUGH: Final = 10
"""From so many turns on each side a difference may be more than chance."""
DAYS: Final = 30
"""So far back it looks when nobody says."""
MOST_DAYS: Final = 366
_SLOW: Final = 0.9
_NOT_RECORDED: Final = "not recorded"
_JOBS_DIFFER: Final = (
    "Jobs and questions differ: a slower or dearer turn may have had more to do. "
    "These numbers say how it went, not why."
)


class Typical(BaseModel):
    """One number over many turns."""

    middle: float = Field(description="Half of the turns were at or below it.")
    slow: float = Field(description="Nine of ten turns were at or below it.")
    turns: int = Field(description="How many turns it comes from; the others did not record it.")


class TurnsAlike(BaseModel):
    """The turns of one kind on one model, version and effort."""

    kind: Kind = Field(description="An answer in the chat, a run of a job, or the work of a sub-Heinzel.")
    job: str | None = Field(default=None, description="The job, by its title, or its id when it is gone.")
    model: str = Field(description="The model's name.")
    version: str | None = Field(description="Its exact name; null when it was not recorded.")
    effort: Effort | None = Field(description="How hard it thought; null when it takes none or nobody recorded it.")
    takes_effort: bool | None = Field(default=None, description="False: the model takes no effort.")
    turns: int = Field(description="How many turns.")
    enough: bool = Field(description=f"Whether these are at least {ENOUGH}; with fewer nothing follows from them.")
    first: datetime = Field(description="When the first of them began.")
    last: datetime = Field(description="When the last of them began.")
    seconds: Typical | None = Field(default=None, description="How long they took.")
    first_word_seconds: Typical | None = Field(default=None, description="How long until the first word was there.")
    input_tokens: Typical | None = Field(default=None, description="Tokens read, also those from the AI's memory.")
    cached_tokens: Typical | None = Field(default=None, description="Of these, tokens from the AI's memory.")
    output_tokens: Typical | None = Field(default=None, description="Tokens written.")
    cost_usd: Typical | None = Field(default=None, description="Dollars at list prices for one turn, also on a plan.")
    calls: int = Field(description="Tool calls in all.")
    calls_failed: int = Field(description="Tool calls that failed or were refused.")
    ended: dict[str, int] = Field(description="How many ended how: done, stopped, limit, failed, refused.")
    other_answered: int = Field(description="How many another model answered than the one that was asked for.")
    asked_again: int = Field(description="After how many the person asked the same once more.")
    question_changed: int = Field(description="After how many the person wrote the question anew.")
    undone: int = Field(description="How many changes the person took back.")
    refused_cards: int = Field(
        description="How many cards the person said no to: those that ask for leave to change, make or read "
        "something or to search. A draft that was sent back is none.",
    )
    access: list[str] = Field(description="The ways to the AI they went.")
    hz_versions: list[str] = Field(description="The versions of hz they ran in.")


class TurnsCompared(BaseModel):
    """How the turns of a Heinzel went, by model, version and effort."""

    since: datetime = Field(description="From when on hz looked.")
    turns: int = Field(description="How many turns that were, all together.")
    groups: list[TurnsAlike] = Field(description="Those alike together, the most turns first in each kind.")
    notes: list[str] = Field(description="What to bear in mind before comparing them.")


def _typical(values: Iterable[float | None]) -> Typical | None:
    known = sorted(value for value in values if value is not None)
    if not known:
        return None
    slow = known[math.ceil(_SLOW * len(known)) - 1]
    return Typical(middle=round(median(known), 4), slow=round(slow, 4), turns=len(known))


def _read_in_all(turn: TurnRan) -> float | None:
    parts = (turn.input_tokens, turn.cached_tokens, turn.kept_tokens)
    return None if turn.input_tokens is None else sum(part or 0 for part in parts)


def _alike(turns: Sequence[TurnRan], titles: dict[str, str]) -> TurnsAlike:
    one = turns[-1]
    takes = {each.takes_effort for each in turns} - {None}
    return TurnsAlike(
        kind=one.kind,
        job=titles.get(one.job, one.job) if one.job is not None else None,
        model=title_of(one.ran_on) if one.ran_on else _NOT_RECORDED,
        version=next((each.model for each in turns if each.model), None),
        effort=one.effort,
        takes_effort=takes.pop() if len(takes) == 1 else None,
        turns=len(turns),
        enough=len(turns) >= ENOUGH,
        first=turns[0].began,
        last=one.began,
        seconds=_typical(each.seconds for each in turns),
        first_word_seconds=_typical(each.first_word_seconds for each in turns),
        input_tokens=_typical(map(_read_in_all, turns)),
        cached_tokens=_typical(each.cached_tokens for each in turns),
        output_tokens=_typical(each.output_tokens for each in turns),
        cost_usd=_typical(each.cost_usd for each in turns),
        calls=sum(each.calls for each in turns),
        calls_failed=sum(each.calls_failed for each in turns),
        ended=dict(Counter(each.ended or _NOT_RECORDED for each in turns)),
        other_answered=sum(each.other_answered for each in turns),
        asked_again=sum(each.asked_again for each in turns),
        question_changed=sum(each.question_changed for each in turns),
        undone=sum(each.undone for each in turns),
        refused_cards=sum(each.refused_cards for each in turns),
        access=sorted({each.access for each in turns if each.access}),
        hz_versions=sorted({each.hz_version for each in turns if each.hz_version}),
    )


def _unnamed(turns: Sequence[TurnRan]) -> str:
    """That some turns stand apart from others that asked for the same model, for nobody told them its version."""

    def choice(turn: TurnRan) -> tuple[str | None, ...]:
        return turn.kind, turn.job, turn.asked_model, turn.effort

    named = {choice(turn) for turn in turns if turn.model is not None and turn.model != turn.asked_model}
    apart = sum(turn.model is None and turn.asked_model is not None and choice(turn) in named for turn in turns)
    if not apart:
        return ""
    return (
        f"{apart} turn{'s' if apart != 1 else ''} got no version from the AI, mostly because they failed, and so stand "
        "apart from those that asked for the same model. Count them too before you say how often it fails."
    )


def _notes(groups: Sequence[TurnsAlike], unnamed: str) -> list[str]:
    if not groups:
        return ["No turn is recorded for that."]
    few = sum(not group.enough for group in groups)
    said = [_JOBS_DIFFER]
    if few:
        which = "All of these" if few == len(groups) else f"{few} of these {len(groups)}"
        said.append(
            f"{which} rest on fewer than {ENOUGH} turns: say how few there are, and don't call one better or worse."
        )
    if unnamed:
        said.append(unnamed)
    if any(group.model == _NOT_RECORDED or group.version is None or group.seconds is None for group in groups):
        said.append("What is null or “not recorded” was not written down then. Don't guess it.")
    return said


def compared(turns: Sequence[TurnRan], since: datetime, titles: dict[str, str] | None = None) -> TurnsCompared:
    """These turns, those alike counted together."""
    alike = defaultdict[tuple[str | None, ...], list[TurnRan]](list)
    for turn in turns:
        alike[turn.kind, turn.job, turn.ran_on, turn.effort].append(turn)
    groups = [_alike(each, titles or {}) for each in alike.values()]
    order = {"chat": 0, "job": 1, "helper": 2}
    groups.sort(key=lambda group: (order[group.kind], group.job or "", -group.turns))
    return TurnsCompared(since=since, turns=len(turns), groups=groups, notes=_notes(groups, _unnamed(turns)))


def compare(  # noqa: PLR0913 - whose turns, and which of them
    crud: "SessionCrud",
    session: str,
    *,
    days: int = DAYS,
    kind: Kind | None = None,
    but: str | None = None,
    names_jobs: bool = True,
) -> TurnsCompared:
    """How the turns of a Heinzel went in the last `days`.

    `but`: the turn that asks, which is not over. `names_jobs`: else a job goes by its id, for its title is somebody's
    words.

    Raises:
        HeinzelError: If there is no such Heinzel.
    """
    since = crud.clock() - timedelta(days=days)
    events = crud.repository.control_read(session).events
    turns = [
        turn
        for turn in turns_of(crud, session, events, since)
        if turn.turn != but and (kind is None or turn.kind == kind)
    ]
    jobs = JobJournal(crud).jobs(session, events) if names_jobs else []
    titles = {each.job.job_id: each.job.title for each in jobs}
    return compared(turns, since, titles)


# For the Heinzel ----------------------------------------------------------------------------------------------------


class _Asked(BaseModel):
    model_config = ConfigDict(extra="forbid")

    days: int = Field(default=DAYS, ge=1, le=MOST_DAYS)
    kind: Kind | None = None


class TurnsTool:
    """The tool a Heinzel looks up its own turns with. It only reads, and no words of anybody are in what it finds."""

    names: Final = frozenset({NAME})

    def __init__(self, crud: "SessionCrud", session: str, turn: str | None) -> None:
        """`turn`: the one that asks."""
        self._crud, self._session, self._turn = crud, session, turn

    def knows(self, name: str) -> bool:
        """Whether it is this tool, also written like the other tools of a turn, `turns:compare`."""
        return name.replace(":", "_") == NAME

    def schemas(self) -> list[dict[str, JsonValue]]:
        """How the model sees it."""
        properties: dict[str, JsonValue] = {
            "days": {
                "type": "integer",
                "minimum": 1,
                "maximum": MOST_DAYS,
                "description": f"How many days back; {DAYS} when left out.",
            },
            "kind": {
                "type": "string",
                "enum": ["chat", "job", "helper"],
                "description": "Only your answers in the chat, the runs of your jobs, or your sub-Heinzels.",
            },
        }
        return [
            {
                "name": NAME,
                "description": "How your own turns went by model, version and effort: how many, how long, tokens, "
                "cost, failed calls, how they ended, and whether your person asked again, wrote the question "
                "anew, took something back or refused a card. It says how many turns each number comes from.",
                "schema": {"type": "object", "properties": properties, "additionalProperties": False},
            }
        ]

    def dispatch(self, arguments: dict[str, JsonValue]) -> str:
        """What it finds, for the model; what was not recorded is left out of a group.

        Raises:
            HeinzelError: If the arguments don't fit; the text is for the model.
        """
        try:
            asked = _Asked.model_validate({key: value for key, value in arguments.items() if value is not None})
        except ValidationError as exc:
            wrong = "; ".join(f"{'.'.join(map(str, each['loc']))}: {each['msg']}" for each in exc.errors()[:4])
            msg = f"This does not fit: {wrong}"
            raise HeinzelError(msg) from None
        found = compare(self._crud, self._session, days=asked.days, kind=asked.kind, but=self._turn)
        return found.model_dump_json(exclude_none=True)


__all__ = [
    "DAYS",
    "ENOUGH",
    "MOST_DAYS",
    "NAME",
    "TURNS_SAY",
    "TurnsAlike",
    "TurnsCompared",
    "TurnsTool",
    "compare",
    "compared",
]

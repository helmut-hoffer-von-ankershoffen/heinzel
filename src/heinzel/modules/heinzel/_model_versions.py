"""Which version of a model a job is held to, what is higher than it, and which ones are gone (ADR 0256).

Versions are compared as numbers: 5.10 is higher than 5.6. A date in an id belongs to its version. Which models are
there hz knows from the list of the AI in use, and from an answer that there is no such model; it never asks a model
to find out. An outage, a limit or a missing sign-in says nothing about a model.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._model_names",
    "heinzel.modules.heinzel._talk_model",
]

import contextlib
import json
import re
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final, Literal, cast

from heinzel import HeinzelError
from heinzel.kernel.ai._ai_models import ModelOffer
from heinzel.modules.heinzel._model_names import remember, seen, title_of
from heinzel.modules.heinzel._talk_model import claude_offers
from heinzel.services.core._durable_state import load

if TYPE_CHECKING:
    from heinzel.modules.heinzel._turn_use import TurnMeter
    from heinzel.spec._ai_model_types import Level as Tier

FAMILIES: Final = ("haiku", "sonnet", "opus", "fable")
"""Claude's families from the smallest to the strongest."""
_TIERS: Final[tuple["Tier", ...]] = ("low", "medium", "high")
_DATE: Final = re.compile(r"[-@._]?(?<!\d)20\d{2}-?\d{2}-?\d{2}(?!\d)|-v\d+:\d+$|[-_](?:latest|newest)$")
_NUMBER: Final = re.compile(r"(?<!\d)\d{1,4}(?!\d)(?:[.-]\d{1,2}(?![\da-z]))*")
_BUILD: Final = re.compile(r"[-@]\d{3,4}(?![\da-z])")
"""A short date or a build behind a version, as in `gpt-4-0613` and `gemini-2.0-flash-001`."""
_GONE: Final = "models-gone.json"
_ANSWERED: Final = "models-answered.json"
_NOT_WHOLE: Final = ("showing the", "offers skipped", "only the first")
"""What the note beside a plugin's list says when models may be missing on it that are there (`list_offers`)."""
_AGAIN: Final = timedelta(days=7)
"""After so long hz asks for a model once more that was not there: a right to it may have come back."""
_LOOKS: Final = 5
_WAIT: Final = 0.2

How = Literal["same", "higher", "stronger", "lower", "unknown"]
"""What stands in for a version: itself, a higher one, a stronger family, a lower one, or one hz can't compare."""


@dataclass(frozen=True, slots=True)
class Version:
    """A model's family, and its number as numbers; none where its name holds none."""

    family: str
    number: tuple[int, ...]


@dataclass(frozen=True, slots=True)
class StandIn:
    """The model a job runs on, and how it compares with the one that was chosen."""

    offer: ModelOffer
    how: How


def version_of(model: str) -> Version:
    """`claude-opus-5-6-20261001` is version 5.6 of `opus`, `gpt-5.10-mini` version 5.10 of `gpt-#-mini`."""
    name = _DATE.sub("", model.casefold().rsplit("/", 1)[-1])
    found = _NUMBER.search(name)
    number = tuple(int(each) for each in re.split(r"[.-]", found[0])) if found is not None else ()
    while len(number) > 1 and number[-1] == 0:
        number = number[:-1]
    claude = next((each for each in FAMILIES if re.search(rf"(?<![a-z]){each}(?![a-z])", name)), None)
    if claude is not None:
        return Version(claude, number)
    return Version(name if found is None else f"{name[: found.start()]}#{_BUILD.sub('', name[found.end() :])}", number)


def _order(offer: ModelOffer) -> tuple[bool, tuple[int, ...], int]:
    """The lowest version first; one without a number is the newest of its family, so it comes last."""
    number = version_of(offer.id).number
    return not number, number, len(offer.id)


def _strongest(offers: Sequence[ModelOffer]) -> ModelOffer:
    return max(offers, key=lambda each: _order(each)[:2])


def _of(offers: Sequence[ModelOffer], family: str) -> list[ModelOffer]:
    return [each for each in offers if version_of(each.id).family == family]


def _another_claude(family: str, usable: Sequence[ModelOffer]) -> StandIn | None:
    """The lowest version of the next stronger family; where none is stronger, the newest of the nearest below."""
    at = FAMILIES.index(family)
    if stronger := next(filter(None, (_of(usable, each) for each in FAMILIES[at + 1 :])), None):
        return StandIn(min(stronger, key=_order), "stronger")
    weaker = next(filter(None, (_of(usable, each) for each in reversed(FAMILIES[: at + 1]))), None)
    return StandIn(_strongest(weaker), "lower") if weaker else None


def _another_marked(tier: "Tier", family: str, usable: Sequence[ModelOffer]) -> StandIn | None:
    """The same for an AI whose families hz knows only by the level each is marked with."""
    marked = {each.level: each for each in reversed(usable) if each.level is not None}
    if (found := marked.get(tier)) is not None and version_of(
        found.id
    ).family != family:  # its AI has another name for the same strength
        return StandIn(found, "unknown")
    at = _TIERS.index(tier)
    if stronger := next(filter(None, (marked.get(each) for each in _TIERS[at + 1 :])), None):
        return StandIn(min(_of(usable, version_of(stronger.id).family), key=_order), "stronger")
    if own := _of(usable, family):
        return StandIn(_strongest(own), "lower")
    weaker = next(filter(None, (marked.get(each) for each in reversed(_TIERS[:at]))), None)
    return StandIn(weaker, "lower") if weaker is not None else None


def stands_in(
    model: str, tier: "Tier | None", offers: Sequence[ModelOffer], usual: str | None = None
) -> StandIn | None:
    """What a job runs on that was given `model`; None where nothing of this AI can be compared with it.

    The same version first, then the next higher one of its family, then the lowest version of the next stronger
    family. Only where nothing higher is there, the nearest one below, and whoever asks says so. `tier`: how its AI
    marked it, for families hz doesn't know the order of; `usual`: the one for the middle, where even that is unknown.
    """
    if (exact := next((each for each in offers if model == each.id or model in each.aliases), None)) is not None:
        return StandIn(exact, "same")
    usable, was = [each for each in offers if each.tools and each.available], version_of(model)
    own = sorted(_of(usable, was.family), key=_order)
    if was.number and (same := next((each for each in own if version_of(each.id).number == was.number), None)):
        return StandIn(same, "same")
    if higher := [each for each in own if not (number := version_of(each.id).number) or number > was.number]:
        return StandIn(higher[0], "higher")
    if was.family in FAMILIES:
        other = _another_claude(was.family, usable)
    elif tier is not None:
        other = _another_marked(tier, was.family, usable)
    else:
        other = StandIn(_strongest(own), "lower") if own else None
    if other is not None:
        return other
    found = next((each for each in usable if each.id == usual), None)
    return StandIn(found, "unknown") if found is not None else None


# Which ones are gone --------------------------------------------------------------------------------------------------


def _kept(folder: Path, name: str = _GONE) -> dict[str, dict[str, str]]:
    """What stands in one of the two files: for each way to the AI, something about its models.

    Raises:
        HeinzelError: If the file is there but can't be read now; then nothing is written over it.
    """
    return load(folder / name, "the list of models", _parsed, dict[str, dict[str, str]])


def _parsed(text: str) -> dict[str, dict[str, str]]:
    ways = cast("dict[object, object]", json.loads(text)).items()
    return {
        str(way): {str(model): str(at) for model, at in cast("dict[object, object]", models).items()}
        for way, models in ways
        if isinstance(models, dict)
    }


def _known(folder: Path, access: str, name: str = _GONE) -> dict[str, str]:
    """As `_kept`, of one way; what can't be read now is not known, and a turn goes on without it."""
    with contextlib.suppress(HeinzelError):
        return _kept(folder, name).get(access, {})
    return {}


def gone(folder: Path | None, access: str | None, now: datetime | None = None) -> frozenset[str]:
    """The models of this way to the AI that answered lately that there is no such model."""
    if folder is None or access is None:
        return frozenset()
    since, found = (now or datetime.now(UTC)) - _AGAIN, set[str]()
    for model, at in _known(folder, access).items():
        with contextlib.suppress(ValueError, TypeError):
            if datetime.fromisoformat(at) > since:
                found.add(model)
    return frozenset(found)


def _write(folder: Path, kept: dict[str, dict[str, str]], name: str = _GONE) -> None:
    with contextlib.suppress(OSError):  # the next answer says it again
        folder.mkdir(parents=True, exist_ok=True, mode=0o700)
        fresh = folder / f".{name}.new"
        fresh.write_text(json.dumps(kept), encoding="utf-8")
        fresh.replace(folder / name)


def note_gone(folder: Path | None, access: str, model: str, meter: "TurnMeter | None" = None) -> None:
    """Keep that the AI knows no such model; `meter`: of the turn that asked, which learns of it."""
    if folder is None:
        return
    if meter is not None:
        meter.gone = model
    with contextlib.suppress(HeinzelError):  # the next answer says it again
        kept = _kept(folder)
        kept.setdefault(access, {})[model] = datetime.now(UTC).isoformat()
        _write(folder, kept)


def note_there(folder: Path | None, access: str, model: str | None) -> None:
    """Keep that a model has answered, so it is there again."""
    if folder is None or model is None:
        return
    with contextlib.suppress(HeinzelError):  # as above
        kept = _kept(folder)
        if there := {model, version_of(model).family} & kept.get(access, {}).keys():
            kept[access] = {each: at for each, at in kept[access].items() if each not in there}
            _write(folder, kept)


def note_answer(folder: Path | None, access: str, asked: str | None, model: str | None) -> None:
    """Keep which model answered when `asked` was asked for; None: the one the AI takes by itself.

    Only what answers to the name of its family is what that name means now: a version some job is held to says
    nothing about it.
    """
    if folder is None or model is None:
        return
    note_there(folder, access, model)
    was = version_of(asked) if asked is not None else None
    if was is None or (not was.number and was.family == version_of(model).family):
        remember(folder, model)
    with contextlib.suppress(HeinzelError):  # as above
        kept = _kept(folder, _ANSWERED)
        if asked is not None and kept.get(access, {}).get(asked) != model:
            kept.setdefault(access, {})[asked] = model
            _write(folder, kept, _ANSWERED)


def answers(folder: Path | None, access: str | None) -> dict[str, str]:
    """For each model that was asked for on this way to the AI, the one that answered last."""
    return _known(folder, access, _ANSWERED) if folder is not None and access is not None else {}


def untagged(one: str, other: str) -> str:
    """`qwen3:8b` as `qwen3` where the other name has no tag: a server may leave out which build it is, or add it."""
    return one if ":" in _DATE.sub("", other) else _DATE.sub("", one).partition(":")[0]


def another(asked: str, answered: str) -> bool:
    """Whether another model answered than was asked for, as far as their names tell.

    A family's name alone is answered by any version of it. Of an AI with names of its own hz says nothing where both
    don't begin alike: one may be only what a server calls the other.
    """
    was, now = version_of(untagged(asked, answered)), version_of(untagged(answered, asked))
    if was == now or not now.number:
        return False
    if was.family in FAMILIES:
        return now.family in FAMILIES and (bool(was.number) or was.family != now.family)
    return bool(was.number) and re.split(r"[^a-z]", was.family)[0] == re.split(r"[^a-z]", now.family)[0]


def says_no_such_model(status: object, body: object, model: str) -> bool:
    """Whether an error means that there is no such model, and not that a server or an address is missing."""
    said = str(body or "").casefold()
    return status == 404 and (model.casefold() in said or "model_not_found" in said)  # noqa: PLR2004


def noting(
    folder: Path | None, access: str, asked: str, meter: "TurnMeter"
) -> tuple[Callable[[str], None], Callable[[str | None], None]]:
    """What a turn on a plugin's AI calls: when there is no such model, and with the one that answered."""
    return partial(note_gone, folder, access, meter=meter), partial(note_answer, folder, access, asked)


def claude_watched[**P, R](
    execute: Callable[P, R], folder: Path | None, access: str, model: str | None, meter: "TurnMeter | None" = None
) -> Callable[P, R]:
    """`execute` for the bridge to Claude Code, which notes when it answers that there is no such `model`."""
    if folder is None or model is None:
        return execute

    def watched(*args: P.args, **kwargs: P.kwargs) -> R:
        outcome = execute(*args, **kwargs)
        for line in str(getattr(outcome, "stdout", "")).splitlines()[-5:]:
            with contextlib.suppress(ValueError):
                row: Any = json.loads(line)
                if isinstance(row, dict) and _no_such_model(cast("dict[str, object]", row)):
                    note_gone(folder, access, model, meter)
        return outcome

    return watched


def _no_such_model(row: dict[str, object]) -> bool:
    """A closing line of Claude Code that ended on the answer 404: it asks its maker for nothing but the model."""
    return row.get("type") == "result" and row.get("is_error") is True and str(row.get("api_error_status")) == "404"


# What there is for a job ----------------------------------------------------------------------------------------------


def by_version() -> bool:
    """Whether the bridge to Claude Code takes one version by its name; one of before the update takes a family."""
    from heinzel.kernel import _claude_code  # noqa: PLC0415 - only on its path

    return hasattr(_claude_code, "takes_model")


def claude_job_offers(folder: Path | None, access: str, held: str | None = None) -> list[ModelOffer]:
    """Claude Code's models by their versions, as far as hz has heard them; `held`: the one a job is held to.

    A family no answer has come from yet stands there by its name alone: Claude Code runs the newest one then.
    """
    known, away = seen(folder) if folder is not None else {}, gone(folder, access)
    heard = sorted({*answers(folder, access).values()}, key=lambda each: version_of(each).number)
    found = list[ModelOffer]()
    for offer in claude_offers(folder):
        exact = known.get(offer.id)
        newest = version_of(exact).number if exact is not None else ()
        higher = [each for each in heard if version_of(each).number > newest]  # it answered by its number alone
        there = [
            offer.model_copy(update={"id": each, "title": title_of(each), "aliases": [offer.id]})
            for each in dict.fromkeys([exact, held, *higher])
            if each is not None and each not in away and version_of(each).family == offer.id and version_of(each).number
        ]
        numbers = set[tuple[int, ...]]()
        for each in there:  # one version once, also with another date
            if (number := version_of(each.id).number) not in numbers:
                found.append(each if each.id == exact else each.model_copy(update={"aliases": []}))
                numbers.add(number)
        if (exact is None or exact in away) and offer.id not in away:
            found.append(offer.model_copy(update={"title": title_of(offer.id)}))
    return found


def sure_offers(
    read: Callable[[], tuple[list[ModelOffer], str]], folder: Path | None, access: str, held: str | None, title: str
) -> list[ModelOffer]:
    """What a plugin offers for a job, without what is gone; `read` asks for its list.

    With a list that is not whole, only a higher version of its own family takes the place of a model that is gone by
    the AI's own answer: another family may be dearer than what hz can't see.

    Raises:
        HeinzelError: If `held` is not on it, and hz can't be sure that the list is the one of today, and whole.
    """
    away = gone(folder, access)
    offers, note = read()
    for _ in range(_LOOKS):
        if held is None or "being read again" not in note or held in {e.id for e in offers} - away:
            break
        time.sleep(_WAIT)
        offers, note = read()
    there = [each for each in offers if each.id not in away]
    if held is None or (offers and not any(each in note for each in _NOT_WHOLE)):
        return there
    if held in away:
        found = stands_in(held, None, there)
        if found is None or found.how not in {"same", "higher"}:
            msg = (
                f"{title} is gone, and hz can't read now all the models this AI has, so it doesn't guess which one "
                "takes over: the next run tries again"
            )
            raise HeinzelError(msg)
    elif all(version_of(each.id) != version_of(held) for each in there):
        msg = (
            f"hz can't read now which models this AI has, so it doesn't guess: the job stays on {title}, and its next "
            "run tries again"
        )
        raise HeinzelError(msg)
    return there


def marked_for_jobs(
    marked: "Mapping[Tier, str]", offers: Sequence[ModelOffer], away: frozenset[str] | None = None
) -> "dict[Tier, str]":
    """The model of each level as `offers` name it, and the next higher one for one that is gone.

    `away`: only these are looked at, and every other one keeps its name.
    """
    found = dict(marked)
    for tier, model in marked.items():
        if away is None or model in away:
            other = stands_in(model, tier, offers)
            found[tier] = other.offer.id if other is not None else model
    return found


__all__ = [
    "FAMILIES",
    "How",
    "StandIn",
    "Version",
    "another",
    "answers",
    "by_version",
    "claude_job_offers",
    "claude_watched",
    "gone",
    "marked_for_jobs",
    "note_answer",
    "note_gone",
    "note_there",
    "noting",
    "says_no_such_model",
    "stands_in",
    "sure_offers",
    "untagged",
    "version_of",
]

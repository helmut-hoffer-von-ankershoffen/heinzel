"""Does a gate refuse what it cannot read? Does an answer that failed once come back? (the tables in tests/unit/gates)

The most harmful kind of finding of December 2026 was a gate that took absence, an error, odd input or a cancelled or
older run for a pass (28 findings, 18 blocking). `assert_fails_closed` feeds all of that to one gate:

    Gate(release_base.gate_passed, ask=..., good=..., parts=[("jobs", 0, "conclusion")], refused=lambda a: a is None)

`good` makes evidence the gate passes on, so a case that refuses everything proves nothing and fails. Then each of
`parts` is replaced by every value of ODD and taken away, each of `sources` also fails like `gh` and the network do,
each of `runs` becomes a cancelled, skipped, unfinished or other run, and `also` adds what only this gate knows.
Refused means: it raises `refusal`, its answer satisfies `refused`, or the failure of a source comes out unchanged. Any
other exception is a bare crash. A caller that catches broadly could go on after it, so it counts as a hole, unless
`crash` says why nobody does.
"""

import copy
import dataclasses
import http.client
import importlib.util
import inspect
import json
import re
import subprocess
import sys
import tempfile
import types
import urllib.error
from collections.abc import Callable, Iterator, Mapping, Sequence
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[1]

type Way = tuple[Any, ...]
"""Where a part of the evidence is: keys, indexes and field names, one after the other. `()` is all of it."""


class _Gone:
    def __repr__(self) -> str:
        return "gone"


GONE = _Gone()


class Case(dict[Any, Any]):
    """What a case hands to its gate by name, or what GitHub answers by path: a key of it is `GONE`, never missing."""


ODD: Mapping[str, Any] = {
    "nothing": None,
    "an empty text": "",
    "an empty object": {},
    "an empty list": [],
    "another type": object(),
    "not a number": float("nan"),
    "minus one": -1,
    "a truncated answer": '{"accepted": tr',
}
"""What arrives instead of an answer. `missing` (the key is not there) is added wherever there is a key."""


def http_error(code: int, reason: str) -> urllib.error.HTTPError:
    """An answer of GitHub that is an error, already closed: an open one warns when it is thrown away."""
    error = urllib.error.HTTPError("https://api.github.com/x", code, reason, http.client.HTTPMessage(), None)
    error.close()
    return error


def failures() -> dict[str, Exception]:
    """How `gh` and the network fail; new ones each time, because a traceback sticks to an exception."""
    return {
        "no network": OSError("the network is unreachable"),
        "a time limit": TimeoutError("timed out"),
        "gh fails": subprocess.CalledProcessError(1, ["gh", "api"], stderr="HTTP 502"),
        "gh hangs": subprocess.TimeoutExpired(["gh", "api"], 30),
        "a server error": http_error(502, "Bad Gateway"),
        "a cut connection": http.client.IncompleteRead(b"{"),
        "no JSON": json.JSONDecodeError("Expecting value", "<html>", 0),
    }


ENDED = ("cancelled", "skipped", "stale", "neutral", "timed_out", "action_required", "startup_failure", "failure")
UNFINISHED = ("queued", "waiting", "in_progress")

CRASHES = (TypeError, KeyError, IndexError, AttributeError, ValueError)
"""What Python raises over an answer of the wrong shape."""
TOO_BROAD = (Exception, BaseException, TypeError, KeyError, IndexError, LookupError, AttributeError, AssertionError)
"""Never a gate's own refusal: these are crashes."""


@dataclasses.dataclass(frozen=True, kw_only=True)
class Gate:
    """One function that decides, and what it must refuse."""

    function: Callable[..., Any]
    ask: Callable[..., Any]
    """Calls the gate with the evidence and a `SimpleNamespace` of a new folder `tmp` and `patch` (a MonkeyPatch)."""
    good: Callable[[], Any]
    parts: Sequence[Way] = ()
    sources: Sequence[Way] = ()
    runs: Sequence[Way] = ()
    also: Mapping[str, tuple[Way, Any]] = dataclasses.field(default_factory=dict[str, tuple[Way, Any]])
    refusal: type[Exception] | tuple[type[Exception], ...] = ()
    refused: Callable[[Any], bool] = lambda answer: answer is False or answer is None
    crash: str = ""
    """Why an answer of the wrong shape may crash this gate: nobody catches it and goes on."""
    fine: Mapping[str, str] = dataclasses.field(default_factory=dict[str, str])
    """Bad evidence this gate may pass, by its label or its part, with the reason."""


def ids(cases: Sequence[Any]) -> list[str]:
    """A name for each case: module and function, numbered from the second one of a function on."""
    names = [f"{case.function.__module__.removeprefix('fail_closed_')}-{case.function.__qualname__}" for case in cases]
    return [f"{name}-{names[:i].count(name) + 1}" if name in names[:i] else name for i, name in enumerate(names)]


def script(name: str) -> Any:
    """`scripts/NAME.py`, which is no package, loaded once."""
    known = f"fail_closed_{name}"
    if known not in sys.modules:
        spec = importlib.util.spec_from_file_location(known, ROOT / "scripts" / f"{name}.py")
        assert spec
        assert spec.loader
        module = importlib.util.module_from_spec(spec)
        sys.modules[known] = module
        with pytest.MonkeyPatch.context() as patch:
            patch.syspath_prepend(str(ROOT))  # some of them import each other as `scripts.NAME`
            spec.loader.exec_module(module)
    return sys.modules[known]


def inner(outer: Callable[..., Any], name: str, **around: Any) -> Any:
    """The function `name` defined inside `outer`, with `around` as what it reads from there.

    A gate inside another function can then be asked alone; what the case leaves out is unset, and reading it fails.
    """
    whole = inspect.unwrap(getattr(outer, "__func__", outer))
    waiting = [whole.__code__]
    while waiting:
        code = waiting.pop()
        for one in code.co_consts:
            if isinstance(one, types.CodeType):
                if one.co_name == name:
                    if unknown := set(around) - set(one.co_freevars):
                        pytest.fail(f"{one.co_qualname} reads no {', '.join(sorted(unknown))} from around it")
                    cells = [
                        types.CellType(around[free]) if free in around else types.CellType() for free in one.co_freevars
                    ]
                    return types.FunctionType(one, whole.__globals__, name, None, tuple(cells))
                waiting.append(one)
    pytest.fail(f"{whole.__qualname__} has no function {name} inside")


def give(answer: Any) -> Any:
    """The answer of a source, or its failure."""
    if isinstance(answer, BaseException):
        raise answer
    return answer


def reading(answers: Mapping[str, Any]) -> Callable[..., Any]:
    """A reader of GitHub over `answers`; a path it does not know is a mistake of the case."""

    def read(path: str, *_args: Any, **_named: Any) -> Any:
        for known in (path, path.split("?", maxsplit=1)[0]):
            if known in answers:
                return give(answers[known])
        if re.match(r"actions/runs/\d+", path):
            return None  # a run nobody knows: the case asked for another one than its gate should
        pytest.fail(f"the case has no answer for {path}")

    return read


def changed(evidence: Any, way: Way, value: Any) -> Any:
    """A copy of the evidence with one part replaced, or taken away (`GONE`)."""
    if not way:
        return value
    first, rest = way[0], way[1:]
    if isinstance(evidence, Mapping):
        named = isinstance(evidence, Case)
        new: Any = type(evidence)(evidence) if named else dict(evidence)
        if value is GONE and not rest and not named:
            del new[first]
        else:
            new[first] = changed(evidence.get(first), rest, value)
        return new
    if isinstance(evidence, (list, tuple)):
        new = list(evidence)
        if value is GONE and not rest:
            del new[first]
        else:
            new[first] = changed(evidence[first], rest, value)
        return type(evidence)(new)
    if dataclasses.is_dataclass(evidence) and not isinstance(evidence, type):
        return dataclasses.replace(evidence, **{first: changed(getattr(evidence, first), rest, value)})
    new = copy.copy(evidence)
    object.__setattr__(new, first, changed(getattr(evidence, first), rest, value))
    return new


def found(evidence: Any, way: Way) -> Any:
    """The part of the evidence at `way`."""
    for step in way:
        evidence = evidence[step] if isinstance(evidence, (Mapping, list, tuple)) else getattr(evidence, step)
    return evidence


def _named(way: Way) -> str:
    return ".".join(str(step) for step in way) or "all of it"


def _run_changes(run: Mapping[str, Any]) -> dict[str, dict[str, Any]]:
    changes: dict[str, dict[str, Any]] = {f"a run that ended {end}": {"conclusion": end} for end in ENDED}
    changes |= {f"a run still {state}": {"status": state, "conclusion": None} for state in UNFINISHED}
    changes["a finished run without a conclusion"] = {"conclusion": None}
    if "id" in run:
        changes["an older run"] = {"id": run["id"] - 1}
        changes["a newer run"] = {"id": run["id"] + 1}
    if "head_sha" in run:
        changes["a run of another commit"] = {"head_sha": "9" * 40}
    return changes


def bad(gate: Gate) -> Iterator[tuple[str, str, Any]]:
    """Every bad evidence of a gate: which part, what is wrong with it, and the evidence."""
    good = gate.good()
    for way in dict.fromkeys((*gate.parts, *gate.sources)):
        now = found(good, way)
        for label, value in ODD.items():
            if type(value) is not type(now) or value != now:
                yield _named(way), label, changed(gate.good(), way, value)
        holder = found(good, way[:-1]) if way else None
        if isinstance(holder, (Mapping, list)) and not isinstance(holder, Case):
            yield _named(way), "missing", changed(gate.good(), way, GONE)
    for way in gate.sources:
        for label, failure in failures().items():
            yield _named(way), label, changed(gate.good(), way, failure)
    for way in gate.runs:
        run = found(good, way)
        for label, change in _run_changes(run).items():
            yield _named(way), label, changed(gate.good(), way, {**run, **change})
    for label, (way, value) in gate.also.items():
        yield _named(way), label, changed(gate.good(), way, value)


def _failed(evidence: Any, seen: int = 0) -> list[BaseException]:
    if isinstance(evidence, BaseException):
        return [evidence]
    inside = list(evidence.values()) if isinstance(evidence, Mapping) else evidence
    if seen > 4 or not isinstance(inside, (list, tuple)):
        return []
    return [failure for one in inside for failure in _failed(one, seen + 1)]


def _asked(gate: Gate, evidence: Any) -> Any:
    with tempfile.TemporaryDirectory(prefix="hz-gate-") as folder, pytest.MonkeyPatch.context() as patch:
        return gate.ask(evidence, SimpleNamespace(tmp=Path(folder).resolve(), patch=patch))


def _outcome(gate: Gate, evidence: Any, refusals: tuple[type[Exception], ...]) -> str | None:
    """What the gate did wrong with bad evidence; None when it refused."""
    try:
        answer = _asked(gate, evidence)
    except refusals:
        return None
    except Exception as exc:  # noqa: BLE001 - judged here
        if any(exc is failure for failure in _failed(evidence)):
            return None  # the source's own failure, which every caller of a source knows
        if gate.crash and isinstance(exc, CRASHES):
            return None
        return f"crashes with {type(exc).__name__}: {str(exc)[:80]}"
    return None if gate.refused(answer) else f"passes: {str(answer)[:80]}"


def _unproven(gate: Gate, refusals: tuple[type[Exception], ...]) -> str | None:
    """Why the case proves nothing: its refusal is a crash, or the gate refuses its good evidence."""
    if broad := [one.__name__ for one in refusals if one in TOO_BROAD]:
        return f"{', '.join(broad)} is a crash, not a refusal of its own"
    try:
        answer = _asked(gate, gate.good())
    except Exception as exc:  # noqa: BLE001 - reported
        return f"refuses the good evidence of its case: {type(exc).__name__}: {exc}"
    return f"refuses the good evidence of its case: {answer!r}" if gate.refused(answer) else None


def holes(gate: Gate) -> list[str]:
    """What the gate passes or crashes on; empty when it fails closed."""
    name = getattr(gate.function, "__qualname__", str(gate.function))
    refusals = gate.refusal if isinstance(gate.refusal, tuple) else (gate.refusal,)
    if (unproven := _unproven(gate, refusals)) is not None:
        return [f"{name}: {unproven}"]
    problems: list[str] = []
    unused = set(gate.fine)
    for part, label, evidence in bad(gate):
        if (problem := _outcome(gate, evidence, refusals)) is None:
            continue
        what = f"{part}: {label}"
        known = {part, what} & set(gate.fine)
        unused -= known
        if not known:
            problems.append(f"{name}, {what}: {problem}")
    return problems + [f"{name}: `fine` names {one!r}, which it refuses" for one in sorted(unused)]


def assert_fails_closed(gate: Gate) -> None:
    """The gate passes its good evidence and refuses every bad one."""
    if problems := holes(gate):
        pytest.fail("\n".join(problems[:40]) + (f"\n... and {len(problems) - 40} more" if len(problems) > 40 else ""))


# ---------------------------------------------------------------------------------------- what is remembered


@dataclasses.dataclass(frozen=True, kw_only=True)
class Kept:
    """One answer that is remembered, and how its source fails."""

    function: Callable[..., Any]
    ask: Callable[..., Any]
    """Asks once: gets the source (call it for its answer) and the same namespace as a gate, kept for all tries."""
    good: Any
    wanted: Callable[[Any], bool]
    """Whether the answer is the good one."""
    failures: Callable[[], Mapping[str, Any]] = failures
    """What the source does the first time: raise an exception, or answer this instead."""
    later: Callable[[Any], None] = lambda _world: None
    """Lets the time pass after which the next try is due; the same as in use, not longer."""
    forget: Callable[[], None] = lambda: None
    """Empties the memory between two failures of the case."""


def kept_failures(kept: Kept) -> list[str]:
    """The failures after which the next try does not succeed; empty when none is kept for good."""
    name = getattr(kept.function, "__qualname__", str(kept.function))
    problems = []
    for label, failure in kept.failures().items():
        calls: list[Any] = []

        def source(*_args: Any, _failure: Any = failure, _calls: list[Any] = calls, **_named: Any) -> Any:
            _calls.append(None)
            return give(_failure if len(_calls) == 1 else kept.good)

        with tempfile.TemporaryDirectory(prefix="hz-kept-") as folder, pytest.MonkeyPatch.context() as patch:
            world = SimpleNamespace(tmp=Path(folder).resolve(), patch=patch, now=0.0)
            kept.forget()
            try:
                first: Any = kept.ask(source, world)
            except Exception as exc:  # noqa: BLE001 - the first try may fail in any way
                first = exc
                if isinstance(exc, urllib.error.HTTPError):
                    exc.close()
            if not calls:
                problems.append(f"{name}: the case never asks its source")
                continue
            if not isinstance(first, Exception) and kept.wanted(first):
                problems.append(f"{name}, {label}: the first try did not fail: {first!r}")
                continue
            kept.later(world)
            try:
                second: Any = kept.ask(source, world)
            except Exception as exc:  # noqa: BLE001 - that is the finding
                second = exc
            if isinstance(second, Exception) or not kept.wanted(second):
                asked = "asked again" if len(calls) > 1 else "never asked again"
                problems.append(f"{name}, {label}: still {second!r:.120} on the next try ({asked})")
    kept.forget()
    return problems


def assert_failure_not_kept(kept: Kept) -> None:
    """One failure of the source, then a good answer: the next try succeeds."""
    if problems := kept_failures(kept):
        pytest.fail("\n".join(problems))

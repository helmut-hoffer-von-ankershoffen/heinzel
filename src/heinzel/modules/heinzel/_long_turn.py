"""A person's own chat turn, which ends with an answer whatever stopped its work.

`run_turn` drives the work with one request and the last minute kept back. When a bound ends the work, the model gets
that request, without any tool, to say what is done and what is left. When it can't answer (the token cap that guards
money, a failing provider, no valid answer in time), hz writes the closing answer from its own record of the turn.
Once a tool has run, a question of authority still ends without an answer: the caller decides, as before.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._ai_failed",
    "heinzel.modules.heinzel._answer_limits",
    "heinzel.modules.heinzel._answer_said",
    "heinzel.modules.heinzel._call_id",
    "heinzel.modules.heinzel._plugin_turn",
    "heinzel.modules.heinzel._reply_shown",
    "heinzel.modules.heinzel._turn_done",
]

import asyncio
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Any

from pydantic import JsonValue
from pydantic_ai import Conversation, Tool
from pydantic_ai.capabilities import AbstractCapability
from pydantic_ai.messages import repair_messages
from pydantic_ai.models import Model

from heinzel import HeinzelError
from heinzel.kernel import ModelUnavailableError, SubscriptionUsageLimitError
from heinzel.kernel._claude_code import Denial, SubscriptionDeniedError
from heinzel.kernel.ai._ai_models import PluginModelError
from heinzel.modules.heinzel._ai_failed import why_it_failed
from heinzel.modules.heinzel._answer_limits import counted
from heinzel.modules.heinzel._answer_said import answer_of
from heinzel.modules.heinzel._call_id import SaysWhichCall
from heinzel.modules.heinzel._engine import EngineCheckpoint, EngineResult, Outcome, TurnDeps, TurnLimits, run_turn
from heinzel.modules.heinzel._key_limit import LimitReachedError
from heinzel.modules.heinzel._plugin_turn import PluginTurnGuard, TurnNoLongerHoldsError
from heinzel.modules.heinzel._reply_shown import ReplyShown
from heinzel.modules.heinzel._side_by_side import ALONE, Group
from heinzel.modules.heinzel._turn_bounds import Did, RequestTimedOutError, TurnBounds, reopen
from heinzel.modules.heinzel._turn_done import UNNAMED, in_words, quoted
from heinzel.modules.heinzel._turn_pace import TurnPace
from heinzel.modules.heinzel._turn_stop import HALTS, TurnWork
from heinzel.modules.heinzel._turn_talk import Prompt
from heinzel.modules.heinzel._turn_words import STATUS, Step, TurnEnding, closing_text, plain, reason_of, unknown_text

_PROVIDER = frozenset(
    {
        Denial.TIMEOUT,
        Denial.PROCESS_FAILED,
        Denial.OUTPUT_INVALID,
        Denial.CLI_ERROR,
        getattr(Denial, "TOO_LONG", None),
    }
)
"""What a Claude Code that failed to answer says; every other refusal is about whether the turn may run at all.

An hz up to 0.9.98 that has replaced its files holds the reasons it had, without the one for a long conversation."""
_UNANSWERED: frozenset[TurnEnding | None] = HALTS.union(("tokens", "provider"))
"""The endings after which the model gets no request for a closing answer."""
_LET_GO = 1.0
"""How long a stopped model request may take to end before the turn closes without it, in seconds."""
_CLOSING = (
    "This turn ends now because {reason}. No tool can be called any more. Answer the person in `report`, in plain "
    "words, in the language of this turn's message or the one it asks for, not in that of what you read; if it is too "
    "short to tell, in the one hz named beside it: what is done, what is still open and what you would do next. "
    "Claim nothing that the results above do not show. The person can tell you to go on."
)


@dataclass(frozen=True, slots=True)
class LongTurn:
    """How a turn ended: the model's typed answer, or none when hz writes it, and what ended the work early."""

    result: EngineResult | None
    ending: TurnEnding | None = None
    problem: str = ""
    written: str = ""
    """What the person had already read of an answer that was stopped in the middle."""
    limit: LimitReachedError | None = None
    """The person's limit in dollars that ended it."""

    @property
    def outcome(self) -> Outcome | None:
        """The answer the model gave, if it gave a valid one."""
        return self.result.outcome if self.result is not None else None

    def said(self) -> dict[str, Any]:
        """What the reply keeps of its end: `status`, and when the work was not finished `ending` and what was wrong."""
        if self.ending is None:
            return {"status": "completed"}
        limit = self.limit.setting if self.limit is not None else None
        return {"status": STATUS[self.ending], "ending": self.ending, "limit": limit, "problem": self.problem}


def _provider_failed(error: HeinzelError) -> bool:
    """Whether the AI failed to answer; False for whatever says the turn may no longer run."""
    if isinstance(error, SubscriptionDeniedError):
        return error.reason in _PROVIDER
    return isinstance(
        error, (PluginModelError, ModelUnavailableError, SubscriptionUsageLimitError, RequestTimedOutError)
    ) and not isinstance(error, TurnNoLongerHoldsError)


def _why(result: EngineResult, bounds: TurnBounds, limits: TurnLimits) -> TurnEnding:
    if bounds.looped:
        return "loop"
    if result.status == "timeout":
        return "time"
    if result.status != "budget":
        return "provider"
    usage = result.conversation.usage
    if limits.total_tokens is not None and counted(limits, usage) >= limits.total_tokens:
        return "tokens"
    return "requests" if usage.requests >= limits.requests else "calls"


@dataclass
class _Saved:
    """The turn's checkpoints; the last one is all that is left of work that was cut off."""

    sink: Callable[[EngineCheckpoint], None]
    last: EngineCheckpoint | None = None
    offset: int = 0
    closed: bool = False

    def keep(self, item: EngineCheckpoint) -> None:
        """Save one checkpoint under the turn's next number, unless the turn has its answer already."""
        if self.closed:
            return
        self.last = replace(item, step=item.step + self.offset)
        self.sink(self.last)


async def _ended(task: "asyncio.Task[EngineResult]", work: TurnWork) -> EngineResult | None:
    """What an ended task leaves: its result, or None when it was cut off.

    Raises:
        asyncio.CancelledError: If the process gives the turn up from outside.
    """
    # A model process that won't end must not hold a stopped turn's answer up; its own deadline ends it.
    await asyncio.wait({task}, timeout=_LET_GO if work.halted else _LET_GO * 10)
    return None if not task.done() or task.cancelled() else task.result()


async def run_long_turn(  # noqa: PLR0913 - the engine's own inputs, the pace and the way to stop
    model: Model,
    deps: TurnDeps,
    prompt: Prompt,
    *,
    instructions: str,
    pace: TurnPace,
    work: TurnWork,
    limits: TurnLimits,
    checkpoint: Callable[[EngineCheckpoint], None],
    dispatch: Callable[[str, dict[str, JsonValue]], str] | None,
    capabilities: Sequence[AbstractCapability[TurnDeps]],
    tools: Sequence[Tool[Any]],
    did: Did,
    group: Callable[[str, Mapping[str, object]], Group] = lambda _tool, _arguments: ALONE,
    spent: float = 0.0,
    conversation: Conversation | None = None,
) -> LongTurn:
    """Run the work inside `work.watching`, then the closing answer if a bound ended it.

    `spent` seconds of its time are gone already, `did` says what a call did, and `group` which others it may run beside
    another one. `conversation` is what a turn that goes on after a restart had said and heard before it.

    Raises:
        HeinzelError: If the turn may no longer run after one of its tools has.
    """
    bounds = TurnBounds(pace.request_seconds, did, pace.work_bytes, _near(capabilities), limits, group)
    hooks = [bounds, SaysWhichCall(), *capabilities]
    bounded = limits.model_copy(
        update={
            "requests": max(1, pace.requests - 1),
            "tool_calls": pace.calls,
            # A backstop: `work` ends the turn in time, and never in the middle of a change that has begun.
            "timeout_seconds": pace.seconds + pace.write_seconds,
        }
    )
    saved = _Saved(checkpoint)
    task = asyncio.create_task(
        run_turn(
            model,
            deps,
            prompt,
            instructions=instructions,
            limits=bounded,
            checkpoint=saved.keep,
            conversation=_whole(conversation),
            dispatch=dispatch,
            capabilities=hooks,
            tools=tools,
        )
    )
    try:
        await work.finish(task, max(1.0, pace.work_seconds - spent), pace.write_seconds, pace.leaving_seconds)
        result = await _ended(task, work)
        if result is not None and result.outcome is not None and result.status in {"completed", "waiting"}:
            return LongTurn(result)
        ending = work.ending or ("provider" if result is None else _why(result, bounds, bounded))
        work.end(ending)
        if saved.last is None or ending in _UNANSWERED:
            return LongTurn(None, ending, written=_written(capabilities))
        reopen(model)
        bounds.start_closing()
        saved.offset = saved.last.step
        task = asyncio.create_task(
            run_turn(
                model,
                deps,
                _CLOSING.format(reason=reason_of(ending, pace)),
                instructions=instructions,
                limits=limits.model_copy(
                    update={
                        "requests": pace.requests,
                        "tool_calls": pace.calls + 1,
                        "timeout_seconds": pace.closing_seconds,
                    }
                ),
                checkpoint=saved.keep,
                # A call the end cut off is closed as interrupted: the model must not take it for done.
                conversation=_whole(saved.last.conversation),
                capabilities=hooks,
            )
        )
        await work.until(task, pace.closing_seconds * 2, lambda: work.halted)
        if not task.done():
            task.cancel()
        closed = await _ended(task, work)
        outcome = closed if closed is not None and closed.outcome is not None else None
        # A Stop during the closing answer ends that too, unless it was there already.
        return LongTurn(outcome, ending if outcome is not None else work.ending or ending)
    except HeinzelError as exc:
        # Until a tool has run nothing can be uncertain: whatever ended the turn is said in its answer, and the
        # conversation goes on. The caller still checks the owner before it writes one down.
        if work.begun and not _provider_failed(exc):
            raise
        if work.ending is not None:  # only its closing answer failed
            return LongTurn(None, work.ending)
        if isinstance(exc, LimitReachedError):
            return LongTurn(None, "tokens", str(exc), _written(capabilities), exc)
        return LongTurn(None, "provider", why_it_failed(exc))
    finally:
        saved.closed = True
        if not task.done():
            task.cancel()


def _whole(conversation: Conversation | None) -> Conversation | None:
    """The same with an end for every call that was cut off."""
    return conversation and replace(conversation, messages=repair_messages(conversation.messages))


def _near(capabilities: Sequence[AbstractCapability[TurnDeps]]) -> Callable[[], bool] | None:
    """Who knows whether the person's limit in dollars is near; None where no key pays."""
    limits = (hook.limit for hook in capabilities if isinstance(hook, PluginTurnGuard))
    return next((limit.near for limit in limits if limit is not None), None)


def _written(capabilities: Sequence[AbstractCapability[TurnDeps]]) -> str:
    """What the person has already seen of an answer that was cut off."""
    return next((hook.text for hook in capabilities if isinstance(hook, ReplyShown)), "")


def _unsaid(names: Sequence[str], said: str) -> set[str]:
    """Those of `names` that do not stand in `said` as a whole: “my-report.txt” there says nothing of “report.txt”.

    Files of one name in two folders are said together. Underscores on both sides are Markdown's, not the name's.
    """
    unsaid = set(names)
    for file in sorted({name.rpartition("/")[2] for name in names}, key=len, reverse=True):  # “my a.txt”, then “a.txt”
        said, found = re.subn(rf"(?<![\w.-])(_*){re.escape(file)}\1(?![\w-]|\.\w)", "/", said)
        if found:
            unsaid -= {name for name in names if name.rpartition("/")[2] == file}
    return unsaid


def _made(names: Mapping[str, list[str]], said: str) -> str:
    """What the finished steps made, as far as an answer that was cut off has not `said` it; empty when it has."""
    named = {tool: those for tool, those in names.items() if tool not in UNNAMED}
    unsaid = _unsaid([name for those in named.values() for name in those], said)
    left = {tool: [quoted(name) for name in those if name in unsaid] for tool, those in named.items()}
    lines = [f"- {plain(tool, done=True)}: {in_words(those)}" for tool, those in left.items() if those]
    return "\n".join(["Done before it ended:", "", *lines]) if lines else ""


def answer_text(  # noqa: PLR0913 - how the turn ended, and what it did
    turn: LongTurn,
    pace: TurnPace,
    work: TurnWork,
    steps: Sequence[Step],
    *,
    run: bool = False,
    names: Mapping[str, list[str]] | None = None,
) -> str:
    """The text of the reply: the model's, what it had written when it was stopped, or hz's own.

    A change that began and never came back is named in every one of them, and what was made in all but the model's own.
    """
    unknown = unknown_text(work.writing())
    outcome = turn.outcome
    text = turn.written if outcome is None else answer_of(dict(outcome), run=run)
    if turn.limit is not None:  # why it stopped is said in any case: what it had written may look complete
        closing = closing_text("tokens", pace, steps, turn.problem, unknown, turn.limit.then, names)
        return f"{text}\n\n{closing}" if text else closing
    if not text:
        return closing_text(turn.ending or "provider", pace, steps, turn.problem, unknown, names=names)
    made = _made(names or {}, text) if outcome is None else ""
    return "\n\n".join(filter(None, [text, made, unknown]))

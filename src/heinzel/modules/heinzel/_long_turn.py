"""A person's own chat turn, which ends with an answer whatever stopped its work.

`run_turn` drives the work with one request and the last minute kept back. When a bound ends the work, the model gets
that request, without any tool, to say what is done and what is left. When it can't answer (the token cap that guards
money, a failing provider, no valid answer in time), hz writes the closing answer from its own record of the turn.
Only a question of authority still ends without an answer: the caller decides, as before.

A file of its own, which no published hz has loaded (ADR 0180).
"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from typing import Any

from pydantic import JsonValue
from pydantic_ai import Tool
from pydantic_ai.capabilities import AbstractCapability
from pydantic_ai.messages import repair_messages
from pydantic_ai.models import Model

from heinzel import HeinzelError
from heinzel.kernel import ModelUnavailableError, SubscriptionUsageLimitError
from heinzel.kernel._claude_code import Denial, SubscriptionDeniedError
from heinzel.kernel.ai._ai_models import PluginModelError
from heinzel.modules.heinzel._claude_subscription_model import ClaudeSubscriptionModel
from heinzel.modules.heinzel._engine import EngineCheckpoint, EngineResult, Outcome, TurnDeps, TurnLimits, run_turn
from heinzel.modules.heinzel._plugin_turn import TurnNoLongerHoldsError
from heinzel.modules.heinzel._turn_bounds import RequestTimedOutError, TurnBounds
from heinzel.modules.heinzel._turn_pace import TurnPace
from heinzel.modules.heinzel._turn_words import TurnEnding, reason_of

_PROVIDER = frozenset(
    {
        Denial.TIMEOUT,
        Denial.PROCESS_FAILED,
        Denial.OUTPUT_INVALID,
        Denial.CLI_ERROR,
        Denial.TOO_LONG,
    }
)
"""What a Claude Code that failed to answer says; every other refusal is about whether the turn may run at all."""
_CLOSING = (
    "This turn ends now because {reason}. No tool can be called any more. Answer the person in `summary`, in plain "
    "words and in the language of the conversation: what is done, what is still open and what you would do next. "
    "Claim nothing that the results above do not show. The person can tell you to go on."
)


@dataclass(frozen=True, slots=True)
class LongTurn:
    """How a turn ended: the model's typed answer, or none when hz writes it, and what ended the work early."""

    result: EngineResult | None
    ending: TurnEnding | None = None
    problem: str = ""

    @property
    def outcome(self) -> Outcome | None:
        """The answer the model gave, if it gave a valid one."""
        return self.result.outcome if self.result is not None else None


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
    if limits.total_tokens is not None and usage.total_tokens >= limits.total_tokens:
        return "tokens"
    return "requests" if usage.requests >= limits.requests else "calls"


async def run_long_turn(  # noqa: PLR0913 - the engine's own inputs, and the pace
    model: Model,
    deps: TurnDeps,
    prompt: str,
    *,
    instructions: str,
    pace: TurnPace,
    limits: TurnLimits,
    checkpoint: Callable[[EngineCheckpoint], None],
    dispatch: Callable[[str, dict[str, JsonValue]], str],
    capabilities: Sequence[AbstractCapability[TurnDeps]],
    tools: Sequence[Tool[Any]],
) -> LongTurn:
    """Run the work, then the closing answer if a bound ended it.

    Raises:
        HeinzelError: If the turn may no longer run, or the AI failed before it answered anything at all.
    """
    bounds = TurnBounds(pace.request_seconds)
    hooks = [bounds, *capabilities]
    work = limits.model_copy(
        update={
            "requests": max(1, pace.requests - 1),
            "tool_calls": pace.calls,
            "timeout_seconds": pace.work_seconds,
        }
    )
    saved = 0

    def keep(item: EngineCheckpoint) -> None:
        nonlocal saved
        saved = item.step
        checkpoint(item)

    try:
        result = await run_turn(
            model,
            deps,
            prompt,
            instructions=instructions,
            limits=work,
            checkpoint=keep,
            dispatch=dispatch,
            capabilities=hooks,
            tools=tools,
        )
    except HeinzelError as exc:
        if not _provider_failed(exc) or (bounds.responses == 0 and not isinstance(exc, RequestTimedOutError)):
            raise
        return LongTurn(None, "provider", str(exc))
    if result.outcome is not None and result.status in {"completed", "waiting"}:
        return LongTurn(result)
    ending = _why(result, bounds, work)
    if ending in {"tokens", "provider"}:
        return LongTurn(None, ending)
    if isinstance(model, ClaudeSubscriptionModel):
        model.reopen()
    bounds.start_closing()
    offset = saved
    try:
        closed = await run_turn(
            model,
            deps,
            _CLOSING.format(reason=reason_of(ending, pace)),
            instructions=instructions,
            limits=limits.model_copy(update={"requests": pace.requests, "timeout_seconds": pace.closing_seconds}),
            checkpoint=lambda item: checkpoint(
                EngineCheckpoint(
                    item.step + offset,
                    item.node,
                    item.conversation,
                    item.context_hash,
                    item.status,
                    item.outcome,
                    item.problem,
                )
            ),
            # A call the end cut off is closed as interrupted: the model must not take it for done.
            conversation=replace(result.conversation, messages=repair_messages(result.conversation.messages)),
            capabilities=hooks,
        )
    except HeinzelError as exc:
        if not _provider_failed(exc):
            raise
        return LongTurn(None, ending)
    return LongTurn(closed if closed.outcome is not None else None, ending)

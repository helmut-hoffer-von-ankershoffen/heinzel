"""What a request had used, also when it was cut off, for the model says it only at its end (ADR 0203).

What it says there is believed, also that it was nothing: an AI that refuses a request has used nothing. But a job too
heavy for its time is ended each time, and has used something each time. What arrived is counted as it says;
what nobody knows counts as the most it can have been, so that a limit holds: the input by the length of what was sent,
the output by the time the request had. The price comes from the list that Pydantic AI brings along.

A file of its own, which no published hz has loaded (ADR 0180).
"""

import contextlib
import json
from dataclasses import replace
from typing import Final, cast

from pydantic_ai.messages import ModelResponse
from pydantic_ai.usage import RequestUsage

from heinzel.services.core._claude_wire import ClaudeUse, counted, results, use_of

_BYTES: Final = 3
"""A token is so many bytes of a text at least, taken over a whole conversation."""
_PER_SECOND: Final = 100
"""A model writes hardly more tokens than this in a second."""
_FAMILY: Final = {name: f"claude-{name}-5-5" for name in ("opus", "sonnet", "haiku")} | {"fable": "claude-fable-5-2"}
_DEAREST: Final = "opus"
"""The family whose price is taken when nobody knows the model: Claude Code takes Fable for nobody who didn't say so."""


def _messages(stdout: str) -> dict[object, tuple[str | None, ClaudeUse]]:
    """The model and the use of each message that arrived and used something, by its id."""
    said: dict[object, tuple[str | None, ClaudeUse]] = {}
    for line in stdout.split("\n"):
        with contextlib.suppress(ValueError):  # the last line may be half a line
            row: object = json.loads(line)
            sent = cast("dict[str, object]", row).get("message") if isinstance(row, dict) else None
            message = cast("dict[str, object]", sent) if isinstance(sent, dict) else {}
            if isinstance(usage := message.get("usage"), dict):
                model = message.get("model")
                # One message comes in several lines, each with its use so far.
                use = counted(cast("dict[str, object]", usage))
                if use.all_input or use.output_tokens:  # a refusal comes as a message too, from no model
                    said[message.get("id")] = model if isinstance(model, str) else None, use
    return said


def used(stdout: str, sent: int, seconds: float, alias: str | None, *, stopped: bool) -> ClaudeUse | None:
    """What a request with `sent` bytes to the model `alias` used in `seconds`; None when it was nothing.

    `stopped`: hz ended it. Without a word of its end the count is the most it can have been.
    """
    if results(stdout):
        use = use_of(stdout)
        at_once = max((each.all_input for _, each in _messages(stdout).values()), default=0)
        return replace(use, at_once=at_once) if use is not None else None
    return _until_cut(stdout, sent, seconds, alias) if stopped or _messages(stdout) else None


def _until_cut(stdout: str, sent: int, seconds: float, alias: str | None) -> ClaudeUse:
    said = _messages(stdout)
    uses = [use for _, use in said.values()]
    use = ClaudeUse(
        model=next((model for model, _ in said.values() if model), None),
        input_tokens=sum(each.input_tokens for each in uses),
        cache_read_tokens=sum(each.cache_read_tokens for each in uses),
        cache_write_tokens=sum(each.cache_write_tokens for each in uses),
        output_tokens=max(sum(each.output_tokens for each in uses), int(seconds * _PER_SECOND)),
    )
    if not use.all_input:  # a cache would have kept it all, which costs more than reading it
        use = replace(use, cache_write_tokens=max(sent // _BYTES, 1))
    return replace(use, cost_usd=_worth(use, alias))


def _worth(use: ClaudeUse, alias: str | None) -> float | None:
    """The list price; that of the same family, or of the dearest one, for a model the list doesn't have."""
    usage = RequestUsage(
        input_tokens=use.all_input,
        cache_read_tokens=use.cache_read_tokens,
        cache_write_tokens=use.cache_write_tokens,
        cache_write_1h_tokens=use.cache_write_tokens,  # Claude Code keeps it for an hour, which costs more
        output_tokens=use.output_tokens,
    )
    for name in filter(None, [use.model, _FAMILY.get(alias or ""), _FAMILY[_DEAREST]]):
        with contextlib.suppress(LookupError, ValueError):
            answer = ModelResponse(parts=[], usage=usage, model_name=name, provider_name="anthropic")
            return round(float(answer.cost().total_price), 6)
    return None

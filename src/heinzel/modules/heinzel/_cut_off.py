"""What a request had used when hz ended it, for the model says it only at its end (ADR 0203).

A job too heavy for its time is ended each time, and has used something each time. What arrived is counted as it says;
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

from heinzel.services.core._claude_wire import ClaudeUse, counted

_BYTES: Final = 3
"""A token is so many bytes of a text at least, taken over a whole conversation."""
_PER_SECOND: Final = 100
"""A model writes hardly more tokens than this in a second."""
_FAMILY: Final = "claude-{}-5-5"
_DEAREST: Final = "opus"
"""The family whose price is taken when nobody knows the model."""


def _messages(stdout: str) -> dict[object, tuple[str | None, ClaudeUse]]:
    """The model and the use of each message that arrived, by its id."""
    said: dict[object, tuple[str | None, ClaudeUse]] = {}
    for line in stdout.split("\n"):
        with contextlib.suppress(ValueError):  # the last line may be half a line
            row: object = json.loads(line)
            message = cast("dict[str, object]", row).get("message") if isinstance(row, dict) else None
            if isinstance(message, dict) and isinstance(usage := message.get("usage"), dict):
                model = message.get("model")
                # One message comes in several lines, each with its use so far.
                said[message.get("id")] = (
                    model if isinstance(model, str) else None,
                    counted(cast("dict[str, object]", usage)),
                )
    return said


def anything_used(stdout: str) -> bool:
    """Whether a message arrived that says what it used, though the request never came to its end."""
    return bool(_messages(stdout))


def use_until_cut(stdout: str, sent: int, seconds: float, alias: str | None) -> ClaudeUse:
    """What a request with `sent` bytes to the model `alias` used, at most, before it was cut off after `seconds`."""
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
    for name in filter(None, [use.model, _FAMILY.format(alias) if alias else None, _FAMILY.format(_DEAREST)]):
        with contextlib.suppress(LookupError, ValueError):
            answer = ModelResponse(parts=[], usage=usage, model_name=name, provider_name="anthropic")
            return round(float(answer.cost().total_price), 6)
    return None

"""What one answer of a model used, as `UsageEntry` counts it: input without the cache, and dollars at list prices.

Pydantic AI counts what was read from and written to the prompt cache within `input_tokens`; hz counts them apart, as
Claude Code and Codex report them. The price comes from the list Pydantic AI brings along, and only for a plugin that
names the provider whose list prices hold for its models (`prices`, ADR 0159): a company's own proxy may pay another.

A file of its own, which no published hz has loaded (ADR 0180).
"""

from dataclasses import replace
from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    from pydantic_ai.messages import ModelResponse


class Counted(Protocol):
    """The counts of a Pydantic AI response or run."""

    input_tokens: int
    cache_read_tokens: int
    cache_write_tokens: int


def fresh_input(usage: Counted) -> int:
    """The input tokens that neither came from the prompt cache nor went into it."""
    return max(usage.input_tokens - usage.cache_read_tokens - usage.cache_write_tokens, 0)


def price_of(
    model: str, provider: str | None, input_tokens: int, output_tokens: int, *, cached: bool = False
) -> float | None:
    """`list_price` of an answer of `model` that only its counts are left of.

    `cached`: all it was given to read went into the prompt cache, which costs more than reading it.
    """
    from pydantic_ai.messages import ModelResponse  # noqa: PLC0415 - a heavy import, only after an answer
    from pydantic_ai.usage import RequestUsage  # noqa: PLC0415

    usage = RequestUsage(
        input_tokens=input_tokens, output_tokens=output_tokens, cache_write_tokens=input_tokens if cached else 0
    )
    return list_price(ModelResponse(parts=[], usage=usage, model_name=model), provider)


def price_of_counts(  # noqa: PLR0913, PLR0917 - the four counts of an answer
    model: str, provider: str | None, fresh: int, cache_read: int, cache_write: int, output: int
) -> float | None:
    """`list_price` of an answer of `model` with these counts, the cache apart from what was read anew."""
    from pydantic_ai.messages import ModelResponse  # noqa: PLC0415 - a heavy import, only when a price is asked for
    from pydantic_ai.usage import RequestUsage  # noqa: PLC0415

    usage = RequestUsage(
        input_tokens=fresh + cache_read + cache_write,
        cache_read_tokens=cache_read,
        cache_write_tokens=cache_write,
        output_tokens=output,
    )
    return list_price(ModelResponse(parts=[], usage=usage, model_name=model), provider)


def list_price(response: "ModelResponse", provider: str | None) -> float | None:
    """What `response` costs in US dollars at the list prices of `provider`; None when nobody knows."""
    if provider is None:
        return None
    try:
        # The address decides before the name, and a sign-in that runs a program has an address of its own.
        return float(replace(response, provider_name=provider, provider_url=None).cost().total_price)
    except (LookupError, ValueError):  # a model the list doesn't have yet, or counts that don't add up
        return None

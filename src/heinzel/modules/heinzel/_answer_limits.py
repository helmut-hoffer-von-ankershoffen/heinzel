"""How the tokens of an answer count against its limit: as they are priced (ADR 0203).

Every step of an answer sends all that came before it once more. From the prompt cache that costs a tenth, so it counts
a tenth; what is written to the cache, what is read afresh and what the model writes count in full. Counted by their
number alone, a cheap answer of many steps ended at its limit without a word. A person's limit in dollars is another
matter: `_key_limit.py` holds it, and it is the one that ends an answer on a key.

A file of its own, which no published hz has loaded (ADR 0180).
"""

from copy import copy

from pydantic_ai.usage import RunUsage, UsageLimits

from heinzel.modules.heinzel._engine import TurnLimits


def _as_priced(usage: RunUsage) -> RunUsage:
    """`usage` with nine tenths of what came from the cache taken out."""
    counted = copy(usage)
    counted.input_tokens -= usage.cache_read_tokens * 9 // 10
    return counted


class _PricedLimits(UsageLimits):
    """Pydantic's own limits, which look at what an answer's tokens weigh."""

    def check_before_request(self, usage: RunUsage) -> None:
        super().check_before_request(_as_priced(usage))

    def _check_token_limits(self, usage: RunUsage) -> None:
        super()._check_token_limits(_as_priced(usage))


class AnswerLimits(TurnLimits):
    """The limits of one answer in a chat; the tokens a person approved for a turn are counted one by one."""

    def usage_limits(self) -> UsageLimits:
        """The engine's own, with the tokens as they are priced."""
        own = super().usage_limits()
        return _PricedLimits(
            request_limit=own.request_limit,
            tool_calls_limit=own.tool_calls_limit,
            total_tokens_limit=own.total_tokens_limit,
            output_tokens_limit=own.output_tokens_limit,
            cost_limit=own.cost_limit,
        )


def counted(limits: TurnLimits, usage: RunUsage) -> int:
    """How many tokens `usage` is against the most that `limits` allow."""
    return (_as_priced(usage) if isinstance(limits, AnswerLimits) else usage).total_tokens

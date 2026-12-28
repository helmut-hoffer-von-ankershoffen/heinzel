"""Why an AI did not answer, in the words a person reads: in an answer, and under a button that asked for one request.

A file of its own, which no published hz has loaded (ADR 0180).
"""

from heinzel import HeinzelError
from heinzel.kernel import SubscriptionUsageLimitError
from heinzel.kernel._claude_code import Denial, SubscriptionDeniedError


def why_it_failed(error: HeinzelError) -> str:
    """Why the AI failed, as the end of a sentence in an answer that is there and calls nothing uncertain."""
    if isinstance(error, SubscriptionUsageLimitError):
        return "your Claude subscription reached its usage limit"
    if isinstance(error, SubscriptionDeniedError) and error.reason == Denial.CLI_ERROR:
        return "Claude Code reported an error"
    return str(error)


__all__ = ["why_it_failed"]

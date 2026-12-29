"""Whether an agent reads an answer that is for the person alone.

A file of its own, which no published hz has loaded (ADR 0180).
"""

from heinzel.services.ai._callers import caller_or_none
from heinzel.services.core._identity import CurrentUser
from heinzel.spec._agent_write_policy import HUMAN_AUTHENTICATIONS
from heinzel.spec._errors import HeinzelError


def an_agent_reads(current: CurrentUser) -> bool:
    """Whether the answer goes to an agent: one over MCP, one with a token, a Heinzel in its turn, or nobody known."""
    if (caller := caller_or_none()) is not None and caller.agent:
        return True
    try:
        return current.context().authentication not in HUMAN_AUTHENTICATIONS | {"daemon"}
    except HeinzelError:  # nobody signed in, as at `hz system serve api`: any program on this Mac can ask there
        return True


__all__ = ["an_agent_reads"]

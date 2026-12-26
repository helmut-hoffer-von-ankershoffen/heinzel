"""Which messages no turn ever begins for: those an outside agent leaves over MCP on this computer.

They are refused now. The ones an earlier hz kept wait for ever, so they must not hold up what the person writes.

A file of its own, which no published hz has loaded (ADR 0180).
"""

from typing import TYPE_CHECKING, Final

from heinzel import HeinzelError

if TYPE_CHECKING:
    from heinzel import SessionEvent

NEVER_ANSWERED: Final = "mcp-stdio"
"""Where such a message comes from."""


def require_somebody_answers(origin: str) -> None:
    """Refuse a message from where nobody would ever answer it.

    Raises:
        HeinzelError: If an outside agent leaves it.
    """
    if origin == NEVER_ANSWERED:
        msg = (
            "Nothing was sent: a Heinzel answers what its person writes in hz, and a message from an agent would wait "
            "there for ever. Ask the person to write it"
        )
        raise HeinzelError(msg)


def never_answered(message: "SessionEvent") -> bool:
    """Whether this accepted message is one that no turn begins for."""
    return message.data.get("origin") == NEVER_ANSWERED


def left_unstarted(message: "SessionEvent", record: "SessionEvent", heads: frozenset[str]) -> bool:
    """Whether the person may have left this message, as `record` says, without any turn for it."""
    origin = message.data.get("origin")
    return origin in {"daemon", NEVER_ANSWERED} or (origin in heads and record.data.get("expired_input") is True)


__all__ = ["NEVER_ANSWERED", "left_unstarted", "never_answered", "require_somebody_answers"]

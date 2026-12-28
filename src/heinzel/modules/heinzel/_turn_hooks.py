"""What a turn shows to the person who waits, while it runs: the words of the answer, and how full the chat is.

A file of its own, which no published hz has loaded (ADR 0180).
"""

from typing import TYPE_CHECKING

from heinzel.kernel import Emit

if TYPE_CHECKING:
    from pydantic_ai.capabilities import AbstractCapability

    from heinzel.modules.heinzel._chat_diagnostics import TurnDiagnostics
    from heinzel.modules.heinzel._claude_subscription_model import ClaudeSubscriptionModel
    from heinzel.modules.heinzel._engine import TurnDeps
    from heinzel.modules.heinzel._session_crud import SessionCrud
    from heinzel.modules.heinzel._turn_use import TurnMeter


def shows_pieces(model: "ClaudeSubscriptionModel", emit: Emit | None) -> "list[AbstractCapability[TurnDeps]]":
    """Shows the words of Claude Code's answers to the person who waits, while they are written."""
    from heinzel.modules.heinzel._claude_pieces import ReplyPieces  # noqa: PLC0415 - model execution only during a turn

    return [ReplyPieces(emit, model.show_to)] if emit is not None else []


def measures(
    crud: "SessionCrud", meter: "TurnMeter", emit: Emit | None, diagnostics: "TurnDiagnostics | None"
) -> "list[AbstractCapability[TurnDeps]]":
    """Says how full the chat is; the first hook, for a request is counted by the time it comes back to it."""
    from heinzel.modules.heinzel._context_meter import ContextMeter  # noqa: PLC0415 - model execution only during a turn

    return [ContextMeter(crud, meter, emit, diagnostics)]


__all__ = ["measures", "shows_pieces"]

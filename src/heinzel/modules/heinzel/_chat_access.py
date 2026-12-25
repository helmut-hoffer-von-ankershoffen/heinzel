"""Why no turn of a Heinzel can start on the AI access that is chosen, in words a person can act on.

A Heinzel's turns run on models hz's own engine can call with its tools: those of a plugin (ADR 0159), or Claude Code
through hz's bridge. hz knows more ways to an AI that only answer a question; with one of them chosen every Heinzel
stands still until the person chooses again.

A file of its own, which no published hz has loaded (ADR 0180).
"""

from typing import Final

CLAUDE_CODE: Final = "claude-code"
"""The one built-in way a Heinzel's turns can take; every other one comes with a plugin."""

_NAMES: Final = {
    "chatgpt": "ChatGPT",
    "claude-code": "Claude Code",
    "codex": "Codex",
    "gateway": "an AI gateway",
    "pydantic-ai": "the Model API",
}


def no_chat_access(access: str | None, runner: str | None, *, own: bool = False) -> str:
    """Which AI is chosen, and where to choose another: on the Heinzel's page when the AI is its `own`."""
    chosen = access if access != CLAUDE_CODE else runner
    if not chosen:
        return "No AI is chosen yet. Choose one in Settings, AI."
    where = "on this Heinzel's page" if own else "in Settings, AI"
    return f"Heinzels can't work through {_NAMES.get(chosen, chosen)} yet. Choose another AI {where}."

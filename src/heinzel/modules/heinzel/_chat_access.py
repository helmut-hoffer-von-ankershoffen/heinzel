"""Why no turn of a Heinzel can start on the AI access that is chosen, in words a person can act on.

A Heinzel's turns run through Claude Code or on a plugin's models (ADR 0159). hz itself knows more ways to an AI, and
with one of them chosen every Heinzel stands still until the person chooses again.

A file of its own, which no published hz has loaded (ADR 0180).
"""

from typing import Final

_NAMES: Final = {
    "chatgpt": "ChatGPT",
    "claude-code": "Claude Code",
    "codex": "Codex",
    "gateway": "an AI gateway",
    "pydantic-ai": "Pydantic AI",
}


def no_chat_access(access: str | None, runner: str | None) -> str:
    """Which AI is chosen, and what to choose instead."""
    chosen = access if access != "claude-code" else runner
    uses = f"uses {_NAMES.get(chosen, chosen)}" if chosen else "has no AI chosen"
    return f"Heinzels work through Claude Code for now. This hz {uses}. Choose Claude Code in Settings, AI."

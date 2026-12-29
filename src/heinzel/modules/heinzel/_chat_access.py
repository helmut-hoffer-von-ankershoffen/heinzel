"""Why no turn of a Heinzel can start on the AI access that is chosen, in words a person can act on.

A Heinzel's turns run on models hz's own engine can call with its tools: those of a plugin (ADR 0159), or Claude Code
through hz's bridge. hz knows more ways to an AI that only answer a question; with one of them chosen every Heinzel
stands still until the person chooses again.

A file of its own, which no published hz has loaded (ADR 0180).
"""

from typing import TYPE_CHECKING, Final

if TYPE_CHECKING:
    from heinzel.kernel import AiModelsSource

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
    """Which AI is chosen, and where to choose another: inside the Heinzel when the AI is its `own`."""
    chosen = access if access != CLAUDE_CODE else runner
    if not chosen:
        return "No AI is chosen yet. Choose one in Settings, AI."
    where = "inside this Heinzel, under Customize" if own else "in Settings, AI"
    if chosen not in _NAMES:  # every built-in one has its name here, so a plugin brought it
        return (
            f"The plugin that brings the AI {chosen} is not installed or is off. Add it again in Settings, Plugins, "
            f"or choose another AI {where}."
        )
    return f"Heinzels can't work through {_NAMES[chosen]} yet. Choose another AI {where}."


def key_pays(source: "AiModelsSource") -> bool:
    """Whether each answer of `source` is billed and has a price, so that the person's limits in dollars hold it."""
    return source.billing == "api" and (source.prices is not None or getattr(source.adapter, "billing", None) == "api")


def unpriced(source: "AiModelsSource", model: str) -> str | None:
    """Why `model` is not asked on a key: with no price for it, none of the person's limits could hold."""
    from heinzel.services.ai._spent import price_of  # noqa: PLC0415 - the price list, only where a key pays

    if not key_pays(source) or price_of(model, source.prices, 1, 1) is not None:
        return None
    return (
        f"hz doesn't know what {model} costs, so your limits in US dollars can't hold. "
        "Choose another model in Settings, AI."
    )


def no_price(source: "AiModelsSource", mode: str) -> str | None:
    """Why no answer of `source` can stay under a dollar limit, when the person wants one for every answer (`mode`)."""
    if mode == "plan-unknown" or (source.billing == "api" and source.prices is not None):
        return None
    why = "this AI is paid by a plan" if source.billing == "plan" else "this AI doesn't say what an answer costs"
    return (
        f"You want every answer under a dollar limit, and {why}. Change Subscription chat budget in Settings, "
        "Heinzel, or choose another AI in Settings, AI."
    )

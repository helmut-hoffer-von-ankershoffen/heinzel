"""Compatibility path for the agent models held by processes that update in place."""

import sys as _sys
from functools import partial
from importlib import import_module
from typing import TYPE_CHECKING

from heinzel.kernel import _agents as _resident_generation
from heinzel.spec._published import complete_generation

if TYPE_CHECKING:
    from heinzel.kernel._agent_models import (
        AgentResult,
        AgentRunner,
        Billing,
        Budget,
        ChatToolSet,
        Effort,
        HzTools,
        McpServer,
        RunStatus,
        TokenUsage,
        ToolProfile,
    )

_resident = _resident_generation

# Reuse the resident generation when it contains the complete chat-tool contract; 0.9.14 and 0.9.15 still need the
# newer model contract as a complete generation, loaded only then. `_resident` is read at each call.
_source_models = partial(
    complete_generation,
    _sys.modules[__name__],
    ("ChatToolSet", "HzTools"),
    partial(import_module, "heinzel.kernel._agent_models"),
)

if not TYPE_CHECKING:
    _models = _source_models()
    AgentResult = _models.AgentResult
    AgentRunner = _models.AgentRunner
    Billing = _models.Billing
    Budget = _models.Budget
    ChatToolSet = _models.ChatToolSet
    Effort = _models.Effort
    HzTools = _models.HzTools
    McpServer = _models.McpServer
    RunStatus = _models.RunStatus
    TokenUsage = _models.TokenUsage
    ToolProfile = _models.ToolProfile

__all__ = [
    "AgentResult",
    "AgentRunner",
    "Billing",
    "Budget",
    "ChatToolSet",
    "Effort",
    "HzTools",
    "McpServer",
    "RunStatus",
    "TokenUsage",
    "ToolProfile",
]

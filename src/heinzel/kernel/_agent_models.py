"""Compatibility definition entry for the agent contract (ADR 0029).

Runtime callers use kernel.ai._agents, which selects the resident generation before
loading this entry. Keep that selection ahead of the declarative definitions.
"""

from heinzel.spec._agent_models import (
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

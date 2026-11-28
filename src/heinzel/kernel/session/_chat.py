"""The seam between an agent's tool calls in a chat and the person who confirms them (ADR 0045).

A chat runs the configured agent runner with Heinzelmännchen's operations as tools, served by the MCP head for that
one chat session (`hz system serve mcp --chat <session>`). Read operations run when the agent calls them. Every
other operation (it writes, publishes or spends) is not run: the head hands it to the `ActionGate` as a proposal, and
only the person's confirmation in the chat runs it, with exactly the arguments shown. The rule lives in code, in the
head and in the module that confirms, never in the agent's prompt.

The kernel knows neither chats nor MCP: one module provides the gate (`system.runner.chat` in the core), and the MCP
head asks for it by type.

This is the published path: both classes live in `heinzel.spec._session_contracts` and keep this module as their
`__module__`.
"""

from dataclasses import dataclass, field

from pydantic import JsonValue

from heinzel.spec._session_contracts import ActionGate, ProposedCall

__all__ = ["ActionGate", "JsonValue", "ProposedCall", "dataclass", "field"]

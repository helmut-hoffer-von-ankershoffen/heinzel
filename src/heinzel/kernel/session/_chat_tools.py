"""One tool policy for a Heinzel's chat turn: the same rule on every path a turn calls tools by (ADR 0045, 0162).

A Heinzel calls hz's operations in two ways. A runner that drives its model inside hz (the engine runner, ADR 0159)
calls them in-process, as `ChatTool`s; a runner that runs an agent CLI (Claude Code) can take tools only over MCP,
so hz starts a private stdio pipe for that one turn, `hz system serve mcp --chat <session>`, and the MCP head serves
the very same `ChatTool`s there. Both paths select the tools with `chat_tools` and run every call through
`ChatTool.call`, so what runs, what is proposed and what is refused cannot differ between them:

- a read-only operation runs, and its result comes back as JSON without email addresses, cut at `RESULT_LIMIT`;
- an operation that changes things follows its own marker (`agents=`, ADR 0162, `_agent_writes.py`): `direct`
  runs at once, as a non-human caller without private write rights, within a write budget, and is audited;
  `approve`, `propose` or no marker does not run: it is handed to the `ActionGate` as a proposal, and the call
  returns its id; `never` is refused;
- a private operation is no tool, except in a turn of the owner's own Heinzel when it names its kind of data: a read
  then waits for the person's yes to that kind, and a write is always proposed (ADR 0193, `_data_guard.py`);
- the one consumer of a person's prior authorization (`system runner chat confirm-authorized-mcp`) runs only for
  its own chat session; its proof never appears in arguments or results;
- a tool of the built-in browser runs for the chat's own session, also when it is not read-only, unless it is a
  commit (send, buy, delete): that one is proposed like any other change, pinned to the target that was described.
  This is the one seam in the rule above, and it is open to the browser module only;
- a failure reaches the agent as a `ChatToolError` without email addresses; a bug's message never does.

The tools of every found MCP server that is switched on (ADR 0146) join a turn's in-process toolset as `FoundTool`s,
named `mcp__<server>__<tool>`, by the same rule: a tool its server marks read-only runs, and its output comes back
cut, without email addresses and wrapped as untrusted data; every other tool, and every tool of unknown kind, is
proposed. hz is the client of those servers (`FoundMcpServers`, provided by `system.claude`); every call is audited.

The kernel knows neither chats nor MCP: the chat module provides `ActionGate` and `McpChatSessions`, the MCP head
and the runners ask for them by type.

This is the published path. The limits and `ChatToolError` live in `heinzel.spec._chat_tool_contracts`, the write
budget and the audit line in `heinzel.services.session._chat_writes`, the policy (`ChatTool`, `FoundTool`, the
selection) in `heinzel.services.session._chat_policy`. Classes and functions keep this module as their `__module__`,
their annotations resolve here, and setting a historical name here (a test's `monkeypatch`) reaches the leaves that
read it.
"""

import importlib
from types import ModuleType as _ModuleType
from typing import TYPE_CHECKING

from heinzel.kernel._exposure import Exposed, exposed, input_schema
from heinzel.services.session import _chat_policy as _policy
from heinzel.services.session import _chat_writes as _writes
from heinzel.spec._published import keep_patch_points

if TYPE_CHECKING:
    import base64
    import contextlib
    import inspect
    import json
    import logging
    import shlex
    import weakref
    from collections.abc import Callable, Mapping
    from dataclasses import dataclass, replace
    from typing import Any, Final, Literal

    from pydantic import BaseModel, ConfigDict, ValidationError, create_model
    from pydantic_core import to_jsonable_python

    from heinzel.kernel._head_view import HeadKernel
    from heinzel.services.ai._callers import WriteBudget, audit_write, calling
    from heinzel.services.core._browser import (
        BROWSER_MODULE,
        BrowserBridge,
        BrowserCaller,
        BrowserCommitError,
        PageImage,
        browser_caller,
    )
    from heinzel.services.core._browser_relay import relay
    from heinzel.services.core._identity import CurrentUser
    from heinzel.services.core._logging import get_logger, log_event, step
    from heinzel.services.session._chat_policy import (
        ChatTool,
        FoundTool,
        TurnTool,
        agent_item,
        audit,
        chat_tools,
        direct_picture,
        direct_result,
        direct_tools,
        found_tools,
        pydantic_ai_tools,
        tool_name,
        untrusted,
    )
    from heinzel.services.session._chat_services import FOUND_MODULE, FoundMcpServers, FoundMcpTool, McpChatSessions
    from heinzel.services.session._chat_writes import (
        agent_write,
        command_line,
        guarded_audit,
        log,
        note_write,
        write_budget,
        write_log,
        write_policy,
    )
    from heinzel.services.session._presence_marks import mark_authenticated_presence
    from heinzel.spec._agent_models import ChatToolSet, ToolProfile
    from heinzel.spec._agent_write_policy import (
        AgentWriteLog,
        AgentWrites,
        Caller,
        WriteOutcome,
        agent_writes,
        arguments_digest,
        bound_to_caller,
    )
    from heinzel.spec._chat_tool_contracts import (
        ARGUMENT_LIMIT,
        AUTHENTICATION,
        CONFIRM_AUTHORIZED,
        HEAD,
        RESULT_LIMIT,
        SERVER,
        ChatToolError,
        Kind,
    )
    from heinzel.spec._errors import HeinzelError
    from heinzel.spec._kernel_view import KernelView
    from heinzel.spec._session_contracts import ActionGate, ProposedCall
    from heinzel.spec._text import clean_text, redact_emails
else:
    from heinzel.kernel import _kernel

    HeadKernel = getattr(_kernel, "HeadKernel", _kernel.Kernel)
    KernelView = getattr(_kernel, "KernelView", _kernel.Kernel)

_CONTRACTS = [
    "ARGUMENT_LIMIT",
    "AUTHENTICATION",
    "CONFIRM_AUTHORIZED",
    "HEAD",
    "RESULT_LIMIT",
    "SERVER",
    "ChatToolError",
    "Kind",
    "Final",
    "Literal",
]
_WRITES = [
    "WriteBudget",
    "_budgets",
    "agent_write",
    "agent_writes",
    "audit_write",
    "command_line",
    "guarded_audit",
    "note_write",
    "shlex",
    "weakref",
    "write_budget",
    "write_log",
    "write_policy",
]
_POLICY = [
    "ActionGate",
    "AgentWriteLog",
    "AgentWrites",
    "Any",
    "BROWSER_MODULE",
    "BaseModel",
    "BrowserBridge",
    "BrowserCaller",
    "BrowserCommitError",
    "Callable",
    "Caller",
    "ChatTool",
    "ChatToolSet",
    "ConfigDict",
    "CurrentUser",
    "FOUND_MODULE",
    "FoundMcpServers",
    "FoundMcpTool",
    "FoundTool",
    "HeinzelError",
    "Mapping",
    "McpChatSessions",
    "PageImage",
    "ProposedCall",
    "ToolProfile",
    "TurnTool",
    "ValidationError",
    "WriteOutcome",
    "_guarded",
    "_pre_parsed",
    "_relayed",
    "_result_text",
    "_tool_presentation",
    "agent_item",
    "arguments_digest",
    "audit",
    "base64",
    "bound_to_caller",
    "browser_caller",
    "calling",
    "chat_tools",
    "clean_text",
    "contextlib",
    "create_model",
    "dataclass",
    "direct_picture",
    "direct_result",
    "direct_tools",
    "found_tools",
    "get_logger",
    "inspect",
    "json",
    "log",
    "log_event",
    "logging",
    "mark_authenticated_presence",
    "pydantic_ai_tools",
    "redact_emails",
    "relay",
    "replace",
    "step",
    "to_jsonable_python",
    "tool_name",
    "untrusted",
]
# Each name of this path: which leaf serves it, under the same name.
_EXPORTS: dict[str, str] = {
    **dict.fromkeys(_CONTRACTS, "contracts"),
    **dict.fromkeys(_WRITES, "writes"),
    **dict.fromkeys(_POLICY, "policy"),
}

# The modules behind this path; the contracts by module name, so a consumer loaded beneath an older `heinzel.spec`
# package needs no attribute of it.
_contracts = importlib.import_module("heinzel.spec._chat_tool_contracts")
_sources: dict[str, _ModuleType] = {"contracts": _contracts, "writes": _writes, "policy": _policy}
_distinct = tuple(_sources.values())
# The kernel types the services' annotations name; a service may not import them.
for _leaf in (_writes, _policy):
    setattr(_leaf, "Exposed", Exposed)  # noqa: B010 - a name the leaf declares for type checkers only

# Where setting a historical name must land: every leaf that reads the name.
_PATCH_POINTS: dict[str, tuple[tuple[_ModuleType, str], ...]] = {
    name: tuple((leaf, name) for leaf in _distinct if name in vars(leaf)) for name in (*_EXPORTS, "Exposed")
}

# The object behind each name of this path, from the leaf that now defines it.
_EXPORTED: dict[str, object] = {name: vars(_sources[kind])[name] for name, kind in _EXPORTS.items()}
_export = _EXPORTED.__getitem__

if not TYPE_CHECKING:
    base64 = _export("base64")
    contextlib = _export("contextlib")
    inspect = _export("inspect")
    json = _export("json")
    logging = _export("logging")
    shlex = _export("shlex")
    weakref = _export("weakref")
    ARGUMENT_LIMIT = _export("ARGUMENT_LIMIT")
    AUTHENTICATION = _export("AUTHENTICATION")
    CONFIRM_AUTHORIZED = _export("CONFIRM_AUTHORIZED")
    HEAD = _export("HEAD")
    RESULT_LIMIT = _export("RESULT_LIMIT")
    SERVER = _export("SERVER")
    ChatToolError = _export("ChatToolError")
    Kind = _export("Kind")
    Final = _export("Final")
    Literal = _export("Literal")
    WriteBudget = _export("WriteBudget")
    _budgets = _export("_budgets")
    agent_write = _export("agent_write")
    agent_writes = _export("agent_writes")
    audit_write = _export("audit_write")
    command_line = _export("command_line")
    guarded_audit = _export("guarded_audit")
    note_write = _export("note_write")
    write_budget = _export("write_budget")
    write_log = _export("write_log")
    write_policy = _export("write_policy")
    ActionGate = _export("ActionGate")
    AgentWriteLog = _export("AgentWriteLog")
    AgentWrites = _export("AgentWrites")
    Any = _export("Any")
    BROWSER_MODULE = _export("BROWSER_MODULE")
    BaseModel = _export("BaseModel")
    BrowserBridge = _export("BrowserBridge")
    BrowserCaller = _export("BrowserCaller")
    BrowserCommitError = _export("BrowserCommitError")
    Callable = _export("Callable")
    Caller = _export("Caller")
    ChatTool = _export("ChatTool")
    ChatToolSet = _export("ChatToolSet")
    ConfigDict = _export("ConfigDict")
    CurrentUser = _export("CurrentUser")
    FOUND_MODULE = _export("FOUND_MODULE")
    FoundMcpServers = _export("FoundMcpServers")
    FoundMcpTool = _export("FoundMcpTool")
    FoundTool = _export("FoundTool")
    HeinzelError = _export("HeinzelError")
    Mapping = _export("Mapping")
    McpChatSessions = _export("McpChatSessions")
    PageImage = _export("PageImage")
    ProposedCall = _export("ProposedCall")
    ToolProfile = _export("ToolProfile")
    TurnTool = _export("TurnTool")
    ValidationError = _export("ValidationError")
    WriteOutcome = _export("WriteOutcome")
    _guarded = _export("_guarded")
    _pre_parsed = _export("_pre_parsed")
    _relayed = _export("_relayed")
    _result_text = _export("_result_text")
    _tool_presentation = _export("_tool_presentation")
    agent_item = _export("agent_item")
    arguments_digest = _export("arguments_digest")
    audit = _export("audit")
    bound_to_caller = _export("bound_to_caller")
    browser_caller = _export("browser_caller")
    calling = _export("calling")
    chat_tools = _export("chat_tools")
    clean_text = _export("clean_text")
    create_model = _export("create_model")
    dataclass = _export("dataclass")
    direct_picture = _export("direct_picture")
    direct_result = _export("direct_result")
    direct_tools = _export("direct_tools")
    found_tools = _export("found_tools")
    get_logger = _export("get_logger")
    log = _export("log")
    log_event = _export("log_event")
    mark_authenticated_presence = _export("mark_authenticated_presence")
    pydantic_ai_tools = _export("pydantic_ai_tools")
    redact_emails = _export("redact_emails")
    relay = _export("relay")
    replace = _export("replace")
    step = _export("step")
    to_jsonable_python = _export("to_jsonable_python")
    tool_name = _export("tool_name")
    untrusted = _export("untrusted")

__all__ = [
    "ARGUMENT_LIMIT",
    "AUTHENTICATION",
    "BROWSER_MODULE",
    "CONFIRM_AUTHORIZED",
    "FOUND_MODULE",
    "HEAD",
    "RESULT_LIMIT",
    "SERVER",
    "TYPE_CHECKING",
    "ActionGate",
    "AgentWriteLog",
    "AgentWrites",
    "Any",
    "BaseModel",
    "BrowserBridge",
    "BrowserCaller",
    "BrowserCommitError",
    "Callable",
    "Caller",
    "ChatTool",
    "ChatToolError",
    "ChatToolSet",
    "ConfigDict",
    "CurrentUser",
    "Exposed",
    "Final",
    "FoundMcpServers",
    "FoundMcpTool",
    "FoundTool",
    "HeadKernel",
    "HeinzelError",
    "KernelView",
    "Kind",
    "Literal",
    "Mapping",
    "McpChatSessions",
    "PageImage",
    "ProposedCall",
    "ToolProfile",
    "TurnTool",
    "ValidationError",
    "WriteBudget",
    "WriteOutcome",
    "agent_item",
    "agent_write",
    "agent_writes",
    "arguments_digest",
    "audit",
    "audit_write",
    "base64",
    "bound_to_caller",
    "browser_caller",
    "calling",
    "chat_tools",
    "clean_text",
    "command_line",
    "contextlib",
    "create_model",
    "dataclass",
    "direct_picture",
    "direct_result",
    "direct_tools",
    "exposed",
    "found_tools",
    "get_logger",
    "guarded_audit",
    "input_schema",
    "inspect",
    "json",
    "log",
    "log_event",
    "logging",
    "mark_authenticated_presence",
    "note_write",
    "pydantic_ai_tools",
    "redact_emails",
    "relay",
    "replace",
    "shlex",
    "step",
    "to_jsonable_python",
    "tool_name",
    "untrusted",
    "weakref",
    "write_budget",
    "write_log",
    "write_policy",
]


keep_patch_points(__name__)

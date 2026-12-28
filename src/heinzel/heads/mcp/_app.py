"""Build the MCP application and mount its declared workspace and chat tools."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import TYPE_CHECKING, Literal

from mcp.server import MCPServer
from mcp.server.auth.settings import AuthSettings
from mcp.types import ToolAnnotations
from pydantic import AnyHttpUrl

from heinzel import __version__
from heinzel.heads import mcp
from heinzel.heads._crew_server import mount_for_tokens
from heinzel.heads._exposure import MCP_HTTP, Exposed, exposed
from heinzel.heads._served_tools import bind_served_tools
from heinzel.heads.mcp._auth import with_readable_devices
from heinzel.heads.mcp._skills import add_skills
from heinzel.kernel import HeinzelError
from heinzel.kernel.ai import _agents
from heinzel.kernel.session._chat_tools import ChatTool, agent_item
from heinzel.kernel.session._chat_tools import chat_tools as chat_toolset

if TYPE_CHECKING:
    from mcp.server.auth.provider import TokenVerifier
    from mcp.server.transport_security import TransportSecuritySettings

    from heinzel.kernel._head_view import HeadKernel
else:
    from heinzel.kernel import _kernel

    HeadKernel = getattr(_kernel, "HeadKernel", _kernel.Kernel)


ChatToolSet = _agents.ChatToolSet

type WorkspaceHandler = Callable[[Exposed, tuple[str, object] | None], Callable[..., object]]


def http_auth(settings: type[AuthSettings], issuer: AnyHttpUrl, read_scope: str) -> AuthSettings:
    """Configure bearer authentication without advertising an OAuth resource server."""
    return settings(
        issuer_url=issuer,
        resource_server_url=None,
        validate_token_resource=False,
        required_scopes=[read_scope],
    )


def http_security(
    settings: type[TransportSecuritySettings], allowed_hosts: tuple[str, ...]
) -> TransportSecuritySettings:
    """Permit loopback and explicitly allowed hosts with their own HTTPS origins."""
    # MCP agents send no Origin; browser pages must come from an allowed host's own HTTPS origin.
    return settings(
        enable_dns_rebinding_protection=True,
        allowed_hosts=["127.0.0.1:*", "localhost:*", "[::1]:*", *allowed_hosts],
        allowed_origins=[f"https://{name}" for name in allowed_hosts],
    )


def make_server(
    instructions: str,
    verifier: TokenVerifier | None,
    *,
    auth: AuthSettings | None,
    server_type: type[MCPServer] = MCPServer,
) -> MCPServer:
    """Create the SDK server with the authentication policy selected by the transport."""
    return server_type(
        name="heinzel",
        title="Heinzelmännchen",
        version=__version__,
        instructions=instructions,
        token_verifier=verifier,
        auth=auth,
    )


def mount_workspace_tools(server: MCPServer, kernel: HeadKernel, head: str, handler: WorkspaceHandler) -> None:
    """Register each exposed workspace operation and its non-conflicting legacy tool names."""
    items = exposed(kernel, head)
    names = {item.name for item in items}
    for item in items:
        if item.record.qualname == "system.runner.chat" and item.operation.name == "confirm-authorized-mcp":
            continue  # only a chat's own pipe may consume a person's authorization, for that chat
        annotations = ToolAnnotations(
            read_only_hint=item.operation.read_only, destructive_hint=not item.operation.read_only
        )
        tool_item = agent_item(item)
        server.add_tool(
            handler(tool_item, None),
            name=tool_item.name,
            description=item.operation.summary,
            annotations=annotations,
        )
        # A deprecated tool name must leave all current names and previously mounted aliases intact (ADR 0051).
        for old in item.operation.aliases:
            if (alias := old.replace(" ", "_").replace("-", "_")) in names:
                continue
            names.add(alias)
            server.add_tool(
                handler(tool_item, (alias, item.returns)),
                name=alias,
                description=f"Deprecated: use `{item.name}`, which this runs; goes in the next minor release. "
                f"{item.operation.summary}",
                annotations=annotations,
            )


def mount_chat_tools(
    server: MCPServer, tools: Sequence[ChatTool], handler: Callable[[ChatTool], Callable[..., object]]
) -> None:
    """Register the already selected tools of one chat with their public descriptions and annotations."""
    for chat_item in tools:
        server.add_tool(
            handler(chat_item),
            name=chat_item.name,
            description=chat_item.description,
            annotations=ToolAnnotations(read_only_hint=chat_item.read_only, destructive_hint=not chat_item.read_only),
        )


def build(
    kernel: HeadKernel,
    transport: Literal["stdio", "streamable-http"] = "stdio",
    *,
    chat: str | None = None,
    chat_tools: ChatToolSet = "everyday",
    tokens: mcp.TokenStore | None = None,
) -> MCPServer:
    """An MCP server with one tool per exposed operation; for one chat session's agent when `chat` is given.

    A chat's agent gets the everyday operations only (ADR 0041) unless `chat_tools` is `all`: every tool's schema is
    sent with every message, so 24 tools instead of 75 halve what a short message costs (ADR 0057).

    Over streamable HTTP the operations restricted to stdio (`mcp-stdio` in their `heads`, such as installing
    plugins) are left out, every request needs a bearer token from `tokens` (ADR 0142), and a tool that is not
    read-only needs a token with the write scope; HTTP without `tokens` refuses every request and every tool call.
    Over stdio, outside a chat, skills are prompts and resources.

    Raises:
        HeinzelError: If the personal check-in tool profile is requested for a chat without its durable context.
    """
    bind_served_tools(kernel)
    if chat is not None and transport != "stdio":
        msg = "A chat's tools are served over stdio only, never on a port."
        raise HeinzelError(msg)
    verifier = mcp.verifier_for(transport, tokens)
    auth = None if verifier is None else http_auth(AuthSettings, AnyHttpUrl(mcp.NO_ISSUER), mcp.READ)
    instructions = mcp.INSTRUCTIONS if chat is None else mcp.CHAT_INSTRUCTIONS
    server = make_server(instructions, verifier, auth=auth, server_type=mcp.MCPServer)
    if verifier is not None and tokens is not None:
        with_readable_devices(server, tokens)
    if chat is not None:
        # The private pipe of one chat turn: a thin adapter over the turn's direct toolset and its one policy.
        selected = chat_toolset(kernel, chat, chat_tools)
        if any(chat_item.heinzel is not None for chat_item in selected):
            # Only the browser relay rebuilds an actions chat's tools; a pipe for it would be a second way in.
            msg = "A Heinzel's actions chat has no pipe: its turn calls its tools inside hz (ADR 0162)."
            raise HeinzelError(msg)
        mount_chat_tools(server, selected, mcp.chat_tool)
        return server
    local = transport == "stdio"

    handler = mcp.workspace_tool_handler(kernel, local=local)
    mount_workspace_tools(server, kernel, mcp.HEAD if local else MCP_HTTP, handler)
    if not local:
        mount_for_tokens(server, kernel)
    if local:  # skills may be internal: only for a client that started hz as you
        add_skills(server, kernel)
    return server


# Older wheels resolve this callable through the published package path.
build.__module__ = "heinzel.heads.mcp"

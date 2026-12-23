"""Serving the MCP head over stdio or authenticated streamable HTTP.

Every collaborator resolves through the `heinzel.heads.mcp` facade at call time, so historical patches of
`mcp.boot`, `mcp.build`, `mcp.http_server`, `mcp.MCPServer`, `mcp.tokens_for_user` and the reachability check keep
steering a server started through `mcp.serve`.
"""

from __future__ import annotations

import sys
from typing import TYPE_CHECKING, Literal

from heinzel.services.core._activity import sampling
from heinzel.services.core._service_log import service_log
from heinzel.services.install._bytecode import keep_out_of_tool

if TYPE_CHECKING:
    from types import ModuleType

    from mcp.server import MCPServer
    from mcp.server.transport_security import TransportSecuritySettings

    from heinzel.heads.mcp import TokenStore
    from heinzel.kernel._head_view import HeadKernel
    from heinzel.kernel.ai._agents import ChatToolSet


def _head() -> ModuleType:
    """The MCP facade, whose current bindings are the historical patch seams."""
    return sys.modules[__package__ or "heinzel.heads.mcp"]


def serve(  # noqa: PLR0913 - one parameter per option of `hz system serve mcp`
    transport: Literal["stdio", "streamable-http"],
    host: str,
    port: int,
    *,
    chat: str | None,
    chat_tools: ChatToolSet,
    expose: bool,
    allowed_hosts: tuple[str, ...],
    tokens: TokenStore | None,
) -> None:
    """Boot the kernel and serve its operations over `transport` until interrupted; for one chat over stdio only.

    Raises:
        HeinzelError: If `chat` is given with another transport than stdio, the host is not loopback without
            `expose`, or no MCP token exists.
    """
    mcp = _head()
    if chat is not None and transport != "stdio":
        msg = "A chat's tools are served over stdio only, never on a port."
        raise mcp.HeinzelError(msg)
    kernel = mcp.boot()
    keep_out_of_tool(kernel)
    # A long-lived process: it shows where its CPU time goes, unless that is switched off (ADR 0184).
    with service_log(), sampling("mcp", kernel.settings.state_dir, enabled=kernel.settings.activity_sampling):
        if transport == "stdio":
            mcp.build(kernel, transport, chat=chat, chat_tools=chat_tools).run("stdio")
            return
        server, security = mcp.http_server(kernel, host, expose=expose, allowed_hosts=allowed_hosts, tokens=tokens)
        server.run("streamable-http", host=host, port=port, transport_security=security)


def http_server(
    kernel: HeadKernel, host: str, *, expose: bool, allowed_hosts: tuple[str, ...], tokens: TokenStore | None
) -> tuple[MCPServer, TransportSecuritySettings]:
    """The authenticated streamable-HTTP server and its Host/Origin checks, after the exposure and token checks.

    Raises:
        HeinzelError: If the host is not loopback without `expose`, or no unexpired MCP token exists.
    """
    mcp = _head()
    mcp.require_reachable_only_as_asked(host, expose=expose, allowed_hosts=allowed_hosts)
    store: TokenStore = tokens or mcp.tokens_for_user()
    if not store.active():
        msg = (
            "MCP over HTTP needs a token for each agent first: "
            "`hz system serve mcp-token create --actor NAME --scope read` (or write)"
        )
        raise mcp.HeinzelError(msg)
    security: TransportSecuritySettings = mcp.http_security(mcp.TransportSecuritySettings, allowed_hosts)
    server: MCPServer = mcp.build(kernel, "streamable-http", tokens=store)
    return server, security

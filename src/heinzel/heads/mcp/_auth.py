"""MCP over HTTP: the bearer check against the owner's MCP tokens (ADR 0142).

Collaborators resolve through the `heinzel.heads.mcp` facade at call time, so historical patches of
`mcp.TokenVerifier`, `mcp.log_event`, `mcp.audit`, `mcp.SCOPES` and `mcp.AccessToken` keep their effect.
"""

from __future__ import annotations

import logging
import sys
from typing import TYPE_CHECKING, Literal

if TYPE_CHECKING:
    from heinzel.heads import mcp
else:
    # The facade is already initializing; its live bindings are the historical patch seams.
    mcp = sys.modules[__package__]


class TokenVerifier:
    """The MCP SDK's bearer check against the owner's MCP tokens: every HTTP request, before any MCP message."""

    def __init__(self, tokens: mcp.TokenStore | None) -> None:
        """Check presented tokens against `tokens`; with none, every token is refused."""
        self.tokens = tokens

    async def verify_token(self, token: str) -> mcp.AccessToken | None:
        """The verified access of an unexpired token, or None, which the SDK answers with HTTP 401.

        A refusal is logged as `mcp.http.auth` with its reason; the token and its digest never are.
        """
        record, reason = (None, "no-tokens") if self.tokens is None else self.tokens.verify(token)
        if record is None:
            mcp.log_event(mcp.audit, "mcp.http.auth", level=logging.WARNING, outcome="refused", reason=reason)
            return None
        access: mcp.AccessToken = mcp.AccessToken(
            token=token,
            client_id=record.id,
            subject=record.actor,
            scopes=list(mcp.SCOPES[record.scope]),
            expires_at=int(record.expires.timestamp()),
        )
        return access


def verifier(transport: Literal["stdio", "streamable-http"], tokens: mcp.TokenStore | None) -> TokenVerifier | None:
    """The bearer check HTTP requires; stdio has none, its client started hz as the person.

    HTTP always gets the SDK's auth middleware: without `tokens` it refuses every bearer, so an app built that way
    (a test listing the HTTP tools, a plugin's contract check) is shut over the wire, not open.
    """
    if transport == "stdio":
        return None
    check: TokenVerifier = mcp.TokenVerifier(tokens)
    return check


# Pickles and older wheels resolve the class through the published package path.
TokenVerifier.__module__ = "heinzel.heads.mcp"

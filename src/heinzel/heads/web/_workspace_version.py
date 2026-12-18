"""The route of the workspace handshake: the facts come from the client context, the head only serves them."""

from datetime import UTC, datetime
from ipaddress import ip_address
from typing import TYPE_CHECKING

from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse

if TYPE_CHECKING:
    from heinzel.kernel import _head_view

from heinzel.modules.system import client as _client
from heinzel.modules.system.client import (
    WorkspacePublicVersion,
    WorkspaceVersion,
    observe_public_workspace_version,
    observe_workspace_version,
)

SlowWorkspaceFacts = _client.SlowWorkspaceFacts
"""The cache of the slow facts. Read at call time, so setting it here (a test's `monkeypatch`) applies."""

_MAX_PORT = 65_535
PUBLIC_VERSION_ROUTE = "/api/workspace-version/public"
"""The running and installed release and the channel without a sign-in, for the apps' workspace list."""


def _backend_ip(server: object) -> str | None:
    """Accept only a concrete local socket IP; never resolve names or trust forwarded headers."""
    match server:
        case [str() as host, int() as port] if "%" not in host and type(port) is int and 0 < port <= _MAX_PORT:
            pass
        case _:
            return None
    try:
        address = ip_address(host)
    except ValueError:
        return None
    return None if address.is_unspecified else str(address)


def add_workspace_version(app: FastAPI, kernel: "_head_view.HeadKernel") -> None:
    """Expose transport status only behind the web API's existing authentication middleware."""
    initialized = datetime.now(UTC)
    # The installed-version and daemon checks can take seconds; answer from their last result (iPhone waits 5 s).
    facts = SlowWorkspaceFacts(kernel)

    @app.get("/workspace-version", tags=["web"])
    def workspace_version(request: Request, response: Response) -> WorkspaceVersion:
        response.headers["Cache-Control"] = "no-store"
        result = observe_workspace_version(kernel, initialized, facts)
        result.web.backend_ip = _backend_ip(request.scope.get("server"))
        return result


def add_public_workspace_version(app: FastAPI, kernel: "_head_view.HeadKernel") -> None:
    """Answer the release this Mac runs and has installed and its channel, without the token.

    Register on the outer app before `/api` is mounted. The outer app's Host and Origin checks still apply. Nothing
    else of the handshake (install source, daemon, socket address, machine) is public: those stay behind
    `/api/workspace-version`. The installed version comes from the same off-request check as the handshake's.
    """
    facts = SlowWorkspaceFacts(kernel)

    @app.get(PUBLIC_VERSION_ROUTE, include_in_schema=False)
    def public_version() -> JSONResponse:
        answer: WorkspacePublicVersion = observe_public_workspace_version(kernel, facts)
        return JSONResponse(answer.model_dump(mode="json"), headers={"Cache-Control": "no-store"})

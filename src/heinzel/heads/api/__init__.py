"""The REST head: every operation becomes an HTTP endpoint with an OpenAPI schema (served at `/docs`).

Read-only operations default to `GET` and the others to `POST`. Private operations may opt into a bounded JSON body
and `POST` even for reads. A `HeinzelError` becomes `400 {"error": ...}`. An operation whose exit code would be
non-zero answers `503`, so `GET /system/doctor` doubles as a health probe.

The default server has no authentication, so it answers only requests that name a loopback host (or one listed in
`[hz] api_allowed_hosts`) on its own port, and refuses requests from another origin with `403`: a web page in your
browser can reach `127.0.0.1` too, directly or through DNS rebinding, and must not be able to call operations.
Operations that spend money or act unattended (`hz heinzel wake`, `hz system daemon tick`) aren't exposed here.

The web head (`hz ui serve`) mounts the same endpoints with `head="web"` and a per-session `token`:
every request must then
carry the token as `Authorization: Bearer <token>` as well, and the operations that list the `web` head are exposed too.
An explicit private API uses an expiring server-scoped bearer (`hz system serve api --private`), includes declared
private operations, and shares the kernel's trusted CurrentUser context (ADR 0068). It never treats a bearer as
human approval. Authenticated heads also get `POST /stream/<path>` for each operation, answering with server-sent
events as it runs
(`heinzel.heads._stream`, ADR 0045).
"""

import hmac
import inspect
from collections.abc import Awaitable, Callable, Coroutine, Iterable
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Any, Literal, get_args, get_origin

from fastapi import Body, Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute
from fastapi.security import HTTPBearer
from pydantic import ConfigDict, create_model
from pydantic.fields import FieldInfo
from starlette.types import Message

from heinzel import __version__ as __version__
from heinzel.heads import _kit as _kit
from heinzel.heads._exposure import API_PRIVATE, Exposed, exposed
from heinzel.heads._kit import (
    API_HOST_HELP,
    DEFAULT_PORTS,
    FORBIDDEN,
    LOOPBACK,
    WEB_HOST_HELP,
    refusal,
    request_refusal,
)
from heinzel.heads._presence import mark_authenticated_presence
from heinzel.heads._served_tools import bind_served_tools
from heinzel.heads._stream import error_body, request_person, streamed
from heinzel.heads.api import _app, _auth, _routes
from heinzel.heads.api._auth import ApiBearer
from heinzel.heads.api._routes import UNAVAILABLE, bind_routes, endpoint, stream_endpoint
from heinzel.kernel import CallIdentity, CurrentUser, HeinzelError, Kernel, boot
from heinzel.kernel._errors import NotSupportedError, SubscriptionUsageLimitError
from heinzel.kernel._identity import LOCAL_PERMISSIONS
from heinzel.kernel.ai._agent_writes import calling

__all__ = [
    "API_HOST_HELP",
    "API_PRIVATE",
    "DEFAULT_PORTS",
    "FORBIDDEN",
    "HEAD",
    "LOCAL_PERMISSIONS",
    "LOOPBACK",
    "UNAUTHORIZED",
    "UNAVAILABLE",
    "UTC",
    "WEB_HOST_HELP",
    "APIRoute",
    "Annotated",
    "Any",
    "ApiBearer",
    "Awaitable",
    "Body",
    "CallIdentity",
    "Callable",
    "ConfigDict",
    "Coroutine",
    "CurrentUser",
    "Depends",
    "Exposed",
    "FastAPI",
    "FieldInfo",
    "HTTPBearer",
    "HTTPException",
    "HeinzelError",
    "Iterable",
    "JSONResponse",
    "Kernel",
    "Literal",
    "Message",
    "NotSupportedError",
    "Path",
    "Query",
    "Request",
    "RequestValidationError",
    "Response",
    "SubscriptionUsageLimitError",
    "bind_routes",
    "bind_served_tools",
    "boot",
    "bounded_body_route",
    "build",
    "calling",
    "create_model",
    "datetime",
    "endpoint",
    "error_body",
    "exposed",
    "get_args",
    "get_origin",
    "hmac",
    "inspect",
    "mark_authenticated_presence",
    "normal_body",
    "parameters",
    "refusal",
    "request_person",
    "request_refusal",
    "serve",
    "stream_endpoint",
    "streamed",
]

_error_response = _app.error_response
_invalid_request = _app.invalid_request
_authorized = _auth.authorized
_arguments = _routes.arguments
bounded_body_route = _routes.bounded_body_route
_bounded_body_route = bounded_body_route
normal_body = _routes.normal_body
_normal_body = normal_body
parameters = _routes.parameters
_parameters = parameters
_query = _routes.query_parameter
_bind_auth = _auth.bind_auth
_validate_auth = _auth.validate_auth

HEAD = "api"
UNAUTHORIZED = 401


build = _app.build


def check_credentials(head: str, token: str | None, credentials: ApiBearer | None, audience: str | None) -> None:
    """Apply the public head's credential policy before constructing any routes."""
    _validate_auth(head, token, credentials, audience)


def bind_authentication(  # noqa: PLR0913 - the build options governing request authorization
    app: FastAPI,
    user: CurrentUser,
    *,
    port: int | None,
    allowed_hosts: Iterable[str],
    allowed_origins: frozenset[str] | Callable[[], frozenset[str]],
    head: str,
    token: str | None,
    accept: Callable[[str], str | None] | None,
    credentials: ApiBearer | None,
    audience: str | None,
    clock: Callable[[], datetime],
) -> None:
    """Attach the configured head middleware before exposing routes."""
    _bind_auth(
        app,
        user,
        port=port,
        allowed_hosts=allowed_hosts,
        allowed_origins=allowed_origins,
        head=head,
        token=token,
        accept=accept,
        credentials=credentials,
        audience=audience,
        clock=clock,
    )


def bind_error_handlers(app: FastAPI, *, private: bool) -> None:
    """Bind historical response hooks to FastAPI's validation and operation errors."""
    app.exception_handler(RequestValidationError)(_invalid_request)

    @app.exception_handler(HeinzelError)
    async def heinzel_error(request: object, exc: HeinzelError) -> JSONResponse:  # noqa: ARG001 - FastAPI signature
        return _error_response(exc, private=private)


def authorization_allowed(
    request: Request, header: str, bearer: bytes, accept: Callable[[str], str | None] | None
) -> bool:
    """Resolve the historical authorization hook for each request."""
    return _authorized(request, header, bearer, accept)


def loopback_hosts() -> frozenset[str]:
    """Resolve the historical host policy when middleware is built."""
    return _kit.LOOPBACK


def serve(
    host: str = "127.0.0.1",
    port: int = 8000,
    *,
    private: bool = False,
    credential_file: Path | None = None,
    announce: Callable[[str], None] | None = None,
) -> None:
    """Boot the kernel and serve public operations, or authenticated private operations with an owner-only credential.

    Raises:
        HeinzelError: If private identity or credential storage is unsafe.
    """
    import secrets  # noqa: PLC0415 - only needed when starting a private server

    import uvicorn  # noqa: PLC0415 - only needed when serving

    kernel = boot()
    if not private:
        uvicorn.run(build(kernel, port=port, allowed_hosts=kernel.settings.api_allowed_hosts), host=host, port=port)
        return
    audience = f"hz-private-api:{secrets.token_hex(16)}"
    credential = ApiBearer.issue(kernel.resolve(CurrentUser).owner(), audience)
    destination = (
        credential_file or kernel.resolve(CurrentUser).directory.parent / "api" / f"{credential.credential_id}.json"
    )
    credential.write(destination)
    if announce is not None:
        announce(f"Private API credential saved to {destination}; expires {credential.expires_at.isoformat()}")
    app = build(
        kernel,
        port=port,
        allowed_hosts=kernel.settings.api_allowed_hosts,
        credentials=credential,
        audience=audience,
    )
    uvicorn.run(app, host=host, port=port)

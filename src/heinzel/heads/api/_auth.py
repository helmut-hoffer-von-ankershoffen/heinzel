"""Expiring private-API bearer credentials, scoped to one server audience (ADR 0068).

A bearer authenticates access to private operations; it is never proof of a human decision. The issuing server
keeps its credential in memory and writes the one-time client copy only to an owner-only file, never to a URL.
"""

import contextlib
import hmac
import json
import os
import secrets
import stat
from collections.abc import Awaitable, Callable, Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from http import HTTPStatus
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse

from heinzel.heads._exposure import API_PRIVATE
from heinzel.heads._kit import PictureKey, SessionKey, picture_refusal
from heinzel.kernel import CurrentUser, HeinzelError
from heinzel.kernel._identity import LOCAL_PERMISSIONS, LOCAL_READ_PERMISSIONS, CallIdentity, Principal
from heinzel.services.core._afresh import HEADER as AFRESH
from heinzel.services.core._afresh import asking_afresh
from heinzel.services.core._paired_devices import UNREADABLE, DevicesUnavailableError
from heinzel.spec._between_chats import AUDIENCE

DIRECTORY_MODE = 0o700
FILE_MODE = 0o600
LIFETIME = timedelta(hours=12)


@dataclass(frozen=True, slots=True)
class ApiBearer:
    """One short-lived credential whose provenance the server, not a request, supplies."""

    principal: Principal
    audience: str
    credential_id: str
    secret: str = field(repr=False)
    expires_at: datetime
    permissions: frozenset[str] = frozenset()

    @classmethod
    def issue(cls, principal: Principal, audience: str, *, now: datetime | None = None) -> "ApiBearer":
        """Issue an in-memory server credential; its secret is returned only to the trusted starter."""
        return cls(
            principal,
            audience,
            secrets.token_hex(8),
            f"hzapi_{secrets.token_urlsafe(32)}",
            (now or datetime.now(UTC)) + LIFETIME,
            LOCAL_PERMISSIONS,
        )

    def authenticate(self, header: str, audience: str, *, now: datetime) -> CallIdentity | None:
        """Verify this exact audience, expiry and bearer before establishing call context."""
        if audience != self.audience or now >= self.expires_at:
            return None
        if not self.secret or not hmac.compare_digest(header.encode(), f"Bearer {self.secret}".encode()):
            return None
        return CallIdentity(self.principal, "api-bearer", self.credential_id, self.audience, self.permissions)

    def write(self, path: Path) -> None:
        """Write the client copy once to a private file without replacing or following any existing target.

        Raises:
            HeinzelError: If the destination is unsafe, already exists or cannot be written.
        """
        try:
            path.parent.mkdir(mode=DIRECTORY_MODE, parents=True, exist_ok=True)
            folder = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
            try:
                info = os.fstat(folder)
                if info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != DIRECTORY_MODE:
                    msg = "Private API credential directories must be owner-only and owned by you"
                    raise HeinzelError(msg)
                self._publish(folder, path.name)
                os.fsync(folder)
            finally:
                os.close(folder)
        except OSError:
            msg = "The private API credential file cannot be written safely; choose a new owner-only destination"
            raise HeinzelError(msg) from None

    def _publish(self, folder: int, name: str) -> None:
        temporary = f".credential-{secrets.token_hex(12)}"
        descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, FILE_MODE, dir_fd=folder)
        try:
            payload = {
                "audience": self.audience,
                "credential_id": self.credential_id,
                "expires_at": self.expires_at.isoformat(),
                "token": self.secret,
            }
            with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
                json.dump(payload, handle)
                handle.write("\n")
                handle.flush()
                os.fsync(handle.fileno())
            # A same-directory link publishes complete bytes and fails if any target already exists.
            os.link(temporary, name, src_dir_fd=folder, dst_dir_fd=folder, follow_symlinks=False)
        finally:
            with contextlib.suppress(FileNotFoundError):
                os.unlink(temporary, dir_fd=folder)


ERRAND = "heinzel.errand"
"""Where the scope of a request names the connection of another workspace it is done for (ADR 0243)."""


def bind_auth(  # noqa: PLR0913 - the build options governing request authorization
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
    """Register origin checks and per-request identity before dispatching operations."""
    from heinzel.heads import api  # noqa: PLC0415 - historical patchpoints

    hosts = api.loopback_hosts() | {host.strip().lower() for host in allowed_hosts}
    bearer = f"Bearer {token}".encode() if token is not None else b""

    @app.middleware("http")
    async def local_only(request: Request, call_next: Callable[[Request], Awaitable[Response]]) -> Response:
        headers = request.headers
        active_origins = allowed_origins() if callable(allowed_origins) else allowed_origins
        if problem := api.request_refusal(
            headers,
            hosts,
            port,
            allowed_origins=active_origins,
            host_help=api.WEB_HOST_HELP if head == "web" else api.API_HOST_HELP,
        ):
            return JSONResponse(status_code=api.FORBIDDEN, content={"error": problem})
        identity: CallIdentity | None = None
        if credentials is not None:
            identity = credentials.authenticate(headers.get("authorization", ""), audience or "", now=clock())
        elif token is not None:
            try:
                identity = _web_identity(request, user, bearer, accept)
            except DevicesUnavailableError:
                return devices_unavailable()
        if (token is not None or credentials is not None) and identity is None:
            problem = "Refused: supply Authorization: Bearer with a valid, unexpired credential for this server"
            return JSONResponse(
                status_code=api.UNAUTHORIZED, content={"error": problem}, headers={"WWW-Authenticate": "Bearer"}
            )
        if getattr(request.state, "auth", None) == "picture" and (
            problem := picture_refusal(request.method, request.url.path)
        ):
            return JSONResponse(status_code=api.FORBIDDEN, content={"error": problem})
        # Explicitly clear inherited identity for public REST, even if its server was started from a local call.
        with user.using(identity), asking_afresh(AFRESH in headers):
            response = await call_next(request)
        if token is not None or credentials is not None:
            response.headers["Cache-Control"] = "no-store"
        return response


def _web_identity(
    request: Request, user: CurrentUser, bearer: bytes, accept: Callable[[str], str | None] | None
) -> CallIdentity | None:
    """Who asks, by a session or a paired device's token; None when it is neither."""
    from heinzel.heads import api  # noqa: PLC0415 - historical patchpoints

    # Only the web head itself puts this into a scope, for a request it makes in this process: no header can.
    if isinstance(errand := request.scope.get(ERRAND), str):
        return CallIdentity(user.owner(), "web-device", errand, AUDIENCE, LOCAL_PERMISSIONS)
    if not api.authorization_allowed(request, request.headers.get("authorization", ""), bearer, accept):
        return None
    if request.state.auth == "picture":
        return CallIdentity(user.owner(), "web-session", "picture", "hz-web", LOCAL_READ_PERMISSIONS)
    method: Literal["web-device", "web-session"] = "web-device" if request.state.auth == "device" else "web-session"
    return CallIdentity(user.owner(), method, getattr(request.state, "device", "session"), "hz-web", LOCAL_PERMISSIONS)


def devices_unavailable() -> JSONResponse:
    """The answer while the list of paired devices can't be read; at a 401 an app would forget a key that is good."""
    return JSONResponse(
        status_code=HTTPStatus.SERVICE_UNAVAILABLE,
        content={"error": UNREADABLE},
        headers={"Cache-Control": "no-store", "Retry-After": "5"},
    )


def validate_auth(head: str, token: str | None, credentials: ApiBearer | None, audience: str | None) -> None:
    """Validate head and credential configuration before assembling routes.

    Raises:
        HeinzelError: If the head or its credential configuration is invalid.
    """
    if head not in {"api", "web", API_PRIVATE}:
        msg = "The API can expose only public, authenticated private or paired web operations"
        raise HeinzelError(msg)
    if head == API_PRIVATE and credentials is None:
        msg = "The private API head requires an expiring server-scoped credential"
        raise HeinzelError(msg)
    if head == "web" and token is None and credentials is None:
        msg = "Private API and web heads require authentication before routes are built"
        raise HeinzelError(msg)
    if token == "" or (
        credentials is not None and (token is not None or not audience or audience != credentials.audience)
    ):
        msg = "Private API authentication requires a nonempty credential and matching server audience"
        raise HeinzelError(msg)


def authorized(request: Request, header: str, bearer: bytes, accept: Callable[[str], str | None] | None) -> bool:
    """Whether `header` carries the session token or, through `accept`, another one; notes which in the request."""
    if hmac.compare_digest(header.encode(), bearer):
        request.state.auth = "session"
        return True
    scheme, _, presented = header.partition(" ")
    owner = accept(presented) if accept is not None and scheme == "Bearer" and presented else None
    if isinstance(owner, PictureKey):
        request.state.auth = "picture"
    elif isinstance(owner, SessionKey):  # one of the web head's sign-in links
        request.state.auth, request.state.session = "session", str(owner)
    elif owner is not None:
        request.state.auth, request.state.device = "device", owner
    return owner is not None


# Historical private entry points retain the implementation object identity.
_authorized = authorized

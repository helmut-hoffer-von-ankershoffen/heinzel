"""MCP for outside agents at `/mcp` on the web server, switched by `[hz] mcp_http` (ADR 0162, amending ADR 0142).

The streamable-HTTP MCP head of ADR 0142 is a path of the one web server (port `[hz] ui_port`, which Tailscale Serve
covers too), not a process of its own. It is shut by default: while `mcp_http` is off every request to `/mcp` is a
plain 404, outside the page fallback, and nothing of the MCP head is built. The setting is read again with each
request (at most once a second), so `hz system serve mcp-start`, `mcp-stop` and Settings → MCP act at once, and
each shows what the other did. Switching it off ends the open MCP sessions, and revoking a token ends its streams.

Who gets in is decided in two places, neither of them the page's session: the web head's own guard (Host and Origin,
as for `/api`) runs before this path, and the MCP SDK's bearer check then accepts only an unexpired `hzmcp_` token
from `McpTokens`; a read token calls read-only tools only (`heads/mcp`). The UI's session or device token never
authenticates here, and an MCP token never authenticates `/api`.

Tokens are made, listed and revoked by the person under `/api/_web/mcp` (`add_routes`), never as operations, so no MCP
head offers them.
"""

import asyncio
import contextlib
import logging
import time
from collections.abc import Callable
from datetime import timedelta
from typing import TYPE_CHECKING, Literal

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from starlette.datastructures import Headers
from starlette.routing import Route
from starlette.types import ASGIApp, Receive, Scope, Send

from heinzel.heads.web._removed import while_allowed
from heinzel.heads.web._shutdown import Stopping
from heinzel.kernel import KERNEL_SECTION, ConfigEditor, HeinzelError, Settings

if TYPE_CHECKING:
    from mcp.server.streamable_http_manager import StreamableHTTPSessionManager

    from heinzel.kernel import _head_view

from heinzel.modules.system.client import McpToken, McpTokens

PATH = "/mcp"
SETTING = "hz.mcp_http"
REREAD_SECONDS = 1.0
"""How stale the switch may be: a request reads the configuration again when its last read is older than this."""
NOT_FOUND = 404
FORBIDDEN = 403
log = logging.getLogger(__name__)
Reread = Callable[[], bool]


def enabled_in(kernel: "_head_view.HeadKernel") -> bool:
    """Whether `[hz] mcp_http` is on in the configuration as it is now; an unreadable file keeps this server's own."""
    try:
        return kernel.config.reread().settings(Settings, KERNEL_SECTION).mcp_http
    except Exception:  # noqa: BLE001 - a damaged file must not open the door: fall back to what this server loaded
        return kernel.settings.mcp_http


class McpEndpoint:
    """The ASGI app at `/mcp`: 404 while the setting is off, else the authenticated MCP head, built on first use."""

    def __init__(
        self,
        kernel: "_head_view.HeadKernel",
        tokens: McpTokens,
        stopping: Stopping,
        *,
        enabled: Reread | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        """Serve `kernel`'s tools to holders of `tokens`; `enabled` replaces the configuration read in a test."""
        self._kernel = kernel
        self._tokens = tokens
        self._stopping = stopping
        self._enabled = enabled or (lambda: enabled_in(kernel))
        self._clock = clock
        self._read_at = float("-inf")
        self._on = False
        self._lock = asyncio.Lock()
        self._app: ASGIApp | None = None
        self._off: asyncio.Event | None = None
        self._holder: asyncio.Task[None] | None = None
        self._starting: asyncio.Task[ASGIApp] | None = None

    def is_on(self) -> bool:
        """The switch, read again at most every `REREAD_SECONDS`."""
        now = self._clock()
        if now - self._read_at >= REREAD_SECONDS:
            self._on = self._enabled()
            self._read_at = now
        return self._on

    def forget(self) -> None:
        """Read the switch afresh at the next request, after this server itself changed it."""
        self._read_at = float("-inf")

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        """Answer one request: 404 while off, else the MCP app's answer."""
        if scope["type"] != "http":
            return
        if not self.is_on() or self._stopping.stopped:
            await self._close()  # only the switch ends the open sessions, never a request's path
            await JSONResponse({"error": "Not found."}, status_code=NOT_FOUND)(scope, receive, send)
            return
        if scope["path"] != PATH:
            await JSONResponse({"error": "Not found."}, status_code=NOT_FOUND)(scope, receive, send)
            return
        app = await self._running()
        await while_allowed(app, scope, receive, send, lambda: self._holder_of(scope))  # its token may be revoked

    def _holder_of(self, scope: Scope) -> Callable[[], bool]:
        """The question whether the token this request came with still works, for a stream that stays open."""
        given = Headers(scope=scope).get("authorization", "").partition(" ")[2].strip()
        return lambda: self._tokens.verify(given)[0] is not None

    async def _close(self) -> None:
        """End the open sessions once the switch went off, so the next switch-on builds a fresh head."""
        async with self._lock:
            if self._holder is None:
                return
            if self._off is not None:
                self._off.set()
            holder, self._holder, self._app, self._off = self._holder, None, None, None
            with contextlib.suppress(Exception):
                await holder

    def _build(self) -> "tuple[ASGIApp, StreamableHTTPSessionManager]":
        from mcp.server.transport_security import TransportSecuritySettings  # noqa: PLC0415 - as below

        from heinzel.heads import mcp  # noqa: PLC0415 - heavy import, only once the switch is on

        server = mcp.build(self._kernel, "streamable-http", tokens=self._tokens)
        # The web head's guard has already applied its one Host and Origin policy (as for /api, with the
        # allowed HTTPS origins): a second, narrower list in the SDK would only drift from it.
        app = server.streamable_http_app(
            transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False)
        )
        return app, server.session_manager

    async def _running(self) -> ASGIApp:
        async with self._lock:
            if self._app is not None:
                return self._app
            # One start of its own: a request that is cancelled leaves it running, and the next one waits for it.
            self._starting = self._starting or asyncio.create_task(self._start())
            return await asyncio.shield(self._starting)

    async def _start(self) -> ASGIApp:
        try:
            return await self._open()
        finally:
            self._starting = None

    async def _open(self) -> ASGIApp:
        # In a thread: importing the SDK and building the tools takes long enough to hold up every open page.
        app, manager = await asyncio.to_thread(self._build)
        ready, off = asyncio.Event(), asyncio.Event()

        async def hold() -> None:
            async with manager.run():
                ready.set()
                with self._stopping.watch() as stopped:
                    waits = {asyncio.create_task(off.wait()), asyncio.create_task(stopped.wait())}
                    await asyncio.wait(waits, return_when=asyncio.FIRST_COMPLETED)
                    for wait in waits:
                        wait.cancel()

        holder = asyncio.create_task(hold())
        await ready.wait()
        self._holder, self._off, self._app = holder, off, app
        return app


def add_endpoint(app: FastAPI, endpoint: McpEndpoint) -> None:
    """Route `/mcp` (and anything below it, a 404 as well) to `endpoint`, before the page fallback takes every path."""
    app.router.routes.insert(0, Route(PATH, endpoint, methods=["GET", "POST", "DELETE"]))
    app.router.routes.insert(1, Route(PATH + "/{rest:path}", endpoint))


class TokenRequest(BaseModel):
    """A new token, as the Settings page asks for it."""

    actor: str = Field(max_length=40, description="Which agent it is for, e.g. `claude-code`.")
    scope: Literal["read", "write"] = Field(default="read", description="`read` or `write`.")
    days: int = Field(default=90, ge=1, le=365, description="How long it works.")


class SwitchRequest(BaseModel):
    """The switch."""

    enabled: bool = Field(description="Whether `/mcp` serves.")


class HarnessRequest(BaseModel):
    """A coding harness to show, install hz into, or take hz out of, at user level (ADR 0171)."""

    client: Literal["claude", "codex", "cursor"] = Field(description="Claude Code, Codex or Cursor.")
    confirm: str | None = Field(default=None, max_length=80, description="The digest the change was shown with.")


CONFLICT = 409


def add_harness_routes(app: FastAPI) -> None:
    """Add `/_web/mcp/harness`: hz in each harness's user configuration, the change an install makes, and both writes.

    The same library as `hz system serve mcp-install`, `mcp-check-project` and `mcp-uninstall-project` (head parity):
    an install writes only with the digest of the change the page showed.
    """
    from heinzel.heads import _harness_check as harness  # noqa: PLC0415 - only when the routes are added
    from heinzel.heads import _harness_install as installer  # noqa: PLC0415 - as above
    from heinzel.heads._harness_project import StandardClient  # noqa: PLC0415 - as above

    def answer(work: Callable[[], object]) -> JSONResponse:
        try:
            result = work()
        except HeinzelError as exc:
            return JSONResponse({"error": str(exc)}, status_code=CONFLICT)
        return JSONResponse(getattr(result, "as_json")())  # noqa: B009 - a check or a change, both say themselves

    def shown(client: StandardClient) -> dict[str, str]:
        try:
            return harness.check(client).as_json()
        except HeinzelError as exc:
            return {"client": client.value, "scope": "user", "path": str(harness.user_path(client)), "error": str(exc)}

    @app.get("/_web/mcp/harness", include_in_schema=False)
    def harnesses() -> JSONResponse:
        return JSONResponse({"clients": [shown(client) for client in StandardClient]})

    @app.post("/_web/mcp/harness/plan", include_in_schema=False)
    def plan(body: HarnessRequest) -> JSONResponse:
        return answer(lambda: installer.plan(StandardClient(body.client)))

    @app.post("/_web/mcp/harness/install", include_in_schema=False)
    def install(body: HarnessRequest) -> JSONResponse:
        return answer(lambda: installer.install(StandardClient(body.client), confirm=body.confirm))

    @app.post("/_web/mcp/harness/uninstall", include_in_schema=False)
    def uninstall(body: HarnessRequest) -> JSONResponse:
        return answer(lambda: harness.uninstall(StandardClient(body.client)))


class OwnedRequest(BaseModel):
    """One operation for the app's MCP owner (ADR 0175); nothing else can be named."""

    model_config = ConfigDict(extra="forbid")
    op: Literal["start", "check", "stop"] = Field(description="Start, check or stop the owned server.")


def add_owned_routes(app: FastAPI) -> None:
    """Add `/_web/mcp/owned`: ask the native controller that owns the managed MCP server, as the CLI does (ADR 0175).

    The page names only the operation; the answer is the owner's typed receipt, never a token. Not an operation, so
    no MCP head can start or stop the server it is served by.
    """
    from heinzel.heads import _mcp_owner as owner  # noqa: PLC0415 - only when the routes are added

    @app.post("/_web/mcp/owned", include_in_schema=False)
    def owned(body: OwnedRequest) -> JSONResponse:
        try:
            answer = owner.ask(body.op)
        except HeinzelError as exc:
            return JSONResponse({"error": str(exc)}, status_code=CONFLICT)
        return JSONResponse(answer.as_json())


def _public(record: McpToken) -> dict[str, object]:
    return record.model_dump(mode="json", exclude={"sha256"})


def add_routes(
    app: FastAPI,
    kernel: "_head_view.HeadKernel",
    tokens: McpTokens,
    endpoint: McpEndpoint,
    device_of: Callable[[str], str | None] = lambda _session: None,
) -> None:
    """Add `/_web/mcp` to the web head's API app: the switch, and the tokens made, listed and revoked.

    Only the person's own web session or paired device reaches these (the API's token check, which an MCP token never
    passes), and none of them is an operation, so no MCP head or REST endpoint offers them. A token is noted as made on
    the paired device that asks, or whose page holds the session that asks (`device_of`), and ends with it.
    """

    def state() -> dict[str, object]:
        return {"enabled": enabled_in(kernel), "tokens": [_public(record) for record in tokens.tokens()]}

    @app.get("/_web/mcp", include_in_schema=False)
    async def status() -> JSONResponse:
        return JSONResponse(state())

    @app.put("/_web/mcp", include_in_schema=False)
    async def switch(body: SwitchRequest) -> JSONResponse:
        try:
            kernel.resolve(ConfigEditor).write(SETTING, body.enabled)
        except HeinzelError as exc:
            return JSONResponse({"error": str(exc)}, status_code=FORBIDDEN)
        endpoint.forget()
        return JSONResponse(state())

    @app.post("/_web/mcp/tokens", include_in_schema=False)
    async def create(request: Request, body: TokenRequest) -> JSONResponse:
        session = getattr(request.state, "session", None)
        device = getattr(request.state, "device", None) or (device_of(session) if session else None)
        made_on = f"device:{device}" if device else None
        try:
            record, token = tokens.create(body.actor, body.scope, timedelta(days=body.days), made_on=made_on)
        except HeinzelError as exc:
            return JSONResponse({"error": str(exc)}, status_code=FORBIDDEN)
        return JSONResponse({**_public(record), "token": token})

    @app.delete("/_web/mcp/tokens/{which}", include_in_schema=False)
    async def revoke(which: str) -> JSONResponse:
        gone = tokens.revoke(which)
        status_code = 200 if gone else NOT_FOUND
        return JSONResponse({"revoked": [_public(record) for record in gone]}, status_code=status_code)

    add_harness_routes(app)
    add_owned_routes(app)

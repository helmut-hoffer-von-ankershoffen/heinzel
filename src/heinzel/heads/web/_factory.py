"""Assembly helpers for the web application factory.

Concrete dependencies live here; public policy callbacks are supplied by the factory.
"""

import secrets
import sys
from collections.abc import Awaitable, Callable
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING

from fastapi import FastAPI, Request, Response
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from heinzel.heads import _kit
from heinzel.heads._files_replaced import answer_replaced_files
from heinzel.heads._route_schema import serialize_routes
from heinzel.heads._stream import StreamProgress
from heinzel.heads.web import _terminal
from heinzel.heads.web._auto_update import Activity, as_work, counts_as_work
from heinzel.heads.web._between import add_between
from heinzel.heads.web._between_chats import add_chat_door, add_chats_there
from heinzel.heads.web._browser_bridge import BridgeSlots
from heinzel.heads.web._chatgpt_signin import local_callback_navigation
from heinzel.heads.web._compress import ViewCompression, view_sources
from heinzel.heads.web._from_elsewhere import checked_headers, goes_on, opens_a_heinzel
from heinzel.heads.web._named_places import add_named_places
from heinzel.heads.web._news_header import NewsHeader, news_root
from heinzel.heads.web._packed import PackedFiles
from heinzel.heads.web._pictures import Pictures
from heinzel.heads.web._place import add_place
from heinzel.heads.web._ranges import FILMS, film_response
from heinzel.heads.web._removed import DeviceStreams
from heinzel.heads.web._shutdown import Stopping
from heinzel.heads.web._sign_ins import KEY_LENGTH, SignIns
from heinzel.kernel import DaemonLifecycleWait, LocalWebRuntime, Notifications, Progress
from heinzel.spec._updater_looks import UpdaterLooks

if TYPE_CHECKING:
    from heinzel.heads import web
    from heinzel.kernel._head_view import HeadKernel
else:
    from heinzel.kernel import _kernel

    HeadKernel = getattr(_kernel, "HeadKernel", _kernel.Kernel)

    # The facade is already initializing; retain its live bindings without importing it back.
    web = sys.modules[__package__]


VIEW_MEDIA = {
    ".js": "text/javascript",
    ".css": "text/css",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".webp": "image/webp",
    **FILMS,
}
"""The types a view's files are sent as; any other file is `application/octet-stream`. Films (mp4 only) take ranges."""


def lifecycle(
    kernel: HeadKernel, port: int | None, lifecycle_wait_seconds: float, ends: Callable[[], bool]
) -> tuple[_terminal.OriginSessions, LocalWebRuntime, Activity]:
    """Bind the services shared by routes and request middleware; `ends` tells long work that the server stops."""
    terminal_sessions = _terminal.OriginSessions()
    runtime = LocalWebRuntime(
        port=port,
        loaded_origins=kernel.settings.ui_allowed_origins,
        _on_origins_removed=terminal_sessions.revoke_origins,
    )
    kernel.bind(LocalWebRuntime, runtime)
    kernel.bind(Progress, StreamProgress(ends))  # operations' events reach the stream of the request that runs them
    kernel.bind(DaemonLifecycleWait, DaemonLifecycleWait(lifecycle_wait_seconds))
    activity = Activity()

    return terminal_sessions, runtime, activity


def middleware(
    app: FastAPI,
    port: int | None,
    runtime: LocalWebRuntime,
    activity: Activity,
    secure: Callable[[Response, str], None],
) -> None:
    """Guard the web origin and track work until its response finishes."""

    @app.middleware("http")
    async def guarded(request: Request, call_next: Callable[[Request], Awaitable[Response]]) -> Response:
        elsewhere = opens_a_heinzel(request)
        headers = checked_headers(request) if elsewhere else request.headers
        if not local_callback_navigation(request, port) and (
            problem := _kit.request_refusal(
                headers,
                _kit.LOOPBACK,
                port,
                allowed_origins=runtime.loaded_origins,
                host_help=_kit.WEB_HOST_HELP,
            )
        ):
            response: Response = JSONResponse(status_code=_kit.FORBIDDEN, content={"error": problem})
        elif elsewhere:
            return goes_on(request, secure)
        elif counts_as_work(request.method, request.url.path, request.url.query):
            # A chat answer or install holds off an automatic update (ADR 0116) until its body has been sent.
            response = await as_work(activity, call_next, request)
        else:
            response = await call_next(request)
        secure(response, request.url.path)
        return response


def asked_by_the_browser(request: Request) -> bool:
    """Whether this page request tells where it comes from: False for one that a page's own code or worker made.

    `Sec-Fetch-Site` then only says who made it, not what led to it. A browser opens a page in the mode `navigate`; a
    worker of a build before this one asked in the mode `same-origin`. The app reads its own page to compare it, in the
    mode `cors`, and opens nothing with it; a client without these headers is no browser that hz supports a worker in.
    """
    return "same-origin" not in (each.strip().lower() for each in request.headers.getlist("sec-fetch-mode"))


def router(
    app: FastAPI,
    static: Path | None,
    page_csp: Callable[[Request], str],
    no_cache: frozenset[str],
    csp_header: str,
) -> FastAPI:
    """Mount built assets and the final SPA fallback after the API routes."""
    if static is None:
        return app
    if (static / "assets").is_dir():
        app.mount("/assets", PackedFiles(static), name="assets")
    if (static / "icons").is_dir():  # the installed app's icons (manifest.webmanifest)
        app.mount("/icons", StaticFiles(directory=static / "icons"), name="icons")
    index = static / "index.html"
    # The top-level files (favicon.svg), listed once: a request picks one by name and never builds a path.
    files = {file.name: file for file in static.iterdir() if file.is_file() and file != index}

    @app.get("/{path:path}", include_in_schema=False)
    def page(path: str, request: Request) -> Response:
        # Not async: the page's CSP reads the configuration, so FastAPI runs it in its thread pool.
        # Top-level files as themselves; every other path is a route of the app.
        if path in files:
            headers = {"Cache-Control": "no-cache"} if path in no_cache else None
            return FileResponse(files[path], headers=headers)
        if not asked_by_the_browser(request):
            if "again.html" not in files:
                return JSONResponse(status_code=_kit.FORBIDDEN, content={"error": "Refused: open this page again."})
            return FileResponse(files["again.html"], headers={"Cache-Control": "no-store"})
        return FileResponse(index, headers={"Cache-Control": "no-store", csp_header: page_csp(request)})

    return app


def api_app(
    kernel: HeadKernel,
    *,
    port: int | None,
    token: str,
    restart: Callable[[], None] | None,
    accept: Callable[[str], str | None] | None,
) -> FastAPI:
    """The web head's API: the API head's endpoints for head `web`, behind the token, and `POST /restart`."""
    app = web.api.build(
        kernel,
        port=port,
        allowed_origins=lambda: kernel.resolve(web.LocalWebRuntime).loaded_origins,
        head=web.HEAD,
        token=token,
        docs=False,
        accept=accept,
    )

    web.add_lifecycle(app, kernel, restart)
    web.add_workspace_version(app, kernel)
    app.state.chatgpt_sign_in = sign_in = web.ChatGptSignIn(kernel, port)
    sign_in.add_start(app)
    return app


def _add_plugin_icons(app: FastAPI, kernel: HeadKernel) -> None:
    """Serve the icons active plugins ship, each only as the checked content its URL names (ADR 0056)."""

    @app.get(web.plugin_icons.ICON_ROUTE + "/{owner}/{name}/{digest}.svg", include_in_schema=False)
    def plugin_icon(owner: str, name: str, digest: str) -> Response:
        # An <img> can't carry a bearer header. Only the checked content the URL names is served (ADR 0056), and only
        # from the icons directory of an active module's package; `owner` and `name` never become a path of their own.
        record = next((record for record in kernel.modules if record.qualname == owner), None)
        directory = None if record is None else web.plugin_icons.icons_package(kernel.modules, record)
        if directory is not None:
            try:
                content = web.plugin_icons.read_plugin_icon(directory, name)
            except ValueError:
                content = None
            if content is not None and web.plugin_icons.icon_digest(content) == digest:
                headers = {"Cache-Control": web.IMMUTABLE_PRIVATE}
                return Response(content, media_type="image/svg+xml", headers=headers)
        return Response(status_code=404, headers={"Cache-Control": "no-store"})


def _view_asset(
    kernel: HeadKernel, owner: str, view_name: str | None, fingerprint: str, asset: str
) -> tuple[bytes, str | None] | None:
    """The declared, unchanged file `asset` of an active view of `owner` with `fingerprint` (and `view_name`)."""
    for record, declaration in kernel.lets(web.ViewLet):
        if record.qualname != owner or (view_name is not None and declaration.name != view_name):
            continue
        try:
            view = declaration.prepared()
        except (OSError, ValueError):
            continue
        if view.fingerprint and view.fingerprint == fingerprint:
            try:
                content = web.read_view_asset(view, asset)
            except (OSError, ValueError):
                return None
            digest = dict(view.files)[asset] if PurePosixPath(asset).suffix.lower() in FILMS else None
            return content, digest
    return None


def add_views(app: FastAPI, kernel: HeadKernel) -> None:
    """Serve only bounded immutable assets of active provider declarations."""
    _add_plugin_icons(app, kernel)

    @app.get("/plugin-sdk/v1/{name}.js", include_in_schema=False)
    def sdk_asset(name: str) -> Response:
        allowed = {"react", "react-dom", "react-router", "jsx-runtime"}
        if name not in allowed:
            return Response(status_code=404)
        # Fixed core files, never a caller-selected path or a plugin's source tree.
        from importlib.resources import files  # noqa: PLC0415 - no optional runtime initialization

        content = files("heinzel.kernel").joinpath("assets", "plugin-sdk", "v1", f"{name}.js").read_bytes()
        return Response(content, media_type="text/javascript", headers={"Cache-Control": "no-cache"})

    @app.get("/plugin-assets/{owner}/{fingerprint}/{asset:path}", include_in_schema=False)
    def plugin_asset(owner: str, fingerprint: str, asset: str, request: Request) -> Response:
        # Module requests cannot carry bearer headers. Only active, fingerprinted installed assets are served;
        # the existing exact-origin middleware still guards this same-origin script endpoint. The address names the
        # owner and the bundle's content, not a view: views sharing a directory share each module's one address.
        # Without a token, what it serves is public to whoever reaches the server, and the address names the content
        # (an asset whose file no longer has its declared digest is a 404), so the browser keeps it for good;
        # `private`: no shared cache in front may answer for it past the origin's checks or after the plugin is gone.
        found = _view_asset(kernel, owner, None, fingerprint, asset)
        if found is None and "/" in asset:
            # The former per-view address `<owner>/<view>/<fingerprint>/<file>`, kept for one release so a tab left
            # open across a Core update still loads its chunks. Remove after the next release.
            legacy_fingerprint, legacy_asset = asset.split("/", 1)
            found = _view_asset(kernel, owner, fingerprint, legacy_fingerprint, legacy_asset)
            asset = legacy_asset
        if found is None:
            return Response(status_code=404, headers={"Cache-Control": "no-store"})
        content, digest = found
        # Sent with `nosniff`, a file is only ever what its type says. No SVG: it can run script.
        suffix = PurePosixPath(asset).suffix.lower()
        media = VIEW_MEDIA.get(suffix, "application/octet-stream")
        if digest is not None:  # a <video> seeks by byte ranges; every other file is sent whole
            return film_response(content, media, digest, request.headers)
        return Response(content, media_type=media, headers={"Cache-Control": web.IMMUTABLE_PRIVATE})


def _add_places(endpoints: FastAPI, kernel: HeadKernel, bridge_token: object) -> None:
    """The doors through which a device says where it is, and that it came to a named place or left it.

    `bridge_token`: the secret the Mac app gave its attach also shows that it is the app that says where this Mac is.
    """
    given = bridge_token.cookies if isinstance(bridge_token, BridgeSlots) else None
    secret = given.current if given is not None else lambda: None
    add_place(endpoints, kernel, secret)
    add_named_places(endpoints, kernel, secret)


def build(  # noqa: PLR0913 - all but the kernel by keyword
    kernel: HeadKernel,
    *,
    port: int | None,
    token: str,
    static: Path | None = Path(__file__).parent / "static",
    devices: web.Devices | None = None,
    restart: Callable[[], None] | None = None,
    stopping: Stopping | None = None,
    mcp_tokens: web.McpTokens | None = None,
    bridge_token: "BridgeSlots | str | Callable[[], str | None] | None" = None,
    sign_ins: SignIns | None = None,
) -> FastAPI:
    """The app `hz ui serve` serves: the built web app at `/` and the web head's API, behind the token, at `/api`.

    Args:
        kernel: The kernel whose operations the API exposes.
        port: The port it listens on; requests naming another are refused.
        token: The session token every API request must carry, unless it carries a paired device's.
        static: The built app; None serves the API only (`make web-dev`, where Vite serves the app).
        devices: The paired devices; the user's by default.
        restart: Restarts the server for `POST /api/restart`; None where it can't.
        stopping: Ends the notice stream and the terminals when the server stops; None where nothing stops it.
        mcp_tokens: The tokens of outside agents for `/mcp` (ADR 0162); the user's by default.
        bridge_token: What the desktop app's browser socket must present (ADR 0162); None refuses every such socket;
            a callable reads the token a desktop app registered by `hz ui attach`; `BridgeSlots` also refuse another
            token while a desktop is connected.
        sign_ins: The sign-in links the server takes, with who holds them; `token` alone by default.

    Raises:
        HeinzelError: If `static` holds no built app.
    """
    from heinzel.heads.web import _browser_bridge, _terminal  # noqa: PLC0415 - read current facade hooks

    if static is not None and not (static / "index.html").is_file():
        raise web.HeinzelError(web.NOT_BUILT)
    app = serialize_routes(web.FastAPI(docs_url=None, redoc_url=None, openapi_url=None))  # one route build at a time
    ends = stopping = stopping or web.Stopping()
    terminal_sessions, runtime, activity = lifecycle(kernel, port, web.WEB_LIFECYCLE_WAIT_SECONDS, lambda: ends.stopped)
    middleware(app, port, runtime, activity, web.secure)
    paired = devices or web.devices_for_user()

    sessions = sign_ins or SignIns(token, paired)
    app.state.pictures = pictures = Pictures()

    def accept(presented: str) -> str | None:
        return device.id if (device := paired.check(presented)) else sessions.accept(presented)

    def still(owner: str) -> bool:
        if len(owner) != KEY_LENGTH:
            return paired.still_paired(owner)
        return pictures.still(owner) or sessions.still(owner)

    app.add_middleware(DeviceStreams, still=still)  # what a removed device has open ends, its sign-in link's too
    app.add_middleware(ViewCompression, sources=view_sources(kernel))  # outermost: sees the final answer
    answer_replaced_files(app)

    _terminal.add_route(
        app,
        port=port,
        allowed_origins=lambda: runtime.loaded_origins,
        accept=accept,
        still=still,
        stopping=stopping,
        sessions=terminal_sessions,
        register_origin=runtime.register_if_origin_allowed,
    )  # before the mount, which takes /api
    _browser_bridge.add_route(
        app,
        token=bridge_token,
        port=port,
        bridge=lambda: _browser_bridge.kernel_bridge(kernel),
        cookies=lambda: _browser_bridge.cookie_bridge(kernel),
        stopping=stopping,
    )  # the desktop app's socket for agents' browser tabs (ADR 0162); also before the mount

    endpoints = web.api_app(
        kernel,
        port=port,
        token=secrets.token_urlsafe(32),  # matches nothing: `accept` knows every bearer, also when one stops counting
        restart=restart,
        accept=lambda presented: pictures.accept(presented) or accept(presented),  # nothing else takes a picture's
    )
    app.state.lifecycle = endpoints.state.lifecycle
    web.add_recent_clients(endpoints)
    _add_places(endpoints, kernel, bridge_token)  # (ADR 0251)
    endpoints.add_middleware(NewsHeader, root=news_root(kernel))  # how new each answer is (ADR 0255)
    endpoints.state.chatgpt_sign_in.add_callback(app)
    agents = mcp_tokens or web.tokens_for_user()
    web.add_widget(app, endpoints, paired, kernel, sessions, agents)
    if kernel.provides(Notifications):  # an action key stands only while its paired device does (ADR 0181)
        kernel.resolve(Notifications).trust_paired(paired.still_paired)
    web.add_attention(app, paired, kernel)
    web.add_share(kernel)
    web.add_widget_cards(app, endpoints, paired, kernel)
    web.add_widget_push(endpoints, kernel)
    web.add_device_actions(app, lambda: kernel.resolve(Notifications) if kernel.provides(Notifications) else None)
    web.add_public_workspace_version(app, kernel)  # before the mount: release and channel, without the token
    add_chat_door(app, endpoints, kernel, port)  # and a chat with a Heinzel here, once the person let it in (ADR 0243)
    add_chats_there(endpoints, kernel)  # the chats of this person's other workspaces, behind the API's token
    add_between(app, kernel)  # what another workspace of the person may ask, each request signed (ADR 0219)
    app.state.auto_update = web.AutoUpdater(kernel, restart=restart, activity=activity)
    kernel.bind(UpdaterLooks, UpdaterLooks(app.state.auto_update.plugin_looks))  # this server's own, asked directly
    web.add_update_routes(endpoints, kernel, static, app.state.auto_update, restartable=restart is not None)
    # Behind the same middleware: Host, Origin and the token.
    web.add_stream(endpoints, kernel, stopping, facts=app.state.auto_update.facts)
    mcp = web.McpEndpoint(kernel, agents, stopping)
    web.add_routes(
        endpoints, kernel, agents, mcp, sessions.device_of
    )  # the person's switch and tokens, behind the API's token
    web.add_endpoint(app, mcp)  # /mcp: 404 while `[hz] mcp_http` is off, else the bearer-token MCP head

    web.add_views(app, kernel)
    app.mount("/api", endpoints)
    web.add_fonts(app, kernel)
    web.add_logos(app, kernel)
    web.add_sounds(app, kernel)
    return router(
        app,
        static,
        lambda request: web.page_csp(
            kernel, desktop_album="HeinzelAlbum/1" in request.headers.get("user-agent", "").split()
        ),
        web.NO_CACHE,
        web.CSP_HEADER,
    )


# Keep the published import and pickle path while exporting the implementation itself.
build.__module__ = "heinzel.heads.web"

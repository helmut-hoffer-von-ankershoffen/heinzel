"""The web head: a React app (web/ in the repository) that the API head serves, started with `hz ui serve`.

One origin serves both: the built app at `/`, every path the app routes falling back to its `index.html`, and the API
head's endpoints under `/api`, built for the `web` head. The API part keeps every check of the REST head (a loopback
Host on our port, no other Origin, no cross-site `Sec-Fetch-Site`) and adds a token: `hz ui serve` makes one per
session and
opens the browser with it in the URL's fragment, which never reaches a server or a Referer; the app keeps it in
`sessionStorage` and sends it as `Authorization: Bearer <token>` with every call. Requests without it are refused, so
another page in the browser can't call operations even when it can reach the port. Every response carries a strict
Content Security Policy that allows this origin only (ADR 0039).

`hz ui serve` listens on one fixed port (`[hz] ui_port`), so an installed app keeps its origin, and with its session
token
the app pairs once for a device token it keeps, which every later `hz ui serve` accepts too (`_devices.py`, ADR
0046). The
app's manifest and service worker are top-level files of the build; the worker shows notifications and caches the
app's shell, never API data.

Themes' font files are served outside `/api`, at `/theme-fonts/<theme>/<index>.woff2`, without the token: the browser
fetches a font for `FontFace` or `@font-face` itself and can't add a header. They pass the same Host, Origin and
`Sec-Fetch-Site` checks, hold nothing private (what an installed plugin ships), and come through `ThemeFonts`, which
checks each file again as it reads it (ADR 0044). Themes' logos are served the same way at
`/theme-assets/<theme>/<light|dark|mark>.svg`, as `image/svg+xml` under a CSP of their own that loads and runs
nothing.
Soundscapes' audio files are served the same way at `/sound-assets/<name>/<layer-n|earcon-kind>.<ext>`, typed by
their
checked signature (ADR 0058). The page itself (`index.html`) admits only fixed media frame origins from code:
a stream origin only while the soundscape in effect is a stream, a media origin only while it has tracks (ADR 0166).
The configuration is read for each page, and any error admits neither.

`POST /api/restart` restarts the server in place, for changes a running process can't load, such as an added plugin
(`restart_required`, ADR 0047): the process executes `hz` again with the same arguments, handing over its listening
socket and its token, so the open tab keeps its URL and its token and only waits a moment.

Ctrl-C stops `hz ui serve` at once: the notice stream and the terminals end before the server waits for them
(`_shutdown.py`).
"""

import mimetypes
import os as os
import re
import secrets as secrets
import socket as socket
import sys as sys
import threading as threading
import webbrowser as webbrowser
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING

from fastapi import FastAPI as FastAPI
from fastapi import Response

from heinzel.heads import _kit as _kit
from heinzel.heads import api as api
from heinzel.heads.web import _browser_bridge as _browser_bridge
from heinzel.heads.web import _factory as _factory
from heinzel.heads.web import _middleware, _serve, _shutdown
from heinzel.heads.web import _terminal as _terminal
from heinzel.heads.web._assets import FONT_FILE as FONT_FILE
from heinzel.heads.web._assets import FONT_THEME as FONT_THEME
from heinzel.heads.web._assets import IMMUTABLE as IMMUTABLE
from heinzel.heads.web._assets import IMMUTABLE_PRIVATE as IMMUTABLE_PRIVATE
from heinzel.heads.web._assets import LOGO_FILE as LOGO_FILE
from heinzel.heads.web._assets import NOT_FOUND as NOT_FOUND
from heinzel.heads.web._assets import SOUND_FILE as SOUND_FILE
from heinzel.heads.web._assets import add_fonts as add_fonts
from heinzel.heads.web._assets import add_logos as add_logos
from heinzel.heads.web._assets import add_sounds as add_sounds
from heinzel.heads.web._assets import font_response as font_response
from heinzel.heads.web._assets import logo_response as logo_response
from heinzel.heads.web._assets import sound_response as sound_response
from heinzel.heads.web._attention import add_attention as add_attention
from heinzel.heads.web._auto_update import AutoUpdater as AutoUpdater
from heinzel.heads.web._auto_update import add_auto_update
from heinzel.heads.web._chatgpt_signin import ChatGptSignIn as ChatGptSignIn
from heinzel.heads.web._device_action import add_device_actions as add_device_actions
from heinzel.heads.web._factory import build as build
from heinzel.heads.web._lifecycle import CANT_RESTART as CANT_RESTART
from heinzel.heads.web._lifecycle import add_lifecycle as add_lifecycle
from heinzel.heads.web._mcp import McpEndpoint as McpEndpoint
from heinzel.heads.web._mcp import add_endpoint as add_endpoint
from heinzel.heads.web._mcp import add_routes as add_routes
from heinzel.heads.web._meeting_hold import meeting_hold
from heinzel.heads.web._pairing import device_access as device_access
from heinzel.heads.web._pairing import ending_unused as ending_unused
from heinzel.heads.web._ports import wait_for_port as wait_for_port
from heinzel.heads.web._recent_clients import add_recent_clients as add_recent_clients
from heinzel.heads.web._share import add_share as add_share
from heinzel.heads.web._shutdown import GRACE_SECONDS as GRACE_SECONDS
from heinzel.heads.web._shutdown import KEEP_ALIVE_SECONDS as KEEP_ALIVE_SECONDS
from heinzel.heads.web._shutdown import Stopping as Stopping
from heinzel.heads.web._stream import add_stream as add_stream
from heinzel.heads.web._supervision import WebPublication as WebPublication
from heinzel.heads.web._supervision import migrate_own_launcher as migrate_own_launcher
from heinzel.heads.web._supervision import restart_when_settled as restart_when_settled
from heinzel.heads.web._updates import add_updates
from heinzel.heads.web._widget import add_widget as add_widget
from heinzel.heads.web._widget_cards import add_widget_cards as add_widget_cards
from heinzel.heads.web._widget_push import add_widget_push as add_widget_push
from heinzel.heads.web._widget_push import telling_widgets as telling_widgets
from heinzel.heads.web._workspace_version import PUBLIC_VERSION_ROUTE as PUBLIC_VERSION_ROUTE
from heinzel.heads.web._workspace_version import add_public_workspace_version as add_public_workspace_version
from heinzel.heads.web._workspace_version import add_workspace_version as add_workspace_version
from heinzel.kernel import FONT_ROUTE as FONT_ROUTE
from heinzel.kernel import KERNEL_SECTION, Config, Settings
from heinzel.kernel import LOGO_CSP as LOGO_CSP
from heinzel.kernel import LOGO_ROUTE as LOGO_ROUTE
from heinzel.kernel import SOUND_CSP as SOUND_CSP
from heinzel.kernel import SOUND_ROUTE as SOUND_ROUTE
from heinzel.kernel import STREAM_PROVIDERS as STREAM_PROVIDERS
from heinzel.kernel import HeinzelError as HeinzelError
from heinzel.kernel import LocalWebRuntime as LocalWebRuntime
from heinzel.kernel import SoundAssets as SoundAssets
from heinzel.kernel import ThemeFonts as ThemeFonts
from heinzel.kernel import ViewLet as ViewLet
from heinzel.kernel import plugin_icons as plugin_icons
from heinzel.kernel import read_view_asset as read_view_asset
from heinzel.modules.system.client import Devices as Devices
from heinzel.modules.system.client import McpTokens as McpTokens
from heinzel.modules.system.client import tokens_for_user as tokens_for_user
from heinzel.services.install import _bytecode

if TYPE_CHECKING:
    from heinzel.kernel._head_view import HeadKernel
else:
    from heinzel.kernel import _kernel

    HeadKernel = getattr(_kernel, "HeadKernel", _kernel.Kernel)


stopping_server = _shutdown.server
HEAD = "web"
WEB_LIFECYCLE_WAIT_SECONDS = 10.0
"""A web request's daemon or plugin change waits this long for a running tick or update; with the manager's own
timeouts (kickstart 15 s, a query 5 s) it stays within the app's 30 s request timeout."""
STATIC = Path(__file__).parent / "static"
"""Where the build puts the app (`make web-build`, or the wheel's build hook); not in git."""
HOST = "127.0.0.1"
OK = 200
SPLASH_SCRIPT = "'sha256-JVUEuicvI/AfBERQXDLXpEEPtcrdJe03yief1rkzoEY='"
"""The one inline script allowed, by its hash: the splash's in `web/index.html`, which paints the last theme before the
app loads (ADR 0046). A test recomputes it from the file, so a changed script fails until this changes with it."""
STRICT = (
    f"default-src 'none'; script-src 'self' {SPLASH_SCRIPT}; style-src 'self' 'unsafe-inline'; "
    "img-src 'self' data: https://raw.githubusercontent.com; "
    "font-src 'self'; connect-src 'self'; manifest-src 'self'; worker-src 'self'; base-uri 'none'; "
    "form-action 'none'; frame-ancestors 'none'"
)
"""Every directive of `CSP` but the media one, which `page_csp` writes once, with any media origin it admits."""
MEDIA_SELF = "media-src 'self'"
"""A `<video>` or `<audio>` may play this origin's files: a plugin view's films (`/plugin-assets/...`, mp4 only)."""
CSP = f"{STRICT}; {MEDIA_SELF}"
"""Only this origin, for everything; no frames, no forms posting elsewhere, and no inline script but the splash's, by
hash. Inline styles are allowed because the terminal (xterm.js) writes its measurements into `<style>` elements, and
the splash's critical CSS is one. Media only from this origin: the one directive a plugin's film needs; nothing it
plays can run script or reach elsewhere."""
CSP_HEADER = "Content-Security-Policy"
SECURITY_HEADERS = {
    CSP_HEADER: CSP,
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "X-Frame-Options": "DENY",
    "Cross-Origin-Opener-Policy": "same-origin",
    "Cross-Origin-Resource-Policy": "same-origin",
}
"""How others may treat our answers; none of them limits what the page embeds. Never add COEP `require-corp`: it
would block the stream soundscape's player (ADR 0058) and tracks from a media host (ADR 0166)."""
PAGE_WIDENINGS = (f"{STRICT}; frame-src ", f"{CSP} ")
"""How the page's own policy may begin (`page_csp`): the strict one, then frames, more media origins or both."""
NO_CACHE = frozenset(
    {
        "sw.js",
        "manifest.webmanifest",
        "favicon.svg",
        "offline.html",
        "again.html",
        "boot-retry.js",
        "made-frame.html",
    }
)
"""Top-level files a browser must check for a new version every time: the service worker, the manifest and the shell
the worker keeps (its two pages and their script), so a new build's worker never keeps an older build's copy."""
mimetypes.add_type("application/manifest+json", ".webmanifest")
RESUME = "HEINZEL_UI_RESUME"
"""How a restarting `hz ui serve` hands its listening socket and tokens to the process it becomes: the numbers of two
inherited descriptors, the socket and a pipe with the tokens (`_resume`), never a token itself. A variable of this
process only, read and removed at start; never a setting, so no file can set it."""
TOKEN_PATTERN = re.compile(r"^[A-Za-z0-9_-]{32,}$")
BROWSER_BRIDGE = "HEINZEL_UI_BROWSER_BRIDGE"
"""The browser-bridge token (ADR 0162) as versions before the pipe of `_resume` handed it on, still read at start for
an update from one. Other programs of the same user can read it, so nothing in the product writes it any more."""
Execute = Callable[[str, list[str], dict[str, str]], object]
"""Replaces the process: `os.execve`, or a fake in tests."""


NOT_BUILT = (
    "The web app isn't built into this installation. In a checkout of the repository run `make web-build`; an "
    "installed release ships it."
)


def devices_for_user() -> Devices:
    """The paired devices in the user's state directory: a project's `hz.toml` can't move them."""
    settings = Config.load(Path.home()).settings(Settings, KERNEL_SECTION)
    return Devices(settings.state_dir / "web")


def api_app(
    kernel: HeadKernel,
    *,
    port: int | None,
    token: str,
    restart: Callable[[], None] | None = None,
    accept: Callable[[str], str | None] | None = None,
) -> FastAPI:
    """The web head's API: the API head's endpoints for head `web`, behind the token, and `POST /restart`.

    Args:
        kernel: The kernel whose operations the API exposes.
        port: The port it listens on; requests naming another are refused.
        token: The session token every API request must carry.
        restart: Restarts the server; None where it can't, and `/restart` answers 400.
        accept: Which other bearer token is accepted too (a paired device's), as `api.build` takes it.
    """
    return _factory.api_app(kernel, port=port, token=token, restart=restart, accept=accept)


def add_update_routes(
    endpoints: FastAPI,
    kernel: HeadKernel,
    static: Path | None,
    updater: AutoUpdater,
    *,
    restartable: bool,
) -> None:
    """Resolve the historical update hook when assembling the application."""
    _add_update_routes(endpoints, kernel, static, updater, restartable=restartable)


def _add_update_routes(
    endpoints: FastAPI,
    kernel: HeadKernel,
    static: Path | None,
    updater: AutoUpdater,
    *,
    restartable: bool,
) -> None:
    """Register update checks and automatic-update controls behind the API's authentication."""
    meeting = updater.meeting = meeting_hold(kernel)  # one for the Mac app's update and this server's own restarts
    add_updates(
        endpoints,
        kernel,
        static,
        restartable=restartable,
        busy=_update_busy(updater),
        app_busy=_app_busy(updater),
        meeting=meeting,
        app_waits=updater.app_waits,
        app_says=updater.app_says,
        app_follows=updater.app_follows,
    )
    add_auto_update(endpoints, updater)


def add_views(app: FastAPI, kernel: HeadKernel) -> None:
    """Serve only bounded immutable assets of active provider declarations."""
    _factory.add_views(app, kernel)


def page_csp(kernel: HeadKernel, *, desktop_album: bool = False) -> str:
    """The page CSP admits only fixed origins needed by currently installed capabilities.

    A streaming frame is available only while a known stream is in effect, and
    a media origin only while tracks on one are (ADR 0166). No origin comes from
    plugin, user, or configuration input.
    """
    return _middleware.page_csp(kernel, desktop_album=desktop_album)


def secure(response: Response, path: str) -> None:
    """Add the security headers to the answer for `path`, and what the answers of some paths need besides.

    The page's own CSP (`page_csp`) is kept: only it may admit a frame or media, and only by extending `CSP`.
    """
    _middleware.secure(response, path)


# Historical names of the moved listener and session helpers. The implementations look these up here at call time,
# so a patch of `heinzel.heads.web.<name>` still takes effect.
_listener_on = _serve.listener_on
_listening_on_loopback = _serve.listening_on_loopback
_session = _serve.session


def free_socket(host: str = HOST, port: int = 0) -> socket.socket:
    """A listening socket on `host`; port 0 picks a free one. Bound before the server starts, so no one takes it.

    A fixed port that nothing listens on is bound with SO_REUSEADDR, so connections the last server closed (they
    linger in TIME_WAIT for a minute on Linux) don't keep a restart from the same port. SO_REUSEADDR would also let
    macOS bind over another server's port without a word, so a port something listens on is bound without it and
    stays busy. Windows lets SO_REUSEADDR take over a port, so it never gets the option.

    Raises:
        OSError: If the port is taken.
    """
    return _serve.free_socket(host, port)


def session_url(port: int, token: str, base: str | None = None) -> str:
    """The URL that opens the app with its token in the fragment, which browsers never send to a server."""
    return _serve.session_url(port, token, base)


def _update_busy(updater: AutoUpdater) -> Callable[[], bool]:
    """Work an automatic restart waits for: a chat answer, an install, a daemon job, or the updater's own apply.

    From the install until its verify or roll-back (`applying`, then `restarting_to`), a window that restarted this
    server would cut the automatic update in half (ADR 0116).
    """

    def busy() -> bool:
        plan = updater.plan
        return plan.applying or plan.restarting_to is not None or updater.busy()

    return busy


def _app_busy(updater: AutoUpdater) -> Callable[[], bool]:
    """Work a restart of the desktop app alone waits for: as `_update_busy`, without the daemon's jobs.

    The app's restart touches neither the daemon nor this server, and a job every minute would hold it off for good.
    """

    def busy() -> bool:
        plan = updater.plan
        return plan.applying or plan.restarting_to is not None or updater.serving()

    return busy


def serve(  # noqa: PLR0913 - all but the kernel by keyword
    kernel: HeadKernel,
    *,
    port: int = 0,
    browser: bool = True,
    announce: Callable[[str], None] = print,
    static: Path | None = STATIC,
    base: str | None = None,
    restartable: bool = True,
    execute: Execute = os.execve,
    supervised: str | None = None,
    waiting: Callable[[str], None] = print,
) -> None:
    """Serve the web head on localhost until Ctrl-C stops it, with a new token, and open the browser at it.

    It returns once stopped; a restart (`POST /api/restart`) replaces the process instead.

    Started by a restarting `hz ui serve` (the `HEINZEL_UI_RESUME` variable), it takes over that process's socket and
    token instead and opens no browser: the tab is still open.

    Args:
        kernel: The booted kernel.
        port: The port to listen on; 0 picks a free one.
        browser: Open the default browser at the session URL once the server is up.
        announce: Called with the session URL once the server is up.
        static: The built app; None serves the API only, for `make web-dev`.
        base: The origin of the URL to announce, when another server serves the app (Vite in `make web-dev`).
        restartable: Whether `POST /api/restart` runs this process's command again; false where the command isn't
            `hz ui serve` (`make web-dev`).
        execute: Replaces the process on restart; a fake in tests.
        supervised: Exact installed OS-service generation; publishes owner-only local control, never a URL to logs.
        waiting: Reports a bounded wait when a recently stopped UI still holds the requested port.

    Raises:
        HeinzelError: If the app isn't built.
    """
    if supervised is not None:  # the OS service outlives a replacement of the tool it runs from (qqnoi)
        _bytecode.keep_bytecode_in_cache(kernel.settings.cache_dir, sys, os.environ)
    else:
        _bytecode.keep_out_of_tool(kernel)
    _serve.serve(
        kernel,
        port=port,
        browser=browser,
        announce=announce,
        static=static,
        base=base,
        restartable=restartable,
        execute=execute,
        supervised=supervised,
        waiting=waiting,
    )

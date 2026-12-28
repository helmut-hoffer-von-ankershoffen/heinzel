"""The web head's response policy: the strict Content Security Policy, the page's own widening, and cache headers.

Every policy constant and collaborator resolves through the `heinzel.heads.web` facade at call time, so historical
patches of `web.CSP`, `web.SECURITY_HEADERS`, `web.SoundAssets` and the other names keep their effect (ADR 0039,
0058, 0166).
"""

import sys
from typing import TYPE_CHECKING

from fastapi import Response

from heinzel.heads.web import _made_frame

if TYPE_CHECKING:
    from heinzel.heads import web
    from heinzel.kernel._head_view import HeadKernel
else:
    from heinzel.kernel import _kernel

    HeadKernel = getattr(_kernel, "HeadKernel", _kernel.Kernel)

    # The facade is already initializing; retain its live bindings without importing it back.
    web = sys.modules[__package__]


def page_csp(kernel: HeadKernel, *, desktop_album: bool = False) -> str:
    """The page CSP admits only fixed origins needed by currently installed capabilities.

    A streaming frame is available only while a known stream is in effect, and
    a media origin only while tracks on one are (ADR 0166). No origin comes from
    plugin, user, or configuration input.
    """
    origins = ["'self'"]  # the shut-in page of a widget (`_made_frame`); no other page of ours lets itself be framed
    try:
        provider = kernel.resolve(web.SoundAssets).stream_provider() if kernel.provides(web.SoundAssets) else None
    except Exception:  # noqa: BLE001 - fail closed: the page loads with the strict CSP, sound just can't stream
        provider = None
    stream = web.STREAM_PROVIDERS.get(provider) if provider else None
    if stream:
        origins.append(stream.frame_origin)
        origins.extend(stream.additional_frame_origins)
    try:
        # Imported here: a process that just updated itself loads this file beside its old kernel, which hasn't it.
        from heinzel.kernel import MEDIA_ORIGINS  # noqa: PLC0415

        # Only the core's own service, which keeps the feature dark: no replacement of it can open a media origin.
        media = kernel.resolve_builtin_service(web.SoundAssets, "system.sound").media_origins()
        admitted = [origin for origin in MEDIA_ORIGINS if origin in media]
    except Exception:  # noqa: BLE001 - fail closed, and apart from the frame: a stream still plays
        admitted = []
    if desktop_album:
        # The desktop dock has one approved film, served online or from the verified host cache.
        digest = "306c4b7f00c9f89aa80b624f7dcaeace22c52a14ece3b3f7a1e9b107d6c0f126"
        # The band site's previous spelling still serves the film while installed apps catch up with the new one.
        # The new hosts are listed so the current one may redirect there.
        admitted.extend(
            (
                f"https://latent-heinzels.heinzel.team/media/sha256/{digest}.mp4",
                f"https://latentheinzels.heinzel.team/media/sha256/{digest}.mp4",
                f"https://latent-heinzels.com/media/sha256/{digest}.mp4",
                f"https://hard-felt.com/media/sha256/{digest}.mp4",
                f"heinzel-album://film/{digest}.mp4",
            )
        )
    csp = web.CSP
    if not origins and not admitted:
        return csp
    strict = csp.removesuffix(f"; {web.MEDIA_SELF}")
    policy = f"{strict}; frame-src {' '.join(dict.fromkeys(origins))}" if origins else strict
    # One media directive, always this origin's first: a second `media-src` would be ignored by the browser.
    return f"{policy}; {' '.join((web.MEDIA_SELF, *admitted))}"


def secure(response: Response, path: str) -> None:
    """Add the security headers to the answer for `path`, and what the answers of some paths need besides.

    The page's own CSP (`page_csp`) is kept: only it may admit a frame or media, and only by extending `CSP`.
    """
    header = web.CSP_HEADER
    own = response.headers.get(header)
    response.headers.update(web.SECURITY_HEADERS)
    if own and own.startswith(web.PAGE_WIDENINGS) and response.headers.get("content-type", "").startswith("text/html"):
        response.headers[header] = own
    if response.status_code != web.OK:
        return
    if path == _made_frame.PATH:
        _made_frame.shut_in(response)
    if path.startswith(web.SOUND_ROUTE + "/"):
        response.headers[header] = web.SOUND_CSP  # an audio file opened on its own loads and runs nothing
    if path.startswith(web.plugin_icons.ICON_ROUTE + "/"):
        response.headers[header] = web.plugin_icons.ICON_CSP  # a plugin's icon opened on its own loads and runs nothing
    if path.startswith(web.LOGO_ROUTE + "/"):
        response.headers["Content-Security-Policy"] = web.LOGO_CSP  # an SVG opened on its own loads and runs nothing
    if path.startswith("/assets/"):
        response.headers["Cache-Control"] = web.IMMUTABLE  # file names carry their hash

"""The page in which the script of a widget runs, shut in (ADR 0238): `web/public/made-frame.html`.

`sandbox` without `allow-same-origin` gives it an origin of its own, so it has no cookie, no storage and no token of hz,
and nothing of the page around it; that it can't be framed by others, moved away or open anything follows from the rest.
Only the scripts of ours in it may run, by their hashes; a worker made from the Heinzel's words inherits all of this, so
it can't load or send anything either.

A file of its own, which no published hz has loaded (ADR 0180).
"""

from typing import TYPE_CHECKING, Final

if TYPE_CHECKING:
    from fastapi import Response

PATH: Final = "/made-frame.html"
SCRIPTS: Final = (
    "'sha256-p/BYMglgtlqaeuq+fQZzRue3T/HodFfj/uO0hWu8qsM='",
    "'sha256-4Hjz9s+nM6lftTXZygPJ1eVM/KzhCo7gB6mO9jgFlTw='",
)
"""The scripts in it, the kit (ADR 0244) and the frame itself, by their hashes: written by `web/made-kit.build.mjs`."""
POLICY: Final = (
    f"sandbox allow-scripts; default-src 'none'; script-src {' '.join(SCRIPTS)}; worker-src blob:; "
    "style-src 'unsafe-inline'; "
    "img-src data:; connect-src 'none'; form-action 'none'; base-uri 'none'; frame-ancestors 'self'; webrtc 'block'"
)


def shut_in(response: "Response") -> None:
    """Give the frame its own policy, and let this app alone show it."""
    response.headers["Content-Security-Policy"] = POLICY
    response.headers["X-Frame-Options"] = "SAMEORIGIN"
    response.headers["Permissions-Policy"] = (
        "camera=(), microphone=(), geolocation=(), display-capture=(), clipboard-read=(), clipboard-write=()"
    )
    response.headers["X-DNS-Prefetch-Control"] = "off"

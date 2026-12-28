"""What the page may ask for while its picture is taken: reads of hz's own server, nothing else.

The browser hands every request here before it is sent. A read of hz goes on, with the session's token put in where the
page wrote a stand-in: the page, its storage and the browser's folder never hold the token. Everything else is refused
in the browser and never leaves it. A request that came past this would carry the stand-in, which opens nothing, and
the server itself refuses the session anything but reads.
"""

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Final
from urllib.parse import urlsplit

STAND_IN: Final = "hzd_picture"
"""What the page takes for its token. It begins as a paired browser's own key, so the page pairs no device with it."""
READS: Final = frozenset({"GET", "HEAD"})
OWN_DATA: Final = ("data:", "blob:")
"""Addresses of what the page already holds; nothing is sent for them."""


@dataclass(slots=True)
class Gate:
    """Decides each request of one picture's browser."""

    port: int
    token: str = field(repr=False)
    refused: list[str] = field(default_factory=list[str])
    """What hz's own page wanted to change, as `POST /api/...`, each once."""
    foreign: list[str] = field(default_factory=list[str])
    """Other hosts the page wanted something from, each once."""

    def headers(self, method: str, url: str, headers: Mapping[str, str]) -> dict[str, str] | None:
        """The headers the request goes on with; None refuses it."""
        if url.startswith(OWN_DATA):
            return dict(headers)
        parts = urlsplit(url)
        if parts.scheme != "http" or parts.netloc != f"127.0.0.1:{self.port}":
            _once(self.foreign, parts.hostname or parts.scheme)
            return None
        if method not in READS:
            _once(self.refused, f"{method} {parts.path}")
            return None
        return {
            name: value.replace(STAND_IN, self.token) if name.lower() == "authorization" else value
            for name, value in headers.items()
        }


def _once(names: list[str], name: str) -> None:
    if name not in names:
        names.append(name)

"""A session with the running web server that may only look, for one picture of a page (`hz shot`).

The web server alone makes one, for whoever reaches its private control socket: the same person on the same computer.
It answers reads and refuses everything else, knows no device, tells no notice and ends with the picture, at the latest
after two minutes. `ui` provides the way to it; the command that takes the picture never holds the person's own session.
"""

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Final

from pydantic import JsonValue

OPEN: Final = "picture"
"""The control command that opens such a session."""
END: Final = "picture-end"
"""The control command that ends one; its token follows."""
LASTS_SECONDS: Final = 120.0
"""How long one stands when nobody ends it."""


@dataclass(frozen=True, slots=True)
class PictureSession:
    """What the browser that takes the picture needs of the server."""

    port: int
    token: str = field(repr=False)
    server: int
    """The web server's process, whose own children take no pictures without a person."""


@dataclass(frozen=True, slots=True)
class PictureSessions:
    """Opens and ends sessions that may only look."""

    ask: Callable[[str], dict[str, JsonValue] | None]
    """Gives the verified running web server one command and returns its answer; None when there is none."""

    def open(self) -> PictureSession | None:
        """One new session; None when no running web server answers, or when it is too old to know such sessions."""
        said = self.ask(OPEN)
        if said is None:
            return None
        port, token, server = said.get("port"), said.get(OPEN), said.get("pid")
        if type(port) is not int or type(server) is not int or not isinstance(token, str) or not token:
            return None
        return PictureSession(port, token, server)

    def end(self, session: PictureSession) -> None:
        """End `session`; when the server is gone, so is the session."""
        self.ask(f"{END} {session.token}")

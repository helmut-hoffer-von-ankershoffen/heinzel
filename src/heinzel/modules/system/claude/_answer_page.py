"""Where the maker's page sends the browser after the person's yes: one page on this computer, for one press (ADR 0216).

It listens on a port of its own on 127.0.0.1, only while the sign-in waits, and takes one answer: the one that brings
back the random word of this very press. Anything else, another page that guesses the port for instance, is told that
there is nothing here, and the sign-in goes on waiting. The page the person sees is hz's own, without a word of what
came in, and it says "Done" only once hz has the sign-in.

A file of its own, which no published hz has loaded (ADR 0180).
"""

import hmac
import secrets
import threading
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from socketserver import TCPServer
from typing import Any, override
from urllib.parse import parse_qs, urlsplit

PATH = "/signed-in"
LONGEST = 16 * 1024
_SECONDS = 5.0
"""How long one visitor may take to say what it wants."""
_ENDS = 60.0
"""How long the person's page waits for how the sign-in ends: the maker is asked, and the keychain may ask too."""
_PAGE = """<!doctype html><html lang="en"><meta charset="utf-8"><title>{title}</title>
<meta name="viewport" content="width=device-width"><style>
:root{{color-scheme:light dark}}body{{font:18px/1.5 system-ui,sans-serif;display:grid;place-content:center;
min-height:90vh;margin:0;padding:1rem;text-align:center}}</style><h1>{title}</h1><p>{text}</p></html>"""
_DONE = _PAGE.format(title="Done", text="You can close this and go back to Heinzel.")
_NO = _PAGE.format(title="Not signed in", text="Nothing was changed. You can close this and go back to Heinzel.")
_LONG = _PAGE.format(title="Almost done", text="Go back to Heinzel to see how it went. You can close this.")
_NOTHING = _PAGE.format(title="Nothing here", text="There is no sign-in waiting on this page.")


@dataclass(frozen=True, slots=True)
class Said:
    """What the maker answered to one press: a code, or none; and the maker's own name if it gave one."""

    code: str = ""
    issuer: str = ""


class _Server(ThreadingHTTPServer):
    """A server of this computer alone, which does not ask the network for its own name."""

    daemon_threads = True

    @override
    def server_bind(self) -> None:
        TCPServer.server_bind(self)
        self.server_name, self.server_port = "127.0.0.1", int(self.server_address[1])


class AnswerPage:
    """The page of one press: `redirect` is its address, `state` its random word, `wait` gives the maker's answer."""

    def __init__(self) -> None:
        """Take only the answer that brings back `state`.

        Raises:
            OSError: If no port is free.
        """
        self.state = secrets.token_urlsafe(32)
        self.signed_in = False
        """How the press ended, for the person's page; said before `close`."""
        self._said: Said | None = None
        self._lock = threading.Lock()
        self._heard, self._over, self._told = threading.Event(), threading.Event(), threading.Event()
        page = self

        class Handler(BaseHTTPRequestHandler):
            timeout = _SECONDS

            def do_GET(self) -> None:
                shown = page.answered(self.path, self.headers.get("Host", ""))
                try:
                    self._show(*(shown or (200, page.ending())))
                finally:
                    if shown is None:
                        page._told.set()

            def _show(self, status: int, text: str) -> None:
                body = text.encode()
                self.send_response(status)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.send_header("Referrer-Policy", "no-referrer")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.send_header("Content-Security-Policy", "default-src 'none'; style-src 'unsafe-inline'")
                self.end_headers()
                self.wfile.write(body)

            @override
            def log_message(self, format: str, *args: Any) -> None:
                """Say nothing: the address carries the answer."""

        self._server = _Server(("127.0.0.1", 0), Handler)
        self.port = self._server.server_port
        self._thread = threading.Thread(target=self._server.serve_forever, args=(0.2,), name="mcp-sign-in", daemon=True)
        self._thread.start()

    def redirect(self, host: str = "127.0.0.1") -> str:
        """The address a maker is told; some take this computer only by its other name, `localhost`."""
        return f"http://{host}:{self.port}{PATH}"

    def answered(self, path: str, host: str) -> tuple[int, str] | None:
        """What a visitor is shown at once; None for the answer of this press, which is kept and waits for its end."""
        parts = urlsplit(path) if len(path) <= LONGEST else urlsplit("/")
        if host not in {f"127.0.0.1:{self.port}", f"localhost:{self.port}"} or parts.path != PATH:
            return 404, _NOTHING
        try:
            query = parse_qs(parts.query, keep_blank_values=True, max_num_fields=30)
        except ValueError:
            return 400, _NOTHING
        state, code, issuer = (query.get(name, []) for name in ("state", "code", "iss"))
        if len(state) != 1 or not hmac.compare_digest(state[0].encode(), self.state.encode()):
            return 400, _NOTHING
        if len(code) > 1 or len(issuer) > 1:
            return 400, _NOTHING
        with self._lock:
            if self._said is not None:  # one press, one answer
                return 400, _NOTHING
            self._said = Said("" if "error" in query else "".join(code), "".join(issuer))
        self._heard.set()
        return None

    def ending(self) -> str:
        """The person's page, as soon as the press has ended."""
        if not self._over.wait(_ENDS):
            return _LONG
        return _DONE if self.signed_in else _NO

    def wait(self, stop: threading.Event, seconds: float) -> Said | None:
        """The maker's answer; None when `stop` is set or `seconds` have passed."""
        for _ in range(max(1, round(seconds / 0.1))):
            if self._heard.wait(0.1):
                return self._said
            if stop.is_set():
                break
        return None

    def close(self) -> None:
        """Let the person's page say how it ended, then close it."""
        self._over.set()
        if self._heard.is_set():
            self._told.wait(_SECONDS)
        self._server.shutdown()
        self._server.server_close()


__all__ = ["AnswerPage", "Said"]

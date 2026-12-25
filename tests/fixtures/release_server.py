"""A made-up release server on 127.0.0.1: what GitHub and PyPI say about hz's releases, asked over real HTTP.

`ReleaseServer.takes_over(monkeypatch)` leads every HTTPS request of this process there, whatever its host, so the code
under test runs as it is, down to `urllib`; nothing leaves this computer. The host asked for arrives as `Host`.
"""

import json
import re
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler
from threading import Thread
from typing import Any
from urllib import request

from heinzel.modules.system import _github, _release_index
from tests.fixtures.local_http import LoopbackThreadingHTTPServer

_HEAD, _GET = _github._head, _release_index._get  # as they are before `tests/conftest.py` takes the network away
REPOSITORY = "helmut-hoffer-von-ankershoffen/heinzel"
DOWNLOADS = f"/{REPOSITORY}/releases/download/v"
STORAGE = "https://release-assets.githubusercontent.com/made-up"


def digest(version: str) -> str:
    """The made-up sha256 of the wheel of `version`."""
    return (version.encode().hex() * 64)[:64]


@dataclass
class Release:
    """One published release."""

    version: str
    minutes: float = 24 * 60
    """How long ago it was published."""
    verdict: object = True
    """Its acceptance marker: accepted or not, None for none yet, a number for that HTTP error, or the raw answer."""
    flagged: bool | None = None
    """GitHub's pre-release flag; None: as its number says."""
    indexed: bool | None = None
    """Whether PyPI has it; None: a release candidate or an unflagged final release."""
    accepted_wheel: str | None = None
    """The digest its marker names, when it is not its own wheel's."""

    @property
    def held(self) -> bool:
        return bool(re.search(r"rc|dev", self.version)) if self.flagged is None else self.flagged

    @property
    def on_index(self) -> bool:
        return ("rc" in self.version or not self.held) if self.indexed is None else self.indexed

    @property
    def published(self) -> str:
        return (datetime.now(UTC) - timedelta(minutes=self.minutes)).isoformat()


class ReleaseServer:
    """The releases it knows, and every request it got as `host path`."""

    def __init__(self, *releases: Release) -> None:
        self.releases = {release.version: release for release in releases}
        self.latest: str | None = None
        """The version GitHub calls Latest; None: the highest one that is not flagged."""
        self.asked: list[str] = []
        self.rate_limited = False
        """Whether the REST API's anonymous requests are used up."""
        self.port = 0

    def publish(self, *releases: Release) -> None:
        self.releases.update({release.version: release for release in releases})

    def markers(self) -> list[str]:
        """The versions whose acceptance marker was asked for, in that order."""
        found = (re.search(r"/v([^/]+)/acceptance\.json$", line) for line in self.asked)
        return [match[1] for match in found if match]

    def answer(self, host: str, path: str) -> tuple[int, dict[str, str], bytes]:
        self.asked.append(f"{host}{path}")
        if host == "pypi.org":
            return 200, {}, json.dumps(self._document()).encode()
        if host == "api.github.com":
            return self._api(path)
        if path == f"/{REPOSITORY}/releases/latest":
            finals = [r.version for r in self.releases.values() if not r.held]
            newest = self.latest or max(finals, key=lambda v: [int(part) for part in v.split(".")])
            return 302, {"Location": f"https://github.com/{REPOSITORY}/releases/tag/v{newest}"}, b""
        version, _, asset = path.removeprefix(DOWNLOADS).partition("/")
        release = self.releases.get(version)
        if release is None:
            return 404, {}, b""
        if asset == "acceptance.json":
            return self._marker(release)
        return 302, {"Location": STORAGE}, b""

    def _marker(self, release: Release) -> tuple[int, dict[str, str], bytes]:
        if release.verdict is None:
            return 404, {}, b""
        if isinstance(release.verdict, bytes):
            return 200, {}, release.verdict
        if not isinstance(release.verdict, bool):
            return int(str(release.verdict)), {}, b""
        marker = {
            "schema": 1,
            "project": "heinzel",
            "version": release.version,
            "accepted": release.verdict,
            "wheel_sha256": release.accepted_wheel or digest(release.version),
        }
        return 200, {}, json.dumps(marker).encode()

    def _document(self) -> dict[str, Any]:
        return {
            "releases": {
                r.version: [
                    {
                        "filename": f"heinzel-{r.version}-py3-none-any.whl",
                        "yanked": False,
                        "digests": {"sha256": digest(r.version)},
                        "upload_time_iso_8601": r.published,
                    }
                ]
                for r in self.releases.values()
                if r.on_index
            }
        }

    def _api(self, path: str) -> tuple[int, dict[str, str], bytes]:
        if self.rate_limited:
            return 403, {"X-RateLimit-Remaining": "0", "X-RateLimit-Reset": "1797593520"}, b"{}"
        tagged = re.fullmatch(rf"/repos/{REPOSITORY}/releases/tags/v(.+)", path)
        if tagged:
            release = self.releases.get(tagged[1])
            return (404, {}, b"{}") if release is None else (200, {}, json.dumps(self._listed(release)).encode())
        if re.fullmatch(rf"/repos/{REPOSITORY}/releases\?.*", path):
            page = re.search(r"[?&]page=(\d+)", path)
            listed = [] if page is not None and int(page[1]) > 1 else list(self.releases.values())
            listed.sort(key=lambda release: release.minutes)
            return 200, {}, json.dumps([self._listed(release) for release in listed]).encode()
        return 404, {}, b"{}"

    @staticmethod
    def _listed(release: Release) -> dict[str, Any]:
        name = f"heinzel-{release.version}-py3-none-any.whl"
        url = f"https://github.com{DOWNLOADS}{release.version}/{name}"
        return {
            "tag_name": f"v{release.version}",
            "html_url": f"https://github.com/{REPOSITORY}/releases/tag/v{release.version}",
            "draft": False,
            "prerelease": release.held,
            "published_at": release.published,
            "assets": [{"name": name, "browser_download_url": url, "digest": f"sha256:{digest(release.version)}"}],
        }

    @contextmanager
    def running(self) -> Iterator["ReleaseServer"]:
        """Listen on a free port of 127.0.0.1 while the block runs."""
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                status, headers, body = outer.answer(str(self.headers.get("Host")), self.path)
                self.send_response(status)
                for name, value in {**headers, "Content-Length": str(len(body))}.items():
                    self.send_header(name, value)
                self.end_headers()
                if self.command != "HEAD":
                    self.wfile.write(body)

            def do_HEAD(self) -> None:
                self.do_GET()

            def log_message(self, *_args: object) -> None:
                """Say nothing."""

        server = LoopbackThreadingHTTPServer(("127.0.0.1", self.port), Handler)
        self.port = server.server_port
        thread = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
        thread.start()
        try:
            yield self
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=5)

    def https_open(self, handler: Any, asked: request.Request) -> Any:
        """In place of `HTTPSHandler.https_open`: the same request, to this server."""

        def here(_host: str, **options: Any) -> HTTPConnection:
            return HTTPConnection("127.0.0.1", self.port, timeout=options.get("timeout"))

        return handler.do_open(here, asked)

    def takes_over(self, monkeypatch: Any) -> None:
        """Lead every HTTPS request `urllib` makes here."""
        _github._CONDITIONAL.clear()
        monkeypatch.setattr(_github, "_head", _HEAD)
        monkeypatch.setattr(_release_index, "_get", _GET)
        here = self.https_open

        def https_open(handler: Any, asked: request.Request) -> Any:
            return here(handler, asked)

        monkeypatch.setattr(request.HTTPSHandler, "https_open", https_open)

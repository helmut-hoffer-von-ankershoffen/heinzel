"""The page's own files as the build packed them: `static/compressed/<name>.br` beside `static/assets/<name>`.

The build packs each script and style once with Brotli (web/src/pwa/packed.ts), so a phone far away fetches a quarter
of the bytes and hz packs nothing while it answers. Browsers take Brotli over HTTPS, the only way in from another
device (ADR 0084); every other request gets the plain file. The files are public: the page's code, no person's data,
so their length tells nobody anything (BREACH). `/api/frontend` still names and hashes `assets/` alone: a browser
unpacks before the page checks what it got.
"""

from http import HTTPStatus
from pathlib import Path

import anyio.to_thread
from fastapi.staticfiles import StaticFiles
from starlette.datastructures import Headers
from starlette.responses import FileResponse, Response
from starlette.staticfiles import NotModifiedResponse
from starlette.types import Scope

from heinzel.heads.web._compress import wants

FOLDER = "compressed"
SUFFIX = ".br"
BROTLI = frozenset({"br"})


class PackedFiles(StaticFiles):
    """The files of `static/assets`: packed for a request that takes Brotli, plain for every other."""

    def __init__(self, static: Path) -> None:
        """Serve `static/assets`; a build without packed files serves them all plain."""
        super().__init__(directory=static / "assets")
        self._packed = StaticFiles(directory=static / FOLDER, check_dir=False)

    async def get_response(self, path: str, scope: Scope) -> Response:
        """Answer one request; each form has an ETag of its own, and `Vary` keeps a cache from mixing them up."""
        # The plain file first: it settles what is no file at all (a name with a null byte, one that is too long).
        plain = await super().get_response(path, scope)
        plain.headers.add_vary_header("Accept-Encoding")
        request = Headers(scope=scope)
        # A part (`Range`) is a part of the plain file: what a client holds of one form is no start of the other.
        if (
            plain.status_code != HTTPStatus.OK
            or "range" in request
            or not wants(request.get("accept-encoding", ""), BROTLI)
        ):
            return plain
        file, info = await anyio.to_thread.run_sync(self._packed.lookup_path, path + SUFFIX)
        if info is None:
            return plain
        headers = {"Content-Encoding": "br", "Vary": "Accept-Encoding", "Accept-Ranges": "none"}
        packed = FileResponse(file, headers=headers, media_type=plain.media_type, stat_result=info)
        return NotModifiedResponse(packed.headers) if self.is_not_modified(packed.headers, request) else packed

"""Gzip and an ETag for what a view reads again and again: its bundle's files and its source's answer.

Only two kinds of answer qualify, each a whole body whose length is known before it is sent:

- a plugin view's asset (`GET /plugin-assets/...`): installed files, no secret and nothing from the request in them;
- a view source (`GET /api/<source path>` without a query): a read-only operation the app calls without arguments,
  so its answer reflects nothing a request supplied, and BREACH, which needs a secret beside reflected input, has
  nothing to work with. It is an authenticated read: its answer is `Cache-Control: private, no-cache`, kept only by
  the person's own browser and asked again every time, a 304 when it has not changed.

Everything else passes through untouched and unbuffered: event streams, other API answers, a request with a query,
any method but GET (HEAD is not routed here), any status but 200 and a body that is already encoded. A request with a
`Range` header gets the whole identity body, never a gzip one, since these routes serve no ranges.
"""

import gzip
import hashlib
from collections.abc import Callable
from typing import TYPE_CHECKING

from starlette.datastructures import Headers, MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from heinzel.kernel import OperationLet, ViewLet, operation_path

if TYPE_CHECKING:
    from heinzel.kernel._head_view import HeadKernel

GZIP_MIN = 1024
"""Bodies below this many bytes are sent as they are: the gzip header and the work outweigh the saving."""
MAX_BODY = 16 * 1024 * 1024
"""A larger answer passes through as it is, so the server never holds more than this per request."""
COMPRESSIBLE = ("application/json", "text/javascript", "text/css")
ASSETS = "/plugin-assets/"
SOURCE_CACHE = "private, no-cache"


def view_sources(kernel: "HeadKernel") -> Callable[[], frozenset[str]]:
    """The paths under which the active views' read-only sources answer now, each `/api/<operation path>`."""

    def paths() -> frozenset[str]:
        operations = {(record.qualname, op.name): (record, op) for record, op in kernel.lets(OperationLet)}
        found: set[str] = set()
        for record, view in kernel.lets(ViewLet):
            source = operations.get((record.qualname, view.source))
            if source is not None and source[1].read_only:
                found.add("/api/" + "/".join(operation_path(kernel, *source)))
        return frozenset(found)

    return paths


def _wants_gzip(accept: str) -> bool:
    for part in accept.split(","):
        coding, *params = (piece.strip().lower() for piece in part.split(";"))
        if coding == "gzip":
            return all(param.replace(" ", "") not in {"q=0", "q=0.0", "q=0.00", "q=0.000"} for param in params)
    return False


def _matches(header: str, tags: set[str]) -> bool:
    candidates = {value.strip().removeprefix("W/") for value in header.split(",")}
    return "*" in candidates or bool(candidates & tags)


class ViewCompression:
    """ASGI middleware for view assets and sources only: an ETag with 304 for each, gzip above `GZIP_MIN` for text."""

    def __init__(self, app: ASGIApp, sources: Callable[[], frozenset[str]]) -> None:
        """Wrap `app`; `sources` names the current view sources' paths under `/api`."""
        self.app = app
        self.sources = sources

    def _kind(self, scope: Scope) -> str | None:
        if scope["type"] != "http" or scope["method"] != "GET":
            return None
        path: str = scope["path"]
        if path.startswith(ASSETS):
            return "asset"
        if path.startswith("/api/") and not scope.get("query_string") and path in self.sources():
            return "source"
        return None

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        """Answer one request; only a qualifying whole body is held, and only until its last part."""
        kind = self._kind(scope)
        if kind is None:
            await self.app(scope, receive, send)
            return
        request = Headers(scope=scope)
        start: Message | None = None
        parts: list[bytes] = []
        passing = False

        async def capture(message: Message) -> None:
            nonlocal start, passing
            if passing:
                await send(message)
                return
            if message["type"] == "http.response.start":
                headers = Headers(raw=message["headers"])
                length = headers.get("content-length", "")
                if (
                    message["status"] != 200  # noqa: PLR2004 - HTTP OK
                    or "content-encoding" in headers
                    or (kind == "source" and not headers.get("content-type", "").startswith("application/json"))
                    or not length.isdigit()
                    or int(length) > MAX_BODY
                ):
                    passing = True
                    await send(message)
                    return
                start = message
                return
            if message["type"] != "http.response.body" or start is None:
                await send(message)
                return
            parts.append(message.get("body", b""))
            if message.get("more_body", False):
                return
            await self._answer(kind, request, start, b"".join(parts), send)

        await self.app(scope, receive, capture)

    @staticmethod
    async def _answer(kind: str, request: Headers, start: Message, body: bytes, send: Send) -> None:
        headers = MutableHeaders(scope=start)
        tag = hashlib.sha256(body).hexdigest()[:32]
        zipped = (
            len(body) >= GZIP_MIN
            and headers.get("content-type", "").startswith(COMPRESSIBLE)  # pictures are compressed already
            and "range" not in request
            and _wants_gzip(request.get("accept-encoding", ""))
        )
        if zipped:
            packed = gzip.compress(body, compresslevel=6, mtime=0)
            zipped = len(packed) < len(body)
            body = packed if zipped else body
        etag = f'"{tag}-gz"' if zipped else f'"{tag}"'
        headers["ETag"] = etag
        headers.add_vary_header("Accept-Encoding")
        if kind == "source":
            headers["Cache-Control"] = SOURCE_CACHE  # an authenticated read: the person's own browser alone keeps it
        if _matches(request.get("if-none-match", ""), {f'"{tag}"', f'"{tag}-gz"'}):
            del headers["content-type"]
            del headers["content-length"]
            await send({**start, "status": 304, "headers": headers.raw})
            await send({"type": "http.response.body", "body": b""})
            return
        if zipped:
            headers["Content-Encoding"] = "gzip"
        headers["Content-Length"] = str(len(body))
        await send({**start, "headers": headers.raw})
        await send({"type": "http.response.body", "body": body})

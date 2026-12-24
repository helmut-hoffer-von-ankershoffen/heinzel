"""Gzip for what a view reads again and again, and an ETag with 304 for its bundle's files.

Only two kinds of answer qualify, each a whole body of at most `MAX_BODY` bytes whose length is known before it is
sent:

- a plugin view's asset (`GET /plugin-assets/...`): installed files, public to whoever reaches the server (module
  scripts carry no token). Each gets an ETag and a 304 when the request names it; text above `GZIP_MIN` is gzipped.
  Its address names the bundle's fingerprint and the route serves only a file with its declared digest, so the work
  for one address is done once and kept (`_PACKED`).
- a view source (`GET /api/<source path>` without a query): an authenticated read, so it keeps the API's
  `Cache-Control: no-store` (ADR 0039) and gets no ETag: a browser that stores nothing never revalidates. It is only
  gzipped. BREACH needs an attacker who can make the person's browser send many authenticated requests and measure
  their length; here every API request needs the bearer token in a header (no cookie rides along), the exact-origin
  guard refuses other sites, and loopback HTTP has no ciphertext to measure. A source answer that ever carries a
  secret (a token, a key) must not be gzipped.

Everything else passes through untouched and unbuffered: event streams, other API answers, a request with a query,
any method but GET (HEAD is not routed here), any status but 200, a body that is already encoded and a larger body.
Films handle their own ranges, identity ETags and conditional requests at every allowed size (`_ranges`).
Hashing and gzip of a body above `OFF_LOOP` run in a worker thread, never on the event loop.
"""

import gzip
import hashlib
from collections import OrderedDict
from collections.abc import Callable
from typing import TYPE_CHECKING

import anyio.to_thread
from starlette.datastructures import Headers, MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from heinzel.kernel import OperationLet, ViewLet, operation_path

if TYPE_CHECKING:
    from heinzel.kernel._head_view import HeadKernel

GZIP_MIN = 1024
"""Bodies below this many bytes are sent as they are: the gzip header and the work outweigh the saving."""
MAX_BODY = 4 * 1024 * 1024
"""A larger answer passes through as it is: the server holds at most this per request (a view file's own limit)."""
OFF_LOOP = 256 * 1024
"""Hashing and gzip of a larger body run in a worker thread."""
PACKED_BYTES = 32 * 1024 * 1024
"""What the kept asset answers may hold in all; the oldest go first."""
PACKED_ENTRIES = 4096
"""How many asset answers are kept at most."""
COMPRESSIBLE = ("application/json", "text/javascript", "text/css")
ASSETS = "/plugin-assets/"
GZIP = frozenset({"gzip", "x-gzip"})


def view_sources(kernel: "HeadKernel") -> Callable[[], frozenset[str]]:
    """The paths under which the active views' read-only sources answer now, each `/api/<operation path>`.

    Computed again only when the set of view declarations changes (a plugin added, removed, turned on or off).
    """
    known: dict[tuple[tuple[str, str, str], ...], frozenset[str]] = {}

    def paths() -> frozenset[str]:
        views = list(kernel.lets(ViewLet))
        key = tuple((record.qualname, view.name, view.source) for record, view in views)
        if (found := known.get(key)) is not None:
            return found
        operations = {(record.qualname, op.name): (record, op) for record, op in kernel.lets(OperationLet)}
        result: set[str] = set()
        for record, view in views:
            source = operations.get((record.qualname, view.source))
            if source is not None and source[1].read_only:
                result.add("/api/" + "/".join(operation_path(kernel, *source)))
        known.clear()
        known[key] = frozenset(result)
        return known[key]

    return paths


def wants(accept: str, codings: frozenset[str]) -> bool:
    """Whether an Accept-Encoding header names one of `codings` and does not refuse it (`;q=0`)."""
    for part in accept.split(","):
        coding, *params = (piece.strip().lower() for piece in part.split(";"))
        if coding in codings:
            for param in params:
                name, _, value = param.partition("=")
                if name.strip() == "q":
                    try:
                        return float(value) > 0
                    except ValueError:
                        return False
            return True
    return False


def matched_etag(header: str, tags: list[str]) -> str | None:
    """The tag of `tags` the request's If-None-Match names (weakly compared), `tags[0]` for `*`, else None."""
    candidates = {value.strip().removeprefix("W/") for value in header.split(",") if value.strip()}
    if "*" in candidates:
        return tags[0]
    return next((tag for tag in tags if tag in candidates), None)


def _pack(body: bytes, compress: bool) -> tuple[str, bytes | None]:
    tag = hashlib.sha256(body).hexdigest()[:32]
    if not compress:
        return tag, None
    packed = gzip.compress(body, compresslevel=6, mtime=0)
    return tag, packed if len(packed) < len(body) else None


async def _off_loop[T](size: int, work: Callable[[], T]) -> T:
    return await anyio.to_thread.run_sync(work) if size > OFF_LOOP else work()


class ViewCompression:
    """ASGI middleware for view assets and sources only: gzip above `GZIP_MIN` for text, an ETag for assets."""

    def __init__(self, app: ASGIApp, sources: Callable[[], frozenset[str]]) -> None:
        """Wrap `app`; `sources` names the current view sources' paths under `/api`."""
        self.app = app
        self.sources = sources
        self._packed: OrderedDict[tuple[str, int, bool], tuple[str, bytes | None]] = OrderedDict()
        self._packed_bytes = 0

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
                    or (kind == "asset" and headers.get("accept-ranges") == "bytes")  # films handle their own ETag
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
            body = b"".join(parts)
            if kind == "asset":
                await self._asset(scope["path"], request, start, body, send)
            else:
                await self._source(request, start, body, send)

        await self.app(scope, receive, capture)

    @staticmethod
    def _compressible(request: Headers, headers: MutableHeaders, body: bytes) -> bool:
        return (
            len(body) >= GZIP_MIN
            and headers.get("content-type", "").startswith(COMPRESSIBLE)  # pictures are compressed already
            and "range" not in request
        )

    async def _source(self, request: Headers, start: Message, body: bytes, send: Send) -> None:
        headers = MutableHeaders(scope=start)
        headers.add_vary_header("Accept-Encoding")  # Cache-Control stays the API's no-store: no ETag, no 304
        if self._compressible(request, headers, body) and wants(request.get("accept-encoding", ""), GZIP):
            _, packed = await _off_loop(len(body), lambda: _pack(body, compress=True))
            if packed is not None:
                headers["Content-Encoding"] = "gzip"
                body = packed
        headers["Content-Length"] = str(len(body))
        await send({**start, "headers": headers.raw})
        await send({"type": "http.response.body", "body": body})

    async def _asset(self, path: str, request: Headers, start: Message, body: bytes, send: Send) -> None:
        headers = MutableHeaders(scope=start)
        headers.add_vary_header("Accept-Encoding")
        compress = self._compressible(request, headers, body)
        # The path names the bundle's fingerprint and the route answered only an unchanged file: one content per key.
        key = (path, len(body), compress)
        kept = self._packed.get(key)
        if kept is not None:
            self._packed.move_to_end(key)  # least recently used goes first
        else:
            kept = await _off_loop(len(body), lambda: _pack(body, compress=compress))
            self._keep(key, kept)
        tag, packed = kept
        zipped = packed is not None and wants(request.get("accept-encoding", ""), GZIP)
        identity, gzipped = f'"{tag}"', f'"{tag}-gz"'
        sent = gzipped if zipped else identity
        if (matched := matched_etag(request.get("if-none-match", ""), [sent, identity, gzipped])) is not None:
            headers["ETag"] = matched  # the stored response the 304 refreshes is the one whose tag matched
            del headers["content-type"]
            del headers["content-length"]
            await send({**start, "status": 304, "headers": headers.raw})
            await send({"type": "http.response.body", "body": b""})
            return
        headers["ETag"] = sent
        if zipped and packed is not None:
            headers["Content-Encoding"] = "gzip"
            body = packed
        headers["Content-Length"] = str(len(body))
        await send({**start, "headers": headers.raw})
        await send({"type": "http.response.body", "body": body})

    def _keep(self, key: tuple[str, int, bool], value: tuple[str, bytes | None]) -> None:
        size = len(value[1] or b"")
        if size > PACKED_BYTES:
            return
        # Two requests that missed at once both store: the second replaces the first, which must not count twice.
        if (previous := self._packed.pop(key, None)) is not None:
            self._packed_bytes -= len(previous[1] or b"")
        self._packed[key] = value
        self._packed_bytes += size
        while self._packed and (self._packed_bytes > PACKED_BYTES or len(self._packed) > PACKED_ENTRIES):
            _, (_, old) = self._packed.popitem(last=False)
            self._packed_bytes -= len(old or b"")

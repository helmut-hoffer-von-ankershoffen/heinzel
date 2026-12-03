"""A bookmarked site's own favicon, fetched by hz from that site (ADR 0140): no third-party service, no browser request.

Only public HTTPS: every host is resolved first and connected to by the checked address, with the certificate still
verified for its name, so a bookmark can never make hz reach a loopback or private service. Each answer is bounded in
time and size, carries no cookies, referrer or identifying details, and only a small PNG, JPEG, GIF, ICO or SVG is kept.
An ICO too large to keep gives up its smallest single image instead. An SVG is only ever shown as an image, where it
runs no script and loads nothing.
"""

import http.client
import ipaddress
import socket
import ssl
import struct
from collections.abc import Callable
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit

MAX_PAGE_BYTES = 256 * 1024
"""Enough of a home page to reach its `<head>`; the rest is never read."""
MAX_ICON_DOWNLOAD = 128 * 1024
"""A multi-size `favicon.ico` fits; anything larger is not a favicon."""
MAX_SVG_BYTES = 32 * 1024
"""An SVG mark is drawn, not rasterised, so it is longer than a 32-pixel image."""
SVG = "image/svg+xml"
MAX_REDIRECTS = 3
MAX_CANDIDATES = 4
TIMEOUT = 4.0
USER_AGENT = "Heinzel-favicon/1"
_ICON_TYPES = {
    "image/png": (b"\x89PNG\r\n\x1a\n",),
    "image/jpeg": (b"\xff\xd8\xff",),
    "image/gif": (b"GIF87a", b"GIF89a"),
    "image/x-icon": (b"\x00\x00\x01\x00",),
}
_ICO_HEADER = 6
_ICO_ENTRY = 16
_ICO_COUNT_MAX = 64

_SPECIAL_USE = ("example", "test", "invalid", "localhost", "local", "internal", "home.arpa")
"""Names that are never a public site (RFC 2606, 6761, 6762, 8375): no request leaves for them at all."""
_EXAMPLE_DOMAINS = ("example.com", "example.net", "example.org")

type Resolve = Callable[[str, int], list[str]]


class _RefusedError(Exception):
    """An address hz does not fetch from, or an answer it does not keep."""


def resolve(host: str, port: int) -> list[str]:
    """The addresses of `host`, as the system resolves them."""
    return [str(info[4][0]) for info in socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)]


def public_address(host: str, port: int, lookup: Resolve = resolve) -> str:
    """One address of `host` to connect to, once every address it resolves to is public.

    Raises:
        _RefusedError: If it resolves to nothing, or to any loopback, private, link-local or other non-global address.
    """
    try:
        addresses = lookup(host, port)
    except (OSError, UnicodeError) as error:
        raise _RefusedError(host) from error
    if not addresses:
        raise _RefusedError(host)
    for address in addresses:
        ip = ipaddress.ip_address(address.split("%", 1)[0])
        if not ip.is_global or ip.is_multicast:
            raise _RefusedError(host)
    return addresses[0]


class _PinnedHTTPS(http.client.HTTPSConnection):
    """HTTPS to an address checked beforehand, verifying the certificate for the host's name."""

    def __init__(self, host: str, port: int, address: str, context: ssl.SSLContext) -> None:
        super().__init__(host, port, timeout=TIMEOUT, context=context)
        self._address = address
        self._tls = context

    def connect(self) -> None:
        raw = socket.create_connection((self._address, self.port), self.timeout)
        self.sock = self._tls.wrap_socket(raw, server_hostname=self.host)


def _parts(url: str) -> tuple[str, int, str]:
    parts = urlsplit(url)
    if parts.scheme != "https" or not parts.hostname or parts.username or parts.password:
        raise _RefusedError(url)
    path = (parts.path or "/") + (f"?{parts.query}" if parts.query else "")
    return parts.hostname, parts.port or 443, path


def _open(url: str, limit: int, lookup: Resolve) -> tuple[str, bytes, str]:
    """The final address, body (at most `limit` bytes) and media type of a GET, following a few HTTPS redirects.

    Raises:
        _RefusedError: If an address is not public HTTPS, the answer is not 200, or the body is larger than `limit`.
    """
    context = ssl.create_default_context()
    for _ in range(MAX_REDIRECTS + 1):
        host, port, path = _parts(url)
        connection = _PinnedHTTPS(host, port, public_address(host, port, lookup), context)
        try:
            status, location, body, media = _get(connection, path, limit)
        except (OSError, http.client.HTTPException, ValueError) as error:
            raise _RefusedError(url) from error
        finally:
            connection.close()
        if status in {301, 302, 303, 307, 308} and location:
            url = urljoin(url, location)
            continue
        if status != 200 or len(body) > limit:  # noqa: PLR2004
            raise _RefusedError(url)
        return url, body, media
    raise _RefusedError(url)


def _get(connection: http.client.HTTPSConnection, path: str, limit: int) -> tuple[int, str | None, bytes, str]:
    """Status, redirect target, body (one byte past `limit` at most) and media type of one plain GET."""
    connection.request("GET", path, headers={"User-Agent": USER_AGENT, "Accept": "*/*", "Accept-Encoding": "identity"})
    response = connection.getresponse()
    body = b"" if response.status != 200 else response.read(limit + 1)  # noqa: PLR2004
    media = (response.getheader("Content-Type") or "").split(";", 1)[0].strip().lower()
    return response.status, response.getheader("Location"), body, media


class _IconLinks(HTMLParser):
    """The `<link rel="icon">` addresses a page names, in its order; the head is enough."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.icons: list[tuple[int, str]] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag != "link":
            return
        values = {name.lower(): value or "" for name, value in attrs}
        rel = values.get("rel", "").lower().split()
        href = values.get("href", "").strip()
        if not href or ("icon" not in rel and "apple-touch-icon" not in rel):
            return
        svg = values.get("type", "").lower() == SVG or href.lower().split("?", 1)[0].endswith(".svg")
        sizes = values.get("sizes", "").lower()
        # Small first: 16 and 32 pixels fit the cache as they are; a touch icon is usually too large.
        # An SVG stands in right after them: sharp at any size, but longer to keep and to send.
        if any(size in sizes for size in ("16x16", "32x32")):
            rank = 0
        elif svg:
            rank = 1
        else:
            rank = 2 if "apple-touch-icon" not in rel else 3
        self.icons.append((rank, href))


def icon_links(page: str, base: str) -> list[str]:
    """The icon addresses a page names, smallest first, as absolute HTTPS addresses."""
    parser = _IconLinks()
    try:
        parser.feed(page)
        parser.close()
    except (AssertionError, ValueError):
        pass
    links: list[str] = []
    for _, href in sorted(parser.icons, key=lambda item: item[0]):
        url = urljoin(base, href)
        if urlsplit(url).scheme == "https" and url not in links:
            links.append(url)
    return links


def is_svg(data: bytes) -> bool:
    """Whether `data` opens an SVG document: its root tag, possibly after a declaration, comments or a doctype."""
    head = data[:4096].removeprefix(b"\xef\xbb\xbf").lstrip().lower()
    if head.startswith(b"<svg"):
        return True
    prolog = head.startswith((b"<?xml", b"<!--", b"<!doctype svg"))
    return prolog and b"<svg" in head and b"<html" not in head


def _kind(data: bytes) -> str | None:
    if is_svg(data):
        return SVG
    return next((media for media, magics in _ICON_TYPES.items() if data.startswith(magics)), None)


def smallest_ico(data: bytes, limit: int) -> bytes | None:
    """A single-image ICO of the largest image in `data` that keeps the whole file within `limit` bytes."""
    if len(data) < _ICO_HEADER or not data.startswith(_ICON_TYPES["image/x-icon"]):
        return None
    (count,) = struct.unpack_from("<H", data, 4)
    if not 0 < count <= _ICO_COUNT_MAX or len(data) < _ICO_HEADER + count * _ICO_ENTRY:
        return None
    best: tuple[int, bytes, bytes] | None = None
    for index in range(count):
        entry = data[_ICO_HEADER + index * _ICO_ENTRY : _ICO_HEADER + (index + 1) * _ICO_ENTRY]
        size, offset = struct.unpack_from("<II", entry, 8)
        side = entry[0] or 256
        image = data[offset : offset + size]
        if len(image) != size or _ICO_HEADER + _ICO_ENTRY + size > limit:
            continue
        if best is None or side > best[0]:
            best = (side, entry, image)
    if best is None:
        return None
    _, entry, image = best
    header = struct.pack("<HHH", 0, 1, 1)
    return header + entry[:8] + struct.pack("<II", len(image), _ICO_HEADER + _ICO_ENTRY) + image


def keepable(data: bytes, limit: int) -> tuple[str, bytes] | None:
    """The media type and bytes to cache, by the image's own signature, or None when it is no small image."""
    media = _kind(data)
    if media is None:
        return None
    if media == SVG:
        return (media, data) if len(data) <= MAX_SVG_BYTES else None
    if len(data) <= limit:
        return media, data
    if media == "image/x-icon" and (small := smallest_ico(data, limit)):
        return media, small
    return None


def special_use(host: str) -> bool:
    """Whether `host` is a documentation, test or local-only name rather than a public site."""
    name = host.lower().rstrip(".")
    return any(name == suffix or name.endswith(f".{suffix}") for suffix in (*_SPECIAL_USE, *_EXAMPLE_DOMAINS))


def fetch_favicon(origin: str, limit: int, lookup: Resolve = resolve) -> tuple[str, bytes] | None:
    """The icon `origin`'s home page names, else its `/favicon.ico`, small enough to keep; None when there is none."""
    if special_use(urlsplit(origin).hostname or "localhost"):
        return None
    candidates: list[str] = []
    try:
        base, page, media = _open(f"{origin}/", MAX_PAGE_BYTES, lookup)
        if media in {"text/html", "application/xhtml+xml", ""}:
            candidates = icon_links(page.decode("utf-8", "replace"), base)
    except _RefusedError:
        pass
    fallback = f"{origin}/favicon.ico"
    if fallback not in candidates:
        candidates.append(fallback)
    for url in candidates[:MAX_CANDIDATES]:
        try:
            _, data, _ = _open(url, MAX_ICON_DOWNLOAD, lookup)
        except _RefusedError:
            continue
        if kept := keepable(data, limit):
            return kept
    return None

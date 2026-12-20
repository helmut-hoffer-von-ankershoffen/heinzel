"""A plugin view's film as a `<video>` needs it: one byte range at a time, so it can seek (RFC 9110, section 14).

Only a film (`VIEW_FILMS`: mp4 only) is answered with ranges; every other view file stays a whole body. A film is held
whole in memory once its digest is checked (at most `MAX_VIEW_FILM`), and a range is a slice of it.

- No `Range`, a malformed one, more than one range or an `If-Range` that doesn't name this film's ETag: the whole film,
  200, as RFC 9110 allows (a server may always ignore `Range`).
- One satisfiable range (`bytes=a-b`, `bytes=a-`, `bytes=-n`): 206 with `Content-Range`; an end past the film is cut.
- A range starting at or past the end, or a suffix of zero bytes: 416 with `Content-Range: bytes */<size>`.

The address names the bundle's fingerprint and the file is served only with its declared digest, so a range of one
address never mixes two contents; the ETag is the one the view compression gives the whole body.
"""

import re
from collections.abc import Mapping
from typing import Literal

from fastapi import Response

from heinzel.heads.web._assets import IMMUTABLE_PRIVATE
from heinzel.heads.web._compress import matched_etag

FILMS = {".mp4": "video/mp4", ".m4a": "audio/mp4"}
"""A view's films by suffix (any case), with their type: mp4 only. The kernel's `VIEW_FILMS` bounds the same files;
a test keeps the two equal. Kept here, not imported, so this head loads beside a kernel from before films."""
PARTIAL = 206
UNSATISFIABLE = 416
_RANGE = re.compile(r"bytes=(\d{0,19})-(\d{0,19})")


def requested_range(header: str | None, size: int) -> tuple[int, int] | Literal[False] | None:
    """The one inclusive range `header` asks of `size` bytes; None to send it whole, False when unsatisfiable."""
    found = None if header is None else _RANGE.fullmatch(header.strip().replace(" ", ""))
    if found is None or found.groups() == ("", ""):
        return None  # none, not bytes, several ranges, or no numbers: ignored
    first, last = found.groups()
    if not first:
        suffix = int(last)
        return (max(size - suffix, 0), size - 1) if suffix and size else False
    start = int(first)
    if last and int(last) < start:
        return None  # invalid: ignored, not refused
    return (start, min(int(last), size - 1) if last else size - 1) if start < size else False


def film_response(content: bytes, media: str, digest: str, request: Mapping[str, str]) -> Response:
    """The film, whole or the one range asked for, with what a `<video>` needs to seek."""
    tag = f'"{digest[:32]}"'
    size = len(content)
    headers = {"Accept-Ranges": "bytes", "Cache-Control": IMMUTABLE_PRIVATE, "ETag": tag}
    if matched_etag(request.get("if-none-match", ""), [tag]):
        return Response(status_code=304, headers=headers)
    if_range = request.get("if-range")
    wanted = requested_range(request.get("range"), size) if if_range is None or if_range.strip() == tag else None
    if wanted is False:
        refused = {"Accept-Ranges": "bytes", "Cache-Control": "no-store", "Content-Range": f"bytes */{size}"}
        return Response(status_code=UNSATISFIABLE, headers=refused)
    if wanted is None:
        return Response(content, media_type=media, headers=headers)
    start, end = wanted
    headers["Content-Range"] = f"bytes {start}-{end}/{size}"
    return Response(memoryview(content)[start : end + 1], status_code=PARTIAL, media_type=media, headers=headers)

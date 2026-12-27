"""A link in another workspace opens a Heinzel's page here (ADR 0219); every other request of another site is refused.

A browser says of such a click that another site made it, also between two computers of one person. The app itself is
never the answer to it: the app acts on what stands behind the `#` of an address, such as a text to send, and no server
ever sees that part. So the answer is a page of a few words without a script, which goes on to the same address without
it. That second request comes from here, and every check applies to it as always.

A file of its own, which no published hz has loaded (ADR 0180).
"""

import re
from collections.abc import Callable
from typing import Final

from starlette.datastructures import Headers
from starlette.requests import Request
from starlette.responses import HTMLResponse, Response

_PAGE: Final = re.compile(r"/heinzel/hz-[0-9A-HJKMNP-TV-Z]{26}")
_SITE: Final = b"sec-fetch-site"
_WORDS: Final = """<!doctype html>
<html lang="en">
<meta charset="utf-8">
<meta name="color-scheme" content="light dark">
<meta http-equiv="refresh" content="0;url={path}">
<title>Heinzel</title>
<p><a href="{path}">Open this Heinzel</a></p>
</html>
"""
CSP: Final = "default-src 'none'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"


def opens_a_heinzel(request: Request) -> bool:
    """Whether a click on another site opens the page of one Heinzel, with nothing else in the address."""
    headers = request.headers
    return (
        request.method == "GET"
        and _PAGE.fullmatch(request.scope["path"]) is not None
        and not request.url.query
        and headers.getlist("origin") == []
        and headers.getlist("sec-fetch-mode") == ["navigate"]
        and headers.getlist("sec-fetch-dest") == ["document"]
        and headers.getlist("sec-fetch-site") in (["same-site"], ["cross-site"])
    )


def checked_headers(request: Request) -> Headers:
    """The headers of such a click without the browser's word that another site made it: all else is checked."""
    return Headers(raw=[each for each in request.headers.raw if each[0].lower() != _SITE])


def goes_on(request: Request, secure: Callable[[Response, str], None]) -> HTMLResponse:
    """The page that leads on. Its address is one `opens_a_heinzel` has let through: an id and nothing else.

    `secure` adds the headers every page here has; this one may load and run nothing at all.
    """
    path: str = request.scope["path"]
    response = HTMLResponse(_WORDS.format(path=path))
    secure(response, path)
    response.headers.update({"Cache-Control": "no-store", "Content-Security-Policy": CSP})
    return response


__all__ = ["CSP", "checked_headers", "goes_on", "opens_a_heinzel"]

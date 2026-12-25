"""The one way the system module and its submodules talk to GitHub: a GET to api.github.com that returns JSON.

Shared by `hz system release` (never with a token, ADR 0031) and `hz system plugin search` (with the user's token, if
configured). The token, if any, never leaves api.github.com: redirects elsewhere are refused.
"""

import hashlib
import http.client
import json
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from concurrent.futures import Future
from typing import Any, override

from pydantic import SecretStr

from heinzel import __version__
from heinzel._adapter_system import SYSTEM_CLOCK
from heinzel.services.core import _github_limit

GITHUB_API = "https://api.github.com"
MAX_BYTES = 1_000_000
"""Largest answer read from GitHub; a page of releases can reach it (`_release_pages` then asks for less)."""


_CONDITIONAL: dict[str, tuple[str, bytes]] = {}
"""The last ETag and body per request, so a repeat asks "changed?" and a 304 costs no rate limit."""
_CONDITIONAL_LIMIT = 256
GH_KEEPS = 600
"""For how many seconds an answer that the gh CLI keeps on disk counts in a look nobody asked for."""
_person_asked_at = [float("-inf")]


def person_asks() -> None:
    """A person wants to know now: from here on no answer from before this moment counts (`gh_keeps`)."""
    _person_asked_at[0] = SYSTEM_CLOCK.monotonic()


def gh_keeps() -> str:
    """How old an answer on disk may be, as `gh api --cache` takes it: every process of the person shares them.

    One second at least: gh then asks anew and keeps the answer, so the next scheduled look reads it, not an older one.
    """
    return f"{max(1.0, min(GH_KEEPS, SYSTEM_CLOCK.monotonic() - _person_asked_at[0])):.1f}s"


class TooLargeError(ValueError):
    """An answer is larger than `MAX_BYTES`; asking for less at once may help."""


class RateLimitedError(OSError):
    """GitHub refused a request because the caller's request limit is used up, until `reset` (epoch seconds)."""

    def __init__(self, reset: int | None, *, authenticated: bool) -> None:
        super().__init__("GitHub's request limit is used up")
        self.reset = reset
        self.authenticated = authenticated

    def message(self) -> str:
        """What a person should read: when it returns, and how to lift it."""
        when = time.strftime("%H:%M", time.localtime(self.reset)) if self.reset else "later"
        advice = (
            "Try again then."
            if self.authenticated
            else "Try again then, or set github_token (or sign in with `gh auth login`) for a much higher limit."
        )
        return f"GitHub's request limit is used up until {when}. {advice}"


def rate_limit_in(text: str) -> bool:
    """Whether a gh/GitHub error text says the request limit is used up."""
    lowered = text.lower()
    return "rate limit" in lowered or "secondary rate" in lowered or "abuse detection" in lowered


class _GitHubApiRedirects(urllib.request.HTTPRedirectHandler):
    """Follows redirects within api.github.com only.

    urllib's default handler copies the Authorization header to any redirect target, another host or plain http.
    A redirect elsewhere is refused, which surfaces as the redirect's HTTPError.
    """

    @override
    def redirect_request(
        self,
        req: urllib.request.Request,
        fp: Any,
        code: int,
        msg: str,
        headers: Any,
        newurl: str,
    ) -> urllib.request.Request | None:
        if not newurl.startswith(f"{GITHUB_API}/"):
            return None
        return super().redirect_request(req, fp, code, msg, headers, newurl)


class _NoRedirects(urllib.request.HTTPRedirectHandler):
    """Never follows a redirect: the answer is the redirect itself."""

    @override
    def redirect_request(
        self,
        req: urllib.request.Request,
        fp: Any,
        code: int,
        msg: str,
        headers: Any,
        newurl: str,
    ) -> urllib.request.Request | None:
        return None


REDIRECTS = frozenset({301, 302, 307, 308})


def _head(url: str, timeout: float) -> tuple[int, str]:
    """HEAD `url` without following redirects: its status and `Location`; the seam tests fake.

    Raises:
        OSError: If github.com cannot be reached or answers with an error other than a redirect.
    """
    request = urllib.request.Request(  # noqa: S310 - https, checked by the caller
        url, method="HEAD", headers={"User-Agent": f"heinzel/{__version__}"}
    )
    try:
        with urllib.request.build_opener(_NoRedirects).open(request, timeout=timeout) as response:
            return response.status, ""
    except urllib.error.HTTPError as error:
        location = str(error.headers.get("Location", "")) if error.headers else ""
        error.close()
        if error.code in REDIRECTS:
            return error.code, location
        raise OSError(error) from error
    except http.client.HTTPException as exc:
        raise OSError(exc) from exc


def head(url: str, timeout: float) -> tuple[int, str]:
    """HEAD `url` on github.com without following redirects: its status and `Location`, no token.

    Raises:
        OSError: If github.com cannot be reached or answers with an error other than a redirect.
    """
    return _head(url, timeout)


def latest_release_url(repository: str, timeout: float) -> str:
    """The page of the repository's latest published release, from github.com's own redirect.

    `github.com/<repository>/releases/latest` redirects to the tag's page; asking it spends none of the anonymous REST
    API's 60 requests an hour per address, which a shared network or a busy day exhausts (the release check then
    never learns that a newer release exists). It sends only the `heinzel/<version>` User-Agent, no token.

    Raises:
        OSError: If github.com cannot be reached or answers with an error.
        ValueError: If the answer is no redirect to a tag page of this repository.
    """
    prefix = f"https://github.com/{repository}/releases/tag/"
    status, location = _head(f"https://github.com/{repository}/releases/latest", timeout)
    tag = location[len(prefix) :]
    tag_page = location.lower().startswith(prefix.lower()) and tag != "" and not set(tag) & set("/?#")
    if status not in REDIRECTS or not tag_page:
        msg = "the latest release did not redirect to a tag page of the repository"
        raise ValueError(msg)
    return location


def _open(request: urllib.request.Request, timeout: float) -> bytes:
    """Send a request to GitHub and read at most `MAX_BYTES` + 1 of the answer; the seam tests fake.

    Raises:
        RateLimitedError: If the request limit is used up.
        HTTPError: If GitHub answers with another error.
        OSError: If GitHub cannot be reached.
    """
    anonymous = not request.has_header("Authorization")
    if anonymous and (until := _github_limit.waits_until()) is not None:
        raise RateLimitedError(int(until), authenticated=False)
    opener = urllib.request.build_opener(_GitHubApiRedirects)
    authority = hashlib.sha256(str(request.get_header("Authorization", "")).encode()).hexdigest()
    key = f"{request.full_url}\n{authority}"
    known = _CONDITIONAL.get(key)
    if known is not None:
        request.add_header("If-None-Match", known[0])
    try:
        with opener.open(request, timeout=timeout) as response:
            body: bytes = response.read(MAX_BYTES + 1)
            etag = getattr(response, "headers", {}).get("ETag")
            if etag and len(body) <= MAX_BYTES:
                if len(_CONDITIONAL) >= _CONDITIONAL_LIMIT:
                    _CONDITIONAL.pop(next(iter(_CONDITIONAL)))
                _CONDITIONAL[key] = (etag, body)
            return body
    except urllib.error.HTTPError as exc:
        if exc.code == http.HTTPStatus.NOT_MODIFIED and known is not None:
            exc.close()
            return known[1]
        headers = exc.headers
        remaining = headers.get("X-RateLimit-Remaining") if headers else None
        if exc.code == http.HTTPStatus.TOO_MANY_REQUESTS or (
            exc.code == http.HTTPStatus.FORBIDDEN and remaining == "0"
        ):
            reset = headers.get("X-RateLimit-Reset") if headers else None
            retry = headers.get("Retry-After") if headers else None
            when = (
                int(reset)
                if reset and reset.isdigit()
                else (int(time.time()) + int(retry) if retry and retry.isdigit() else None)
            )
            if anonymous:  # every part of hz here shares that limit, so all of them wait
                _github_limit.refused(exc.code, dict(headers.items()) if headers else None)
            exc.close()
            raise RateLimitedError(when, authenticated=not anonymous) from None
        raise
    except http.client.HTTPException as exc:  # e.g. a truncated answer: as unreachable as a refused connection
        raise OSError(exc) from exc


class _AssetRedirects(urllib.request.HTTPRedirectHandler):
    """A release asset redirects to GitHub's storage: follow only there, and only over HTTPS."""

    @override
    def redirect_request(
        self,
        req: urllib.request.Request,
        fp: Any,
        code: int,
        msg: str,
        headers: Any,
        newurl: str,
    ) -> urllib.request.Request | None:
        if not asset_host(newurl):
            raise urllib.error.HTTPError(req.full_url, code, "unexpected asset redirect", headers, fp)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def asset_host(url: str) -> bool:
    """Whether `url` is HTTPS on github.com or GitHub's release storage."""
    parts = urllib.parse.urlsplit(url)
    host = parts.hostname or ""
    return parts.scheme == "https" and (host == "github.com" or host.endswith(".githubusercontent.com"))


WHOLE_READ = 10.0
"""Seconds one small file may take in all: the timeout of a connection counts only between two packets."""
_reading: dict[str, tuple[float, Future[bytes]]] = {}
"""What is being read now: when it is given up, and its answer."""
_reading_lock = threading.Lock()


def _within(url: str, ask: Callable[[], bytes]) -> bytes:
    """What `ask` reads from `url`, or no answer after `WHOLE_READ`, however slowly the server sends.

    Who wants the same file meanwhile waits for the same answer. A read that is given up ends in the background; until
    then `url` is not asked again, so none pile up.

    Raises:
        TimeoutError: If it takes longer.
    """
    with _reading_lock:
        running = _reading.get(url)
        until, answer = running or (SYSTEM_CLOCK.deadline(WHOLE_READ), Future[bytes]())
        if running is None:
            _reading[url] = until, answer

    def read() -> None:
        try:
            found = ask()
        except BaseException as exc:  # noqa: BLE001 - raised again where it was asked
            _reading.pop(url, None)
            answer.set_exception(exc)
        else:
            _reading.pop(url, None)  # before the answer: whoever gets it may ask again at once
            answer.set_result(found)

    if running is None:
        threading.Thread(target=read, name="hz-read", daemon=True).start()
    try:
        return answer.result(max(0.0, until - SYSTEM_CLOCK.monotonic()))
    except TimeoutError as exc:
        msg = f"no whole answer within {WHOLE_READ:.0f} s"
        raise TimeoutError(msg) from exc


def read_asset(url: str, timeout: float) -> bytes:
    """A small public release asset, without a token; at most `MAX_BYTES` + 1 and `WHOLE_READ` seconds.

    Raises:
        OSError: If GitHub cannot be reached, answers with an error, too slowly or redirects elsewhere.
        ValueError: If `url` is not on github.com over HTTPS.
    """
    if not asset_host(url):
        msg = f"not a GitHub asset URL: {url}"
        raise ValueError(msg)
    request = urllib.request.Request(url, headers={"User-Agent": f"heinzel/{__version__}"})  # noqa: S310 - https, checked
    return _within(url, lambda: _read(_AssetRedirects, request, timeout, MAX_BYTES + 1))


def _read(redirects: type, request: urllib.request.Request, timeout: float, most: int) -> bytes:
    until = SYSTEM_CLOCK.deadline(WHOLE_READ)
    body = b""
    try:
        with urllib.request.build_opener(redirects).open(request, timeout=timeout) as response:
            while len(body) < most and (piece := response.read1(most - len(body))):
                body += piece
                if SYSTEM_CLOCK.monotonic() > until:
                    raise TimeoutError
            return body
    except http.client.HTTPException as exc:
        raise OSError(exc) from exc


def read_unredirected(url: str, timeout: float, limit: int) -> bytes:
    """A public file at our own fixed address, without a token or a redirect.

    At most `limit` + 1 bytes, in at most `WHOLE_READ` seconds.

    Raises:
        HTTPError: If it answers with an error or a redirect (an `OSError`).
        OSError: If it can't be reached or is too slow.
    """
    request = urllib.request.Request(url, headers={"User-Agent": f"heinzel/{__version__}"})  # noqa: S310 - a constant
    return _within(url, lambda: _read(_NoRedirects, request, timeout, limit + 1))


def get_json(url: str, token: SecretStr | None, timeout: float) -> Any:  # noqa: ANN401 - free-form JSON
    """GET a GitHub API URL with a `heinzel/<version>` User-Agent and, if given, the token; parse the JSON answer.

    Raises:
        OSError: If GitHub cannot be reached or answers with an error, e.g. when rate-limited.
        TooLargeError: If the answer is larger than `MAX_BYTES` (a `ValueError`).
        ValueError: If the URL is not on api.github.com, or the answer is not JSON.
    """
    if not url.startswith(f"{GITHUB_API}/"):
        msg = f"not a GitHub API URL: {url}"
        raise ValueError(msg)
    headers = {"Accept": "application/vnd.github+json", "User-Agent": f"heinzel/{__version__}"}
    if token is not None:
        headers["Authorization"] = f"Bearer {token.get_secret_value()}"
    body = _open(urllib.request.Request(url, headers=headers), timeout)  # noqa: S310 - https, checked above
    if len(body) > MAX_BYTES:
        msg = f"the answer is larger than {MAX_BYTES} bytes"
        raise TooLargeError(msg)
    return json.loads(body)

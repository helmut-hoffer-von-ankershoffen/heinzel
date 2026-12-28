"""A town hz's own list doesn't have, asked online: the one request, and what is taken of its answer (ADR 0251).

What goes out is the name somebody typed, or a point with two decimals, and that hz asks; nothing of who asks or why.
The service is Photon, run by komoot with the map of OpenStreetMap. Its terms (photon.komoot.io) allow occasional
questions of a project, without a key. Whoever runs a Photon of their own sets its address.
"""

__lazy_modules__ = ["heinzel.modules.system.place._towns"]

import http.client
import json
import re
import socket
import threading
import time
import unicodedata
import urllib.error
import urllib.request
from collections.abc import Callable, Iterator, Mapping
from contextlib import suppress
from typing import Any, Final, Self, cast, override
from urllib.parse import urlencode

from pydantic import ValidationError

from heinzel import __version__
from heinzel.modules.system.place._answer import OnlineTown, Question
from heinzel.modules.system.place._towns import REACH_KM, plain
from heinzel.spec._place import kilometres

SECONDS: Final = 4.0
"""How long a whole request may take, whatever still comes; less than a person waits who has typed a name."""
_WHO: Final = f"heinzel/{__version__} (+https://heinzel.team/)"
_MOST: Final = 256 * 1024
_ANSWERS: Final = 10
_POINT: Final = 2
_KINDS: Final = frozenset(
    {"city", "town", "village", "hamlet", "municipality", "borough", "suburb", "quarter", "neighbourhood"}
)
_WORD: Final = re.compile(r"\w+")


class NoAnswerError(Exception):
    """The service was not reached, refused, or said what hz can't read."""


def ask(service: str, question: Question, knows: Callable[[str], bool]) -> OnlineTown | None:
    """The town of this name, or the nearest one to this point; None when the service knows none.

    `knows`: whether hz's list has a region or country of this name. Then the answer must lie in it; a word it doesn't
    have may be in another language, and the service was told it.

    Raises:
        NoAnswerError: If there is no answer hz can read.
    """
    if isinstance(question, str):
        layers = [("layer", each) for each in ("city", "district", "locality")]
        said = _get(_url(service, "api/", ("q", question), *layers), SECONDS)
        return _meant(question, list(_towns_in(said)), knows)
    at = ("lat", f"{question[0]:.2f}"), ("lon", f"{question[1]:.2f}")
    said = _get(_url(service, "reverse", *at, ("radius", f"{REACH_KM:.0f}"), ("layer", "city")), SECONDS)
    near = [(kilometres(question, town.point), town) for town, _ in _towns_in(said)]
    return min((each for each in near if each[0] <= REACH_KM), key=lambda each: each[0], default=(0.0, None))[1]


def _url(service: str, what: str, *said: tuple[str, str]) -> str:
    return f"{service}/{what}?{urlencode([*said, ('limit', str(_ANSWERS)), ('lang', 'en')])}"


class _NoRedirects(urllib.request.HTTPRedirectHandler):
    @override
    def redirect_request(self, req: Any, fp: Any, code: int, msg: str, headers: Any, newurl: str) -> None:
        """Another address would hear what was meant for this one."""


class _Clock:
    """One time for a whole request: when it is over, the socket is shut under whoever still reads from it."""

    def __init__(self, seconds: float) -> None:
        self._until, self._timer = time.monotonic() + seconds, threading.Timer(0, lambda: None)

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_: object) -> None:
        self._timer.cancel()

    def left(self) -> float:
        """The seconds that are left.

        Raises:
            TimeoutError: If the time is over.
        """
        if (left := self._until - time.monotonic()) <= 0:
            raise TimeoutError
        return left

    def watch(self, opened: socket.socket) -> None:
        """Shut this one when the time is over."""

        def shut() -> None:
            with suppress(OSError):  # past the encryption: that one belongs to the thread that reads
                socket.socket.shutdown(opened, socket.SHUT_RDWR)

        self._timer = threading.Timer(self.left(), shut)
        self._timer.daemon = True
        self._timer.start()


class _Timed(http.client.HTTPConnection):
    """A connection on the clock of its request."""

    clock: _Clock

    @override
    def connect(self) -> None:
        super().connect()
        self.sock.settimeout(self.clock.left())  # for the handshake too, which comes next

    @override
    def getresponse(self) -> http.client.HTTPResponse:
        self.clock.watch(self.sock)
        return super().getresponse()


class _TimedTLS(http.client.HTTPSConnection, _Timed):
    """The same with encryption: its handshake begins where `_Timed.connect` ends."""


class _OnTheClock(urllib.request.HTTPSHandler, urllib.request.HTTPHandler):
    def __init__(self, clock: _Clock) -> None:
        super().__init__()
        self._clock = clock

    def _open(self, kind: type[_Timed], req: urllib.request.Request) -> http.client.HTTPResponse:
        def connection(host: str, timeout: float) -> _Timed:
            made = kind(host, timeout=timeout)
            made.clock = self._clock
            return made

        return self.do_open(cast("Any", connection), req)

    @override
    def http_open(self, req: urllib.request.Request) -> http.client.HTTPResponse:
        return self._open(_Timed, req)

    @override
    def https_open(self, req: urllib.request.Request) -> http.client.HTTPResponse:
        return self._open(_TimedTLS, req)


def _get(url: str, seconds: float) -> bytes:
    """The answer to one request; the seam tests fake, for no test asks the real service.

    Raises:
        NoAnswerError: If it can't be reached, answers with an error or another address, says too much or takes longer.
    """
    headers = {"Accept": "application/json", "User-Agent": _WHO}
    try:
        request = urllib.request.Request(url, headers=headers)  # noqa: S310 - the setting takes https alone
        with _Clock(seconds) as clock:
            opener = urllib.request.build_opener(_NoRedirects, _OnTheClock(clock))
            with opener.open(request, timeout=seconds) as response:
                body: bytes = response.read(_MOST + 1)
            clock.left()  # a socket that was shut looks like the end of an answer
    except urllib.error.HTTPError as error:
        error.close()
        raise NoAnswerError from error
    except (OSError, ValueError, http.client.HTTPException) as error:
        raise NoAnswerError from error
    if len(body) > _MOST:
        raise NoAnswerError
    return body


def _towns_in(body: bytes) -> Iterator[tuple[OnlineTown, str]]:
    """The towns in an answer, each with the words of where it lies; what is no town or looks odd is left out.

    Yields:
        A town, and its city, county, region and country in one text.

    Raises:
        NoAnswerError: If this is no answer of such a service.
    """
    try:
        features = _table(json.loads(body)).get("features")
    except (ValueError, RecursionError) as error:
        raise NoAnswerError from error
    if not isinstance(features, list):
        raise NoAnswerError
    for each in cast("list[object]", features)[:_ANSWERS]:
        about, middle = _table(_table(each).get("properties")), _table(_table(each).get("geometry")).get("coordinates")
        if not _is_a_town(about) or not isinstance(middle, list) or len(cast("list[object]", middle)) != _POINT:
            continue
        said = {"name": about.get("name"), "region": about.get("state", ""), "country": about.get("country", "")}
        try:
            town = OnlineTown.model_validate(said | {"longitude": middle[0], "latitude": middle[1]})
        except ValidationError:
            continue
        lies = (about.get(what) for what in ("city", "county", "state", "country"))
        rounded = {"latitude": round(town.latitude, 2), "longitude": round(town.longitude, 2)}
        yield town.model_copy(update=rounded), " ".join(each for each in lies if isinstance(each, str))


def _table(value: object) -> Mapping[str, Any]:
    return cast("Mapping[str, Any]", value) if isinstance(value, dict) else {}


def _is_a_town(about: Mapping[str, Any]) -> bool:
    key, value = about.get("osm_key"), about.get("osm_value")
    if not isinstance(key, str) or not isinstance(value, str):
        return False
    return (key, value) == ("boundary", "administrative") or (key == "place" and value in _KINDS)


def _words(text: str) -> list[str]:
    return _WORD.findall(plain(text))


def _meant(question: str, found: list[tuple[OnlineTown, str]], knows: Callable[[str], bool]) -> OnlineTown | None:
    """The town that is called so, else one whose name has all these words: the service guesses at typos, hz doesn't."""
    typed, _, where = (part.strip() for part in question.partition(","))
    if where and knows(where):
        found = [(town, lies) for town, lies in found if set(_words(where)) <= set(_words(lies))]
    if not (asked := _words(typed)):
        return None
    if not any("LATIN" in unicodedata.name(sign, "") for sign in typed):  # another script: the service translated it
        return found[0][0] if found else None
    same = [town for town, _ in found if _words(town.name) == asked]
    alike = [town for town, _ in found if set(asked) <= set(_words(town.name))]
    return next(iter([*same, *alike]), None)

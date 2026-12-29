"""Looks at one web page as somebody who is not signed in: one GET, no cookie, nothing about its person (ADR 0204).

Only by hz's guard for addresses outside (`services.core._outside`), asked anew at each redirect. HTTPS, or HTTP where
the person wrote it so; never from HTTPS back to HTTP. A page has a limit in time and in size. Whether a page is down
is what this file says, not what an AI makes of it: no answer or an error of the server is down, a page that only does
not let hz in is not, and when nothing outside answers this computer nobody knows. No word of a page gets into what hz
says of it: not where it leads, not what it calls its kind.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel",
]

import base64
import errno
import hashlib
import http.client
import json
import re
import socket
import ssl
import sys
import threading
import time
import zlib
from collections.abc import Callable
from contextlib import suppress
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from functools import cache
from itertools import zip_longest
from pathlib import Path
from typing import Final, Literal, NoReturn, Self, cast
from urllib.parse import quote, urljoin, urlsplit

from heinzel import clean_text
from heinzel.modules.heinzel import _page_text
from heinzel.services.core._bounded_process import run_bounded_process
from heinzel.services.core._outside import (
    PinnedHTTP,
    PinnedHTTPS,
    RefusedError,
    Resolve,
    in_own_network,
    is_public,
    resolve,
    special_use,
)
from heinzel.spec._unseen import without_unseen

type State = Literal["up", "down", "closed", "unknown"]
"""It answered; it did not, or only with an error of its own; it does not let hz read it; hz could not find out."""

SECONDS: Final = 20.0
"""How long one look may take, with all its redirects."""
MOST_BYTES: Final = 2 * 1024 * 1024
MOST_REDIRECTS: Final = 5
AGAIN: Final = 3.0
"""After how many seconds hz looks a second time before it says that a page is down."""
SURE: Final = 60.0
"""After how many more it looks a third time: a server that is started anew is away for some seconds, also at night."""
_STEP: Final = 10.0
_CONNECT: Final = 5.0
_ADDRESSES: Final = 4
"""How many addresses of one name hz tries, of both kinds in turn: a site opens in every browser through the next one
when one is dead, or when all of one kind are."""
_KNOWN: Final = "github.com"
"""Where hz itself comes from: if this doesn't answer either, it is not the page that is down."""
_COME_BACK: Final = 3600.0
"""How long hz leaves a page alone that asks for it without saying how long; and the longest for one with an error."""
LONGEST_WAIT: Final = 86_400.0
NO_NAME: Final = "its name is not known any more"
_READING: Final = 10.0
_HEADERS: Final = {
    "User-Agent": "Heinzel/1",
    "Accept": "text/html, application/xhtml+xml, application/xml;q=0.9, text/plain;q=0.8, */*;q=0.1",
    "Accept-Encoding": "identity",
}
_MOVED: Final = frozenset({301, 302, 303, 307, 308})
_CLOSED: Final[dict[int, str]] = {
    401: "it wants a sign-in",
    402: "it wants money",
    403: "it does not let hz read it",
    404: "there is no such page",
    410: "the page was taken away",
    429: "it asks hz to come less often",
    451: "it may not be shown here",
}
_PORTAL: Final = 511
"""What a hotel answers in place of a page until somebody signs in there."""
_NO_WAY: Final = {errno.ENETUNREACH, errno.EHOSTUNREACH, errno.ENETDOWN}
_OK, _TOO_OFTEN, _SERVER_ERROR = 200, 429, 500
_KINDS: Final = {"image": "a picture", "video": "a film", "audio": "a sound", "font": "a font"}
_BAD_CERTIFICATE: Final = {
    9: "it is not valid yet",
    10: "it has run out",
    18: "nobody vouches for it",
    62: "it is for another name",
}
"""By the numbers OpenSSL gives; its own words may hold a name the page chose."""
_ROOTS: Final = "/System/Library/Keychains/SystemRootCertificates.keychain"
_WEB_ROOTS: Final = frozenset(
    {
        "b2fae53e14ccd7ab9212064701ae279c1d8988facb775fa8a008914e663988a8",  # Atos TrustedRoot Root CA ECC TLS 2021
        "81a9088ea59fb364c548a6f85559099b6f0405efbf18e5324ec9f457ba00112f",  # Atos TrustedRoot Root CA RSA TLS 2021
        "b4585f22e4ac756a4e8612a1361c5d9d031a93fd84febb778fa3068b0fc42dc2",  # Certainly Root E1
        "77b82cd8644c4305f7acc5cb156b45675004033d51c60c6202a8e0c33467d3a0",  # Certainly Root R1
        "6b328085625318aa50d173c98d8bda09d57e27413d114cf787a0f5d06c030cf6",  # Certum EC-384 CA
        "b676f2eddae8775cd36cb0f63cd1d4603961f49e6265ba013a2f0307b6d0b804",  # Certum Trusted Network CA 2
        "fe7696573855773e37a95e7ad4d9cc96c30157c15d31765ba9b15704e1ae78fd",  # Certum Trusted Root CA
        "018e13f0772532cf809bd1b17281867283fc48c6e13be9c69812854a490c1b05",  # DigiCert TLS ECC P384 Root G5
        "371a00dc0533b3721a7eeb40e8419e70799d2b0a0f2c1d80693165f7cec4ad75",  # DigiCert TLS RSA4096 Root G5
        "d947432abde7b7fa90fc2e6b59101b1280e0e1c7e4e40fa3c6887fff57a7f4cf",  # GTS Root R1
        "34d8a73ee208d9bcdb0d956520934b4e40e69482596e8b6f73c8426b010a6f48",  # GTS Root R3
        "349dfa4058c5e263123b398ae795573c4e1313c83fe68f93556cd5e8031b3c7d",  # GTS Root R4
        "cbb9c44d84b8043e1050ea31a69f514955d7bfd2e2c6b49301019ad61d9f5058",  # GlobalSign Root E46
        "4fa3126d8d3a11d1c4855a4f807cbad6cf919d3a5a88b03bea2c6372d93c40c9",  # GlobalSign Root R46
        "b085d70b964f191a73e4af0d54ae7a0e07aafdaf9b71dd0862138ab7325a24a2",  # GlobalSign
        "3f99cc474acfce4dfed58794665e478d1547739f2e780f1bb4ca9b133097d401",  # HARICA TLS ECC Root CA 2021
        "d95d0e8eda79525bf9beb11b14d2100d3294985f0c62d9fabd9cd999eccb7b1d",  # HARICA TLS RSA Root CA 2021
        "f015ce3cc239bfef064be9f1d2c417e1a0264a0a94be1f0c8d121864eb6949cc",  # HiPKI Root CA - G1
        "69729b8e15a86efc177a57afb7171dfc64add28c2fca8cf1507e34453ccb1470",  # ISRG Root X2
        "6ab2ab75f51cb4f4f0156203fbf6f646232f514be059f62833308b82b4d72db1",  # SECOM TLS ECC Root CA 2024
        "1435f225c5d252d7a21948cc3ce62aecfa88001e3dd72d1cc3555100eb372f93",  # SECOM TLS RSA Root CA 2024
        "c32ffd9f46f936d16c3673990959434b9ad60aafbb9e7cf33654f144cc1ba143",  # SSL.com TLS ECC Root CA 2022
        "8faf7d2e2cb4709bb8e0b33666bf75a5dd45b5de480f8ea8d4bfe6bebc17f2ed",  # SSL.com TLS RSA Root CA 2022
        "c90f26f0fb1b4018b22227519b5ca2b53e2ca5b3be5cf18efe1bef47380c5383",  # Sectigo Server Root E46
        "7bb647a62aeeac88bf257aa522d01ffea395e0ab45c73f93f65654ec38f25a06",  # Sectigo Server Root R46
        "e74fbda55bd564c473a36b441aa799c8a68e077440e8288b9fa1e50e4bbaca11",  # Security Communication ECC RootCA1
        "242b69742fcb1e5b2abf98898b94572187544e5b4d9911786573621f6a74b82c",  # Telia Root CA v2
        "40f6af0346a99aa1cd1d555a4e9cce62c7f9634603ee406615833dc8c8d00367",  # emSign Root CA - G1
    }
)
"""Who may vouch for sites by Apple's list and by Mozilla's (October 2026), and is missing in a Mac's for programs."""
_CHAIN_CUT: Final = frozenset({20, 21})
"""The server forgot to send who vouches for it. Browsers fetch that themselves, so the page is there for its person."""


@dataclass(frozen=True, slots=True)
class Page:
    """What one look at one page found."""

    address: str
    """As the person approved it, or as the link leads there."""
    state: State
    why: str = ""
    """In hz's words, for a page that did not answer or could not be read."""
    title: str = ""
    text: str = ""
    links: tuple[tuple[str, str], ...] = field(default_factory=tuple[tuple[str, str], ...])
    """The words and the address of each link to its own site; the page's text says `[1]` for the first."""
    whole: str = ""
    """A print of all its words, also of those behind the end of `text`."""
    led_to: str = ""
    """The other site it led to, if it is not at home at its own any more."""
    wait: float = 0.0
    """For how many seconds the site asked hz to stay away."""
    asked: bool = True
    """False when hz did not look, because the site had asked for that."""
    doubt: str = ""
    """Of a page hz could not find out about: why it would be down, if something else answers here (`RunPages`)."""
    others_answer: bool = False
    """Whether something else did, and only its name is in doubt: one that never was known may be mistyped."""


def _more_roots() -> str:
    """The certificates of `_WEB_ROOTS` that macOS holds, as text; empty anywhere else, or when they can't be read."""
    if str(sys.platform) != "darwin":
        return ""
    try:
        return _read_roots()
    except OSError:
        return ""  # the next look tries again


@cache
def _read_roots() -> str:
    """What `_more_roots` says, read once.

    The file is the system's, the same on every Mac and open to all: not the person's keychain, which hz leaves alone.
    Never all of it: there are also some who may vouch for mail or for programs only, and a file doesn't say which.

    Raises:
        OSError: If it could not be read in full.
    """
    command = ["/usr/bin/security", "find-certificate", "-a", "-p", _ROOTS]
    read = run_bounded_process(command, input=None, cwd=Path("/"), env={}, timeout=5.0)
    if read.returncode != 0 or read.truncated:  # None when it took too long
        msg = "macOS did not say who may vouch for sites"
        raise OSError(msg)
    found = re.findall(r"-----BEGIN CERTIFICATE-----[^-]+-----END CERTIFICATE-----", read.stdout)
    return "\n".join(each for each in found if hashlib.sha256(ssl.PEM_cert_to_DER_cert(each)).hexdigest() in _WEB_ROOTS)


def well_known() -> ssl.SSLContext:
    """Whom hz believes about a site: who vouches for it on this computer, and `_WEB_ROOTS`.

    A Mac's own list for programs lacks some that its browser knows, and with them a good part of the web (ADR 0241).
    Only who is believed gets more: what is checked, and that a site must prove its name, stays as Python sets it. macOS
    is not asked to check by itself, for it would fetch what a site forgot to send from wherever the site says.
    """
    context = ssl.create_default_context()
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    if more := _more_roots():
        with suppress(ssl.SSLError):  # then the computer's own list alone counts
            context.load_verify_locations(cadata=more)
    return context


@dataclass(frozen=True, slots=True)
class Net:
    """How hz gets outside; tests put their own there."""

    lookup: Resolve = resolve
    at_home: Callable[[str], bool] = in_own_network
    online: Callable[[], bool] = lambda: is_online()  # noqa: PLW0108 - looked up when it is asked
    reaches: "Callable[[Net], bool]" = lambda net: reaches_out(net)  # noqa: PLW0108
    wait: Callable[[float], None] = time.sleep
    context: Callable[[], ssl.SSLContext] = well_known
    closed: Callable[[str], bool] = special_use
    """The names hz never asks anybody for."""


@dataclass(frozen=True, slots=True)
class Room:
    """How much one look may bring, and how long it may take."""

    most: int = MOST_BYTES
    seconds: float = SECONDS
    cut: bool = True
    """Whether a longer page is read up to there; else it is not read at all, and hz says that it is too large."""
    accept: str = _HEADERS["Accept"]
    agent: str = _HEADERS["User-Agent"]


_PAGE: Final = Room()


@dataclass(frozen=True, slots=True)
class Brought:
    """What came from one address, as it came; or why nothing did."""

    address: str
    """Where it was in the end, after all redirects."""
    why: str = ""
    """In hz's words, as the end of a sentence about the page; empty when it came."""
    media: str = ""
    charset: str = ""
    body: bytes = field(default=b"", repr=False)
    elsewhere: str = ""
    """The address it leads to, where hz did not go on by itself."""
    wait: float = 0.0
    """For how many seconds the site asked hz to stay away; 0 when it did not say."""


class _DownError(Exception):
    """The page did not answer; the text says how, in hz's words."""

    def __init__(self, why: str, *, answered: bool = False, wait: float = 0.0) -> None:
        """`answered`: the site itself said so, so the way there works; `wait`: how long it wants to be left alone."""
        super().__init__(why)
        self.answered, self.wait = answered, wait


class _ClosedError(Exception):
    """The page answers, but hz can't read it; the text says why, in hz's words."""

    def __init__(self, why: str, *, wait: float = 0.0, answered: bool = True, said: bool = True) -> None:
        """`wait`: how long the site wants to be left alone; `answered`: False if it may be another who answers here.

        `said`: False where the site gave no time and `wait` is hz's own.
        """
        super().__init__(why)
        self.wait, self.answered, self.said = wait, answered, said


class _InsideError(_ClosedError):
    """The address leads to this computer or into its own network, and hz asks nothing there."""


class _UnknownError(Exception):
    """hz could not find out how the page is; the text says why."""

    def __init__(self, why: str, *, doubt: str = "") -> None:
        """`doubt`: why the page would be down, if it is not this computer that is cut off."""
        super().__init__(why)
        self.doubt = doubt


@dataclass(frozen=True, slots=True)
class _Answer:
    address: str
    media: str
    charset: str
    body: bytes


class _Clock:
    """One clock for a whole look: when its time is over it shuts the socket hz reads from, whatever still comes."""

    def __init__(self, seconds: float) -> None:
        self.seconds = seconds
        self._until, self._done = time.monotonic() + seconds, threading.Event()
        self._connection: http.client.HTTPConnection | None = None
        self._socket: socket.socket | None = None

    def __enter__(self) -> Self:
        threading.Thread(target=self._watch, name="hz-page-clock", daemon=True).start()
        return self

    def __exit__(self, *_: object) -> None:
        self._done.set()

    @property
    def over(self) -> bool:
        """Whether the time is up."""
        return time.monotonic() >= self._until

    def step(self, most: float) -> float:
        """How long the next step may take.

        Raises:
            TimeoutError: If the time is up.
        """
        if self.over:
            raise TimeoutError
        return min(most, max(0.05, self._until - time.monotonic()))

    def holds(self, connection: http.client.HTTPConnection) -> None:
        """Watch over `connection` from now on, from its handshake to the last byte."""
        self._connection, self._socket = connection, None

    def _watch(self) -> None:
        self._done.wait(self._until - time.monotonic())
        while not self._done.wait(0.05):
            # A finished head takes the socket away from its connection, but the body still comes through it.
            self._socket = getattr(self._connection, "sock", None) or self._socket
            if self._socket is not None:
                with suppress(OSError):  # past the encryption: that one belongs to the thread that reads
                    socket.socket.shutdown(self._socket, socket.SHUT_RDWR)

    def keep(self, opened: socket.socket | None) -> None:
        """Keep hold of the socket itself."""
        self._socket = opened


def is_online() -> bool:
    """Whether this computer has a way out at all; nothing is sent for this."""
    for family, address in ((socket.AF_INET, "192.0.2.1"), (socket.AF_INET6, "2001:db8::1")):
        try:
            with socket.socket(family, socket.SOCK_DGRAM) as probe:
                probe.connect((address, 9))
        except OSError:
            continue
        return True
    return False


def reaches_out(net: Net) -> bool:
    """Whether the place hz itself comes from answers and proves who it is; nothing is asked there.

    The router may still be there when the line is dead, and a hotel answers for everybody until somebody signs in.
    """
    try:
        with _Clock(_STEP) as clock:
            _connected("https", _KNOWN, 443, net, clock).close()
    except (OSError, _ClosedError, _UnknownError):
        return False
    return True


def look(
    address: str, *, site: str | None = None, net: Net | None = None, known: bool = True, told: bool = False
) -> Page:
    """Look at `address`; `site`: only as long as it stays there, for a link.

    It never raises for what a page does: that is its answer. A page that seems down, or whose name nobody knows, is
    looked at three times, unless it asks to be left alone for longer. If nobody proved to be it, hz makes sure that it
    is not this computer that is cut off.

    The third time comes a minute later, and only where something hangs on it: not for a link, for which the run waits,
    nor for the name of a page that is not `known` yet and may be mistyped. Whoever was `told` that it is down hears
    nothing new, so once is enough.
    """
    net = net or Net()
    page, answered = _looked(address, site, net)
    for pause in () if told else (AGAIN,) if site is not None else (AGAIN, SURE):
        if not (page.state == "down" or (page.doubt and (known or pause == AGAIN))) or page.wait > SURE:
            break
        net.wait(max(pause, page.wait))
        page, answered = _looked(address, site, net)
    if answered or (page.state == "unknown" and not page.doubt):
        return page
    if not net.online():
        return Page(address, "unknown", "this computer has no internet connection")
    if net.reaches(net):
        return replace(page, others_answer=bool(page.doubt))
    if page.doubt:
        return page
    why = "nothing outside answers this computer, so the internet may be gone here"
    return Page(address, "unknown", why, doubt=page.why if page.state == "down" else "")


def _looked(address: str, site: str | None, net: Net) -> tuple[Page, bool]:
    """What one try found, and whether it surely was the site itself that answered."""
    try:
        with _Clock(SECONDS) as clock:
            answer = _get(address, site, net, clock)
        return _read(answer, address), True
    except _ClosedError as exc:
        return Page(address, "closed", str(exc), wait=exc.wait), exc.answered
    except _UnknownError as exc:
        return Page(address, "unknown", str(exc), doubt=exc.doubt), False
    except _DownError as exc:
        return Page(address, "down", str(exc), wait=exc.wait), exc.answered


def _get(address: str, site: str | None, net: Net, clock: _Clock) -> _Answer:
    """The page's answer.

    Raises:
        _DownError: If nothing or an error of the server came.
        _ClosedError: If hz does not go there, may not read it, or is only sent on and on.
        _InsideError: If a redirect leads into the own network.
        _UnknownError: If the name could not be looked up, or itself leads into the own network.
    """
    secure = False
    for hop in range(MOST_REDIRECTS + 1):
        scheme = urlsplit(address).scheme
        if secure and scheme == "http":
            msg = "it leads to an address without encryption"
            raise _ClosedError(msg)
        if site is not None and _page_text.host_of(address) != site:
            msg = "it leads to another site"
            raise _ClosedError(msg)
        secure = scheme == "https"
        try:
            status, headers, body = _ask(address, net, clock)
        except _InsideError as exc:
            if hop or special_use(str(urlsplit(address).hostname)):
                raise
            msg = (
                "its name leads into your own network here, and hz looks only on the public internet; before the "
                "sign-in of a hotel that is so for a while"
            )
            raise _UnknownError(msg) from exc
        if status in _MOVED and (there := headers.get("location")):
            address = _moved(address, there, _page_text.plain_address)
            continue
        _refuse(status, headers, sure=secure)
        media, _, more = headers.get("content-type", "").partition(";")
        charset = more.partition("charset=")[2].split(";")[0].strip(" \"'")
        return _Answer(address, media.strip().lower(), charset, body)
    msg = "it leads from one address to the next without an end, as some sites do with whoever keeps no cookies"
    raise _ClosedError(msg)


def bring(
    address: str,
    room: Room,
    plain: Callable[[str], str],
    *,
    stays: Callable[[], bool] = lambda: False,
    net: Net | None = None,
) -> Brought:
    """Whatever stands at `address`, from the same guarded way out as `look`; it never raises for what a site does.

    `plain`: gives an address its one form, or a ValueError where hz does not go. Each redirect passes it again, and
    its name is looked up and checked again. `stays`, asked at each redirect: whether hz goes on only at the same site.
    From HTTPS hz goes on with HTTPS alone, also where the site writes HTTP.
    """
    net, here = net or Net(), address
    try:
        with _Clock(room.seconds) as clock:
            for _ in range(MOST_REDIRECTS + 1):
                status, headers, body = _ask(here, net, clock, room)
                if status not in _MOVED or not (there := headers.get("location")):
                    _refuse(status, headers, sure=here.startswith("https:"))
                    return _brought(here, headers, body)
                there = _moved(here, there, plain)
                if here.startswith("https:") and there.startswith("http:"):
                    there = plain(f"https:{there.removeprefix('http:')}")
                if stays() and _page_text.host_of(there) != _page_text.host_of(here):
                    return Brought(here, "it leads to another site", elsewhere=there)
                here = there
    except _ClosedError as exc:
        return Brought(here, str(exc), wait=exc.wait if exc.said else 0.0)
    except (_UnknownError, _DownError) as exc:
        return Brought(here, str(exc), wait=exc.wait if isinstance(exc, _DownError) else 0.0)
    except ValueError:
        return Brought(here, "it leads to something that is no web page")
    return Brought(here, "it leads from one address to the next without an end")


def _brought(address: str, headers: dict[str, str], body: bytes) -> Brought:
    media, _, more = headers.get("content-type", "").partition(";")
    charset = more.partition("charset=")[2].split(";")[0].strip(" \"'")
    return Brought(address, media=media.strip().lower(), charset=charset, body=body)


def _moved(address: str, there: str, plain: Callable[[str], str]) -> str:
    """Where a redirect leads, in the one form of an address: blanks and umlauts are written there as they come.

    Raises:
        _ClosedError: If that is no address of a web page.
    """
    try:
        raw = there.strip().encode("latin-1", "replace")  # a header has bytes, and Python reads them so
        try:
            return plain(urljoin(address, raw.decode("utf-8")))
        except UnicodeDecodeError:
            return plain(urljoin(address, quote(raw, safe=":/?#[]@!$&'()*+,;=%-._~")))
    except ValueError as exc:
        msg = "it leads to something that is no web page"
        raise _ClosedError(msg) from exc


def _refuse(status: int, headers: dict[str, str], *, sure: bool) -> None:
    """Hold a status to what it means for a page; `sure`: it came with a certificate, so it was the site itself.

    Raises:
        _DownError: If the server has an error of its own.
        _ClosedError: If the page is not shown.
        _UnknownError: If it is not the site that answers.
    """
    if status == _OK:
        return
    if status == _PORTAL:
        msg = "the internet here wants a sign-in first, as in a hotel"
        raise _UnknownError(msg)
    wait = _wait_of(headers.get("retry-after", ""))
    if "cf-mitigated" in headers:
        msg = "it wants everybody to prove that they are a person, and hz is none"
        raise _ClosedError(msg, wait=min(wait, LONGEST_WAIT) if status == _TOO_OFTEN else 0.0)
    if status >= _SERVER_ERROR:
        msg = f"the server answered with an error of its own ({status})"
        raise _DownError(msg, answered=sure, wait=min(wait, _COME_BACK))
    said = wait > 0
    wait = min(wait or _COME_BACK, LONGEST_WAIT) if status == _TOO_OFTEN else 0.0
    raise _ClosedError(_CLOSED.get(status, f"it answered with {status}"), wait=wait, said=said)


def _wait_of(asked: str) -> float:
    """The seconds of `Retry-After`: a number, or the time from when on hz may come again."""
    if asked.strip().isascii() and asked.strip().isdigit():
        return float(asked.strip()[:9])
    try:
        until = parsedate_to_datetime(asked)
    except (ValueError, TypeError):
        return 0.0
    return max(0.0, (until if until.tzinfo else until.replace(tzinfo=UTC)).timestamp() - datetime.now(UTC).timestamp())


def _ask(address: str, net: Net, clock: _Clock, room: Room = _PAGE) -> tuple[int, dict[str, str], bytes]:
    """One GET at a checked address of the page's host: its status, its headers and its body.

    Raises:
        _DownError: If no answer came in time, or none hz can trust.
        _ClosedError: If the address is none on the public internet.
        _UnknownError: If the name could not be looked up.
    """
    parts = urlsplit(address)
    path = (parts.path or "/") + (f"?{parts.query}" if parts.query else "")
    try:
        connection = _connected(parts.scheme, str(parts.hostname), parts.port, net, clock)
        try:
            connection.request("GET", path, headers=_HEADERS | {"Accept": room.accept, "User-Agent": room.agent})
            response = connection.getresponse()
            headers = {name.lower(): value for name, value in response.getheaders()}
            body = _body(response, clock, room) if response.status == _OK else b""
            clock.step(1)  # a socket that was shut looks like the end of a page
            return response.status, headers, _unpacked(body, headers.get("content-encoding", ""), room)
        finally:
            connection.close()
    except (OSError, ValueError, http.client.HTTPException, zlib.error) as exc:
        if isinstance(exc, ssl.SSLCertVerificationError) and exc.verify_code in _CHAIN_CUT:
            msg = "hz can't check its certificate, for it does not say who vouches for it"
            raise _ClosedError(msg, answered=False) from exc
        raise _DownError(_how(exc, clock)) from exc


def _how(exc: Exception, clock: _Clock) -> str:
    """Why no answer came, in hz's words alone."""
    if clock.over:
        return f"it gave no answer within {clock.seconds:.0f} seconds"
    if isinstance(exc, TimeoutError):
        return "it gave no answer in time"
    if isinstance(exc, ssl.SSLCertVerificationError):
        return f"its certificate is not valid: {_BAD_CERTIFICATE.get(exc.verify_code, "hz can't trust it")}"
    if isinstance(exc, OSError) and exc.errno in _NO_WAY:
        return "there is no way to it from here"
    return "the connection was refused" if isinstance(exc, ConnectionRefusedError) else "the connection broke off"


def _connected(scheme: str, host: str, port: int | None, net: Net, clock: _Clock) -> http.client.HTTPConnection:
    """A connection to the first of the host's checked addresses that takes one.

    Raises:
        OSError: If none does; why the first one did not that this computer has a way to.
        _UnknownError: If finding its name took all the time there is.
    """
    port = port or (443 if scheme == "https" else 80)
    failed: OSError | None = None
    late = clock.over
    addresses = _in_turn(_public(host, port, net))[:_ADDRESSES]
    if clock.over and not late:
        msg = "its name could not be found in time"
        raise _UnknownError(msg)
    for address in addresses:
        wait = clock.step(_CONNECT)
        connection = (
            PinnedHTTPS(host, port, address, net.context(), wait)
            if scheme == "https"
            else PinnedHTTP(host, port, address, wait)
        )
        clock.holds(connection)
        try:
            connection.connect()
        except OSError as exc:
            connection.close()
            if isinstance(exc, ssl.SSLCertVerificationError):
                raise
            failed = exc if failed is None or failed.errno in _NO_WAY else failed
            continue
        clock.keep(connection.sock)
        connection.sock.settimeout(clock.step(_STEP))
        return connection
    raise failed or ConnectionRefusedError


def _in_turn(addresses: list[str]) -> list[str]:
    """One of each kind after the other, beginning with the kind the system names first."""
    first, other = (
        [each for each in addresses if (":" in each) is six] for six in (":" in addresses[0], ":" not in addresses[0])
    )
    return [each for pair in zip_longest(first, other) for each in pair if each is not None]


def _public(host: str, port: int, net: Net) -> list[str]:
    """The checked addresses of `host`.

    Raises:
        _InsideError: If the name is none of the public internet, or leads to this computer or its network.
        _UnknownError: If nobody knows the name here now.
    """
    inside = "it is no address on the public internet, and hz looks only there"
    if net.closed(host):
        raise _InsideError(inside)
    try:
        found = net.lookup(host, port)
    except (OSError, UnicodeError) as exc:
        if not net.online():
            msg = "this computer has no internet connection"
            raise _UnknownError(msg) from exc
        msg = "its name could not be found: it may be mistyped, or the internet is gone here"
        raise _UnknownError(msg, doubt=NO_NAME) from exc
    try:
        if not found or not all(is_public(each) for each in found) or any(net.at_home(each) for each in found):
            raise _InsideError(inside)
    except (ValueError, RefusedError) as exc:
        raise _InsideError(inside) from exc
    return list(dict.fromkeys(found))


def _body(response: http.client.HTTPResponse, clock: _Clock, room: Room = _PAGE) -> bytes:
    """The body up to its limit; what comes too slowly is no answer.

    Raises:
        TimeoutError: If the time is over before the page is.
        IncompleteRead: If less came than the server said.
        _ClosedError: If it is longer than hz reads, and half of it is of no use.
    """
    kept = bytearray()
    if not room.cut and (response.length or 0) > room.most:
        _too_large(room)
    while len(kept) < room.most + (not room.cut):
        clock.step(1)
        if not (chunk := response.read1(65536)):
            if response.length:
                raise http.client.IncompleteRead(bytes(kept), response.length)
            break
        kept += chunk
    if len(kept) > room.most and not room.cut:
        _too_large(room)
    return bytes(kept[: room.most])


def _too_large(room: Room) -> NoReturn:
    """Say that it is too large.

    Raises:
        _ClosedError: Always.
    """
    msg = f"it is larger than the {room.most // 1024**2} MB hz takes at once"
    raise _ClosedError(msg)


def _unpacked(body: bytes, packed: str, room: Room = _PAGE) -> bytes:
    """What some servers pack although nobody asked them to, no longer than any other page.

    Raises:
        _ClosedError: If it is packed in a way hz can't open.
        zlib.error: If it is broken.
    """
    packed = packed.strip().lower()
    if not body or packed in {"", "identity"}:
        return body
    if packed not in {"gzip", "x-gzip", "deflate"}:
        msg = "it is packed in a way hz can't open"
        raise _ClosedError(msg)
    most = room.most + (not room.cut)
    try:
        opened = zlib.decompressobj(47).decompress(body, most)
    except zlib.error:
        if packed != "deflate":
            raise
        opened = zlib.decompressobj(-15).decompress(body, most)  # without the head it should have
    if len(opened) > room.most and not room.cut:
        _too_large(room)
    return opened


def _read(answer: _Answer, address: str) -> Page:
    """The words of the page, taken out in a process of its own.

    Raises:
        _ClosedError: If it holds no text, or nobody can read it.
    """
    media = answer.media
    if not (media in {"", "application/json"} or media.startswith("text/") or media.endswith(("html", "xml", "+json"))):
        kind = "a PDF" if media == "application/pdf" else _KINDS.get(media.partition("/")[0], "a file")
        msg = f"it is no page with text but {kind}"
        raise _ClosedError(msg)
    given = {
        "address": answer.address,
        "media": media,
        "charset": answer.charset,
        "page": base64.b64encode(answer.body).decode("ascii"),
    }
    done = run_bounded_process(
        [sys.executable, "-I", "-S", "-B", str(Path(_page_text.__file__))],
        input=json.dumps(given),
        cwd=Path("/"),
        env={"PYTHONIOENCODING": "utf-8", "LANG": "C.UTF-8"},
        timeout=_READING,
    )
    if done.returncode != 0 or done.truncated:
        msg = "hz can't make out its text"
        raise _ClosedError(msg)
    said = cast("dict[str, object]", json.loads(done.stdout))
    links = cast("list[list[str]]", said["links"])
    page = Page(
        address,
        "up",
        title=_plain(str(said["title"])),
        text=_plain(str(said["text"]), lines=True),
        links=tuple((_plain(words), there) for words, there in links),
        whole=str(said["whole"]),
    )
    if not _at_home(answer.address, address):
        page = replace(page, led_to=_page_text.host_of(answer.address), links=())
    if not page.text:  # a title alone would be “nothing is different” for ever
        msg = "it shows no text to somebody who runs none of its programs, and hz runs none"
        raise _ClosedError(msg)
    return page


def _at_home(there: str, address: str) -> bool:
    """Whether `there` is still the site of `address`, or a part of it."""
    site, own = _page_text.host_of(there), _page_text.host_of(address)
    return site == own or site.endswith(f".{own}")


def _plain(text: str, *, lines: bool = False) -> str:
    """The text without what an eye does not see."""
    if lines:
        return "\n".join(filter(None, (_plain(line) for line in text.splitlines())))
    return " ".join(str(without_unseen(clean_text(text))).split())

"""The few requests a sign-in makes: small answers, one deadline, no redirect, and only to where it may go (ADR 0216).

A server names the addresses of its sign-in, and hz asks them from inside the person's network. So such an address must
be https and must not lead to a machine of that network, unless the person's own server stands there: the name is looked
up once, and the very address found is the one hz connects to.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.system.claude._client",
    "heinzel.modules.system.claude._http_client",
]

import http.client
import ipaddress
import json
import socket
import ssl
import urllib.request
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any
from urllib.parse import SplitResult, urlsplit

from heinzel import HeinzelError
from heinzel.modules.system.claude._client import AGENT, CLIENT, PROTOCOL
from heinzel.modules.system.claude._http_client import CONNECT_TIMEOUT, Deadline, line_to

SECONDS = 20.0
LIMIT = 256 * 1024
UNSAFE = "The server names an address for its sign-in that is not safe to use"
_NOWHERE = ("", "", 0)
_OPEN = ipaddress.IPv6Network("2000::/3")
"""Where the addresses of the open internet lie in IPv6; every other range leads somewhere else."""
_FROM_OLD = ipaddress.IPv6Network("64:ff9b::/96")
"""How a network without IPv4 names an IPv4 address, which stands in the last 32 bits (RFC 6052)."""
Resolve = Callable[..., list[tuple[Any, ...]]]


class NotReachedError(HeinzelError):
    """An address could not be asked, or may not be; the message names its host only."""


@dataclass(frozen=True, slots=True)
class Answer:
    """What came back: its status, its headers and its first `LIMIT` bytes."""

    status: int
    headers: Mapping[str, str]
    body: bytes = b""

    @property
    def fine(self) -> bool:
        """Whether it is a yes."""
        return 200 <= self.status < 300  # noqa: PLR2004 - the class of status codes

    def header(self, name: str) -> str:
        """One header, by its name in any case."""
        return next((value for key, value in self.headers.items() if key.lower() == name.lower()), "")


class _Pinned(http.client.HTTPSConnection):
    """An https connection to an address looked up before, that still checks the name of the server."""

    def __init__(self, host: str, port: int, address: str, seconds: float) -> None:
        self._tls = ssl.create_default_context()
        self._tls.minimum_version = ssl.TLSVersion.TLSv1_2
        super().__init__(host, port, timeout=seconds, context=self._tls)
        self._address = address

    def connect(self) -> None:
        raw = socket.create_connection((self._address, self.port), self.timeout)
        self.sock = self._tls.wrap_socket(raw, server_hostname=self.host)


class Ask:
    """Asks for the sign-in of the server at `address`, which the person set up or chose."""

    def __init__(self, address: str, lookup: Resolve = socket.getaddrinfo) -> None:
        """`address` itself may be asked wherever it is; what it names, only on the open internet."""
        try:
            self._own = _place(urlsplit(address))
        except ValueError:
            self._own = _NOWHERE
        self._lookup = lookup

    def hello(self, address: str) -> Answer | None:
        """How the server refuses somebody without a sign-in; None if it can't be asked."""
        said = {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {"protocolVersion": PROTOCOL, "capabilities": {}, "clientInfo": CLIENT},
        }
        headers = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream"}
        try:
            return self._asked("POST", address, json.dumps(said).encode(), headers)
        except NotReachedError:
            return None

    def get(self, address: str) -> Answer | None:
        """A document; None if it can't be had."""
        try:
            return self._asked("GET", address, None, {"Accept": "application/json"})
        except NotReachedError:
            return None

    def post(self, address: str, body: bytes, headers: Mapping[str, str]) -> Answer:
        """The answer to `body`.

        Raises:
            NotReachedError: If nobody answers, or the address is none hz may ask.
        """
        return self._asked("POST", address, body, headers)

    def _asked(self, method: str, address: str, body: bytes | None, headers: Mapping[str, str]) -> Answer:
        try:
            url = urlsplit(address)
            connection, path = self._line(url)
        except ValueError:  # it is no address, or its name is none that can be looked up
            raise NotReachedError(UNSAFE) from None
        deadline = Deadline(SECONDS)
        try:
            connection.connect()
            deadline.watch(connection.sock)
            connection.request(method, path, body, {"User-Agent": AGENT, **headers})
            answer = connection.getresponse()
            said = Answer(answer.status, dict(answer.getheaders()), answer.read(LIMIT))
        except (OSError, http.client.HTTPException, ValueError, AttributeError) as exc:
            msg = f"{url.hostname} gave hz no answer ({type(exc).__name__})"
            raise NotReachedError(msg) from None
        finally:
            deadline.over()
            connection.close()
        if deadline.passed.is_set():
            msg = f"{url.hostname} gave hz no answer in time"
            raise NotReachedError(msg)
        return said

    def _line(self, url: SplitResult) -> tuple[http.client.HTTPConnection, str]:
        """A line to `url`, which is not opened yet.

        Raises:
            NotReachedError: If it is no address hz may ask.
            ValueError: If it is no address at all.
        """
        scheme, host, port = place = _place(url)
        if not host or url.username or url.password or (scheme != "https" and place != self._own):
            raise NotReachedError(UNSAFE)
        proxied = bool(urllib.request.getproxies().get(scheme)) and not urllib.request.proxy_bypass(host)
        address = "" if place == self._own else self._public(host, port, proxied=proxied)
        if place == self._own or proxied:
            line = line_to(url.geturl(), CONNECT_TIMEOUT)
            return line.connection, line.path
        path = (url.path or "/") + (f"?{url.query}" if url.query else "")
        return _Pinned(host, port, address, CONNECT_TIMEOUT), path

    def _public(self, host: str, port: int, *, proxied: bool) -> str:
        """The address of `host` to connect to; empty where only the proxy can look the name up.

        Raises:
            NotReachedError: If it has none, or any of its addresses is not on the open internet.
        """
        try:
            found = [str(row[4][0]) for row in self._lookup(host, port, type=socket.SOCK_STREAM)]
        except OSError:
            found = []
        if not found and proxied and "." in host:
            return ""
        if not found or not all(_is_public(each) for each in found):
            msg = f"{host} is not on the open internet, so hz doesn't sign in there"
            raise NotReachedError(msg)
        return found[0]


def _place(url: SplitResult) -> tuple[str, str, int]:
    return url.scheme, (url.hostname or "").lower(), url.port or (443 if url.scheme == "https" else 80)


def _is_public(address: str) -> bool:
    try:
        ip = ipaddress.ip_address(address.partition("%")[0])
    except ValueError:
        return False
    if isinstance(ip, ipaddress.IPv6Address):
        if ip in _FROM_OLD:
            ip = ipaddress.IPv4Address(int(ip) & 0xFFFFFFFF)
        elif ip not in _OPEN or not (ip.sixtofour or ip).is_global:
            return False
    return ip.is_global and not ip.is_multicast


__all__ = ["Answer", "Ask", "NotReachedError"]

"""How a workspace asks another one: straight, on the private network, and only where the person said (ADR 0219).

The address is `https` with a name, or this very computer. The name is looked up for each call, every address behind it
must be a private one (Tailscale's among them), and the call goes to the address that was checked, not to the name
again. There is no redirect and no proxy. Whoever answers must sign the answer, so nobody can answer for a workspace
that is off.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._between_keys",
    "heinzel.modules.heinzel._between_models",
]

import contextlib
import http.client
import io
import re
import socket
import ssl
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from ipaddress import IPv4Address, IPv6Address, ip_address, ip_network
from typing import Any, Final, Protocol, cast, override

from heinzel import HeinzelError
from heinzel.modules.heinzel._between_keys import PREFIX
from heinzel.modules.heinzel._between_models import MOST_ANSWER

TIMEOUT: Final = 10.0
CONNECTS: Final = 3.0
"""How long a workspace may take to pick up: a Mac that sleeps never does, and a chat waits for this."""
WHOLE: Final = 30.0
"""How long an answer may take from its first to its last byte."""
LOOKS: Final = 0.5
"""Seconds between two looks whether the answer is still wanted, also while not one byte comes."""
_PART: Final = 64 * 1024
_ADDRESS: Final = re.compile(r"^(https?)://(\[::1\]|[A-Za-z0-9.-]{1,253})(?::([1-9][0-9]{0,4}))?$")
_HERE: Final = frozenset({"127.0.0.1", "localhost", "[::1]"})
_PRIVATE: Final = tuple(
    map(
        ip_network,
        # The home network, Tailscale's own addresses, and the same two in IPv6.
        ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "100.64.0.0/10", "fc00::/7"),
    )
)
_HTTPS: Final = 443
_MOST_PORT: Final = 65_535
NOT_PRIVATE: Final = "This address leads to the public internet. hz connects workspaces only over your private network"
NO_ADDRESS: Final = "This is no address of a workspace"


class NotThereError(Exception):
    """Nobody answered, or nobody who could sign: the same as a workspace that is off."""


@dataclass(frozen=True, slots=True)
class Place:
    """Where a workspace is reached."""

    host: str
    port: int
    secure: bool

    @property
    def here(self) -> bool:
        """Whether that is this very computer."""
        return self.host in _HERE

    @property
    def named(self) -> str:
        """The host as a request names it."""
        return self.host if self.secure and self.port == _HTTPS else f"{self.host}:{self.port}"


@dataclass(frozen=True, slots=True)
class Answered:
    """An answer as it came; who gave it is for the caller to check."""

    status: int
    signature: str
    body: bytes


@dataclass(frozen=True, slots=True)
class Opened:
    """An answer that comes bit by bit; who gives it is for the caller to check, part by part."""

    status: int
    signature: str
    read: Callable[[int], bytes]
    """Exactly so many bytes, within `WHOLE` seconds."""
    rest: Callable[[int], bytes]
    """All that still comes, at most so many bytes, within the same time."""
    close: Callable[[], None]


class Opener(Protocol):
    """What opens an answer that comes bit by bit."""

    def open(
        self,
        address: str,
        door: str,
        headers: Mapping[str, str],
        body: bytes,
        wanted: Callable[[], bool] = lambda: True,
    ) -> Opened:
        """Send one signed request to a door and bring back the beginning of its answer.

        `wanted`: looked at while it is read; what nobody wants any more is over, however slowly it comes.

        Raises:
            NotThereError: If nobody answers.
        """
        ...


class Carrier(Protocol):
    """What takes a request to another workspace. The seam for a second way, such as a private repository."""

    def ask(self, address: str, door: str, headers: Mapping[str, str], body: bytes) -> Answered:
        """Send one signed request to a door and bring back the answer.

        Raises:
            NotThereError: If nobody answers.
        """
        ...


def place(address: str) -> Place:
    """The address in its parts.

    Raises:
        HeinzelError: If it is no `https` name and not this computer.
    """
    found = _ADDRESS.fullmatch(address)
    if found is None or int(found[3] or _HTTPS) > _MOST_PORT:
        raise HeinzelError(NO_ADDRESS)
    host, secure = found[2].lower(), found[1] == "https"
    if host in _HERE:
        if secure or found[3] is None:
            raise HeinzelError(NO_ADDRESS)
        return Place(host, int(found[3]), secure=False)
    if not secure:
        msg = "Another computer is asked only over https"
        raise HeinzelError(msg)
    return Place(host, int(found[3] or _HTTPS), secure=True)


def private(address: IPv4Address | IPv6Address) -> bool:
    """Whether this is an address of a private network."""
    if isinstance(address, IPv6Address) and address.ipv4_mapped is not None:
        address = address.ipv4_mapped
    return any(address in network for network in _PRIVATE if network.version == address.version)


type Lookup = Callable[[str, int], list[str]]


def look_up(host: str, port: int) -> list[str]:
    """Every address behind a name."""
    return [str(each[4][0]) for each in socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)]


def checked(where: Place, lookup: Lookup = look_up) -> str:
    """The one address to call: every address behind the name has to be private.

    Raises:
        NotThereError: If the name leads nowhere now.
        HeinzelError: If it leads out of the private network.
    """
    if where.here:
        return "::1" if where.host == "[::1]" else "127.0.0.1"
    try:
        found = [each.partition("%")[0] for each in lookup(where.host, where.port)]
    except OSError as exc:
        raise NotThereError from exc
    if not found:
        raise NotThereError
    if not all(private(ip_address(each)) for each in found):
        raise HeinzelError(NOT_PRIVATE)
    return found[0]


class _Timed(io.RawIOBase):
    """What comes from a connection, up to a moment and as long as it is wanted.

    The time limit of a socket begins anew with each byte, so whoever sends one now and then could hold a thread here
    for as long as they like, also in the first lines of an answer.
    """

    def __init__(self, sock: socket.socket, wanted: Callable[[], bool]) -> None:
        super().__init__()
        self._sock, self._wanted = sock, wanted
        self._kept = sock.makefile("rb", buffering=0)  # the socket stays open until this is closed
        self._until = self._looked = 0.0
        self.anew()

    def anew(self) -> None:
        """Begin the time for the next piece."""
        self._until = time.monotonic() + WHOLE

    @override
    def readable(self) -> bool:
        return True

    @override
    def readinto(self, buffer: Any, /) -> int:
        silent = time.monotonic() + TIMEOUT
        while True:
            now = time.monotonic()
            if now > min(self._until, silent):
                raise TimeoutError
            if now - self._looked >= LOOKS:
                self._looked = now
                if not self._wanted():
                    raise TimeoutError
            self._sock.settimeout(LOOKS)
            with contextlib.suppress(TimeoutError):
                return self._sock.recv_into(buffer)

    @override
    def close(self) -> None:
        if not self.closed:
            self._kept.close()
        super().close()


class _Source:
    """What `http.client` takes for a socket: it only wants a file to read from."""

    def __init__(self, timed: _Timed) -> None:
        self._timed = timed

    def makefile(self, *_: object, **__: object) -> io.BufferedReader:
        return io.BufferedReader(self._timed)


class _Plain(http.client.HTTPConnection):
    """A connection to an address that was checked, whatever its name leads to by now."""

    def __init__(self, where: Place, address: str) -> None:
        super().__init__(where.host, where.port, timeout=TIMEOUT)
        self._address = (address, where.port)

    @override
    def connect(self) -> None:
        self.sock = socket.create_connection(self._address, CONNECTS)
        self.sock.settimeout(TIMEOUT)


class _Secure(_Plain):
    """The same with the certificate of the name."""

    @override
    def connect(self) -> None:
        super().connect()
        context = ssl.create_default_context()
        context.minimum_version = ssl.TLSVersion.TLSv1_2
        self.sock = context.wrap_socket(self.sock, server_hostname=self.host)


def _all_of(answer: http.client.HTTPResponse) -> bytes:
    """The whole answer.

    Raises:
        NotThereError: If it is larger than an answer may be, or never ends.
    """
    told, until = bytearray(), time.monotonic() + WHOLE
    while part := answer.read1(_PART):
        told += part
        if len(told) > MOST_ANSWER or time.monotonic() > until:
            raise NotThereError
    return bytes(told)


class Direct:
    """The carrier over the private network."""

    def __init__(self, lookup: Lookup = look_up) -> None:
        """`lookup`: how a name becomes addresses."""
        self._lookup = lookup

    def _call(
        self, address: str, door: str, headers: Mapping[str, str], body: bytes, wanted: Callable[[], bool]
    ) -> tuple[http.client.HTTPConnection, http.client.HTTPResponse, _Timed]:
        """Send it, and read the first lines of the answer.

        Raises:
            NotThereError: If nobody answers in time.
        """
        where = place(address)
        call = (_Secure if where.secure else _Plain)(where, checked(where, self._lookup))
        try:
            call.request(
                "POST", PREFIX + door, body, {**headers, "Host": where.named, "Content-Type": "application/json"}
            )
            timed = _Timed(call.sock, wanted)
            answer = http.client.HTTPResponse(cast("socket.socket", _Source(timed)), method="POST")
            try:
                answer.begin()
            except BaseException:
                answer.close()
                raise
        except (OSError, http.client.HTTPException) as exc:
            call.close()
            raise NotThereError from exc
        return call, answer, timed

    def ask(self, address: str, door: str, headers: Mapping[str, str], body: bytes) -> Answered:
        """Send one signed request to a door and bring back the answer.

        Raises:
            NotThereError: If nobody answers, or with more than an answer may have.
        """
        call, answer, _ = self._call(address, door, headers, body, lambda: True)
        try:
            with contextlib.closing(answer):
                told = _all_of(answer)
                signature = answer.getheader("Heinzel-Signature") or ""
        except (OSError, http.client.HTTPException) as exc:
            raise NotThereError from exc
        finally:
            call.close()
        return Answered(answer.status, signature, told)

    def open(
        self,
        address: str,
        door: str,
        headers: Mapping[str, str],
        body: bytes,
        wanted: Callable[[], bool] = lambda: True,
    ) -> Opened:
        """Send one signed request to a door and bring back the beginning of its answer.

        Raises:
            NotThereError: If nobody answers.
        """
        call, answer, timed = self._call(address, door, headers, body, wanted)

        def rest(most: int) -> bytes:
            timed.anew()
            try:
                return answer.read(most)
            except (OSError, ValueError, http.client.HTTPException) as exc:
                raise NotThereError from exc

        def read(size: int) -> bytes:
            told = rest(size)
            if len(told) != size:
                raise NotThereError
            return told

        def close() -> None:
            answer.close()
            call.close()

        return Opened(answer.status, answer.getheader("Heinzel-Signature") or "", read, rest, close)

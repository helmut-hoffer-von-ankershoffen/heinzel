"""The only way out of a session: a proxy on the loopback that knows the hosts a person allowed (ADR 0192, 4).

The system's sandbox filters by address and port, never by name. So the session may reach one port, this one, and here
a connection goes on only to a listed host, on port 443, and only when the TLS client then asks for that same host: a
server that serves many customers would otherwise pass it on to somebody else's.
"""

__lazy_modules__ = ["heinzel.modules.work._names"]

import contextlib
import errno
import ipaddress
import re
import socket
import threading
import time
from collections.abc import Callable, Iterable

from heinzel import HeinzelError
from heinzel.modules.work._names import HANDSHAKE, RECORD, missing, server_name, wants_another

HTTPS = 443
PATIENCE = 20.0
"""Seconds a client has for its whole request, then for its whole first message, and a server to answer."""
LONGEST_REQUEST = 8 * 1024
LONGEST_RECORD = 5 + 18 * 1024
"""The longest that TLS allows, with its header."""
MOST_CONNECTIONS = 128
"""How many are open at once. When it is one too many, the oldest that has not named its server yet has to go: so
clients that only hold on to a connection keep nobody out."""
ROOM = 1.0
"""Seconds until the connection that has to go is gone."""
TRIES = 20
INTERNET = ipaddress.ip_network("2000::/3")
"""Where all of the internet's IPv6 addresses are. Python calls some others global as well."""
TRANSLATED = ipaddress.ip_network("64:ff9b::/96")
"""Addresses by which a network without IPv4 reaches it: the last four bytes are the real address (RFC 6052)."""
REMEMBERED = 100
METHODS = frozenset({"CONNECT", "GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS", "TRACE"})
PLACE = re.compile(r"[a-zA-Z0-9._-]{1,253}(:[0-9]{1,5})?|\[[0-9a-fA-F:.]{2,45}\](:[0-9]{1,5})?")
"""A host as it may be shown, with its port."""

Dial = Callable[[str], socket.socket]


def dial(host: str) -> socket.socket:
    """Connect to a listed host, at an address of the internet: a name may also lead to this Mac or into its network.

    Raises:
        OSError: If no such address answers.
    """
    for *_, place in socket.getaddrinfo(host, HTTPS, type=socket.SOCK_STREAM):
        address = ipaddress.ip_address(str(place[0]).partition("%")[0])
        behind = ipaddress.IPv4Address(address.packed[-4:]) if address in TRANSLATED else address
        reachable = behind.version == 4 or behind in INTERNET  # noqa: PLR2004 - IPv4
        if not (reachable and address.is_global and behind.is_global) or behind.is_multicast:
            continue
        with contextlib.suppress(OSError):
            return socket.create_connection((str(address), HTTPS), timeout=PATIENCE)
    raise OSError(errno.EHOSTUNREACH, "no address of it can be used")


class Gate:
    """A proxy for one session. It speaks `CONNECT` only and opens no other port."""

    def __init__(self, hosts: Iterable[str], dial_: Dial = dial) -> None:
        """Listen on both loopback addresses at one port.

        Raises:
            HeinzelError: If no port is free on both.
        """
        self._hosts = frozenset(hosts)
        self._dial = dial_
        self._lock = threading.Lock()
        self._open: set[socket.socket] = set()
        self._opening: dict[socket.socket, None] = {}
        self._closed = False
        self._slots = threading.BoundedSemaphore(MOST_CONNECTIONS)
        self._refused: dict[str, None] = {}
        self._listeners = _listeners()
        self.port: int = self._listeners[0].getsockname()[1]
        for listener in self._listeners:
            threading.Thread(target=self._listen, args=(listener,), daemon=True).start()

    @property
    def refused(self) -> tuple[str, ...]:
        """The hosts it was asked for and did not let through, each once: what a person may be asked about."""
        with self._lock:
            return tuple(self._refused)

    def close(self) -> None:
        """Stop listening and end every connection."""
        with self._lock:
            self._closed = True
            for one in self._open:
                _wake(one)
        for listener in self._listeners:
            _end(listener)

    def _listen(self, listener: socket.socket) -> None:
        while True:
            try:
                client, _ = listener.accept()
            except OSError:
                if self._closed:
                    return
                time.sleep(0.05)  # out of descriptors, say: that passes
                continue
            if not self._room():
                client.close()
                continue
            self._waits_for(client)
            threading.Thread(target=self._serve, args=(client,), daemon=True).start()

    def _room(self) -> bool:
        """Take a place for one more connection, if need be from the oldest client that has not named its server."""
        if self._slots.acquire(blocking=False):
            return True
        with self._lock:
            oldest = next(iter(self._opening), None)
            if oldest is None:
                return False
            del self._opening[oldest]
            _wake(oldest)
        return self._slots.acquire(timeout=ROOM)

    def _waits_for(self, client: socket.socket) -> None:
        """From now on hz waits for this client, so another may take its place."""
        with self._lock:
            self._opening[client] = None

    def _stays(self, client: socket.socket) -> None:
        """It has said what hz waited for: from now on nobody takes its place.

        Raises:
            ConnectionError: If somebody did.
        """
        with self._lock:
            if client not in self._opening:
                raise ConnectionError
            del self._opening[client]

    def _serve(self, client: socket.socket) -> None:
        kept = [client]
        try:
            if self._keep(client):
                self._connect(client, kept)
        except OSError:
            pass  # the client or the server went away: closing both is all there is to do
        finally:
            for one in kept:
                _end(one)
            with self._lock:
                self._open.difference_update(kept)
                self._opening.pop(client, None)
            self._slots.release()

    def _keep(self, one: socket.socket) -> bool:
        with self._lock:
            self._open.add(one)
            return not self._closed

    def _note(self, asked: str) -> None:
        with self._lock:
            if len(self._refused) < REMEMBERED:
                self._refused[asked] = None

    def _connect(self, client: socket.socket, kept: list[socket.socket]) -> None:
        head, until = b"", time.monotonic() + PATIENCE
        while b"\r\n\r\n" not in head:
            head += _more(client, 4096, len(head), LONGEST_REQUEST, until)
        self._stays(client)
        request, _, rest = head.partition(b"\r\n\r\n")
        words = request.split(b"\r\n")[0].decode("latin-1").split(" ")
        if len(words) != 3 or words[0] != "CONNECT":  # noqa: PLR2004 - method, target, version
            self._note(f"{words[0] if words[0] in METHODS else 'an odd request'} {_place((*words, '')[1])}".strip())
            _answer(client, "405 Only CONNECT")
            return
        host, _, port = words[1].lower().rpartition(":")
        if port != str(HTTPS) or host not in self._hosts:
            self._note(_place(words[1]) or "an odd address")
            _answer(client, "403 Not on the list")
            return
        try:
            server = self._dial(host)
        except OSError:
            _answer(client, "502 No answer")
            return
        kept.append(server)
        if not self._keep(server):
            return
        self._waits_for(client)
        client.sendall(b"HTTP/1.1 200 Connected\r\n\r\n")
        hello, rest = _record(client, rest)
        self._stays(client)
        if self._means(hello, host):
            server.sendall(hello)
            self._pass_on(client, server, host, rest)

    def _means(self, hello: bytes, host: str) -> bool:
        """Whether the client asks the server for this very host."""
        name = server_name(hello)
        if name != host:
            self._note(f"{_place(name) or 'an unnamed server'} behind {host}")
        return name == host

    def _pass_on(self, client: socket.socket, server: socket.socket, host: str, rest: bytes) -> None:
        """Let both talk, once the server took the name: it may ask for a second first message, and take that one's."""
        answer, _ = _record(server)
        client.sendall(answer)
        server.settimeout(None)
        back = threading.Thread(target=_pour, args=(server, client), daemon=True)
        back.start()
        again = wants_another(answer)
        while again:
            record, rest = _record(client, rest)
            again = record[0] != HANDSHAKE  # what it sent before it heard the answer
            if not again and not self._means(record, host):
                return
            server.sendall(record)
        server.sendall(rest)
        client.settimeout(None)
        _pour(client, server)
        back.join()


def _place(asked: str) -> str:
    """The host of an address, and its port. The rest may hold a password or a token, and this is shown to a person."""
    host = re.split(r"[/?#]", asked.partition("://")[2] or asked, maxsplit=1)[0].rpartition("@")[2]
    return host if PLACE.fullmatch(host) else ""


def _record(source: socket.socket, have: bytes = b"") -> tuple[bytes, bytes]:
    """The first TLS record of what comes, whole, and what came behind it. `have` is there already."""
    until = time.monotonic() + PATIENCE
    while (left := missing(have)) > 0:
        have += _more(source, left, len(have), LONGEST_RECORD, until)
    size = RECORD + int.from_bytes(have[3:RECORD])
    return have[:size], have[size:]


def _more(source: socket.socket, size: int, have: int, longest: int, until: float) -> bytes:
    """The next bytes of a message, of which `have` are there already.

    Raises:
        ConnectionError: If it ends early or is too long.
        TimeoutError: If it is not complete in time, however steadily it comes.
    """
    left = until - time.monotonic()
    if left <= 0:
        raise TimeoutError
    source.settimeout(left)
    more = source.recv(size)
    if not more or have + len(more) > longest:
        raise ConnectionError
    return more


def _answer(client: socket.socket, status: str) -> None:
    client.sendall(f"HTTP/1.1 {status}\r\nContent-Length: 0\r\nConnection: close\r\n\r\n".encode())


def _pour(source: socket.socket, target: socket.socket) -> None:
    """Pass on what comes until it ends, then say so to the other side."""
    with contextlib.suppress(OSError):
        while data := source.recv(64 * 1024):
            target.sendall(data)
    with contextlib.suppress(OSError):
        target.shutdown(socket.SHUT_WR)


def _wake(one: socket.socket) -> None:
    """End a connection that a thread may wait for, and leave it to that thread to close it.

    macOS wakes nobody who waits for a socket that somebody else closes meanwhile.
    """
    with contextlib.suppress(OSError):
        one.shutdown(socket.SHUT_RDWR)


def _end(one: socket.socket) -> None:
    _wake(one)
    one.close()


def _listeners() -> list[socket.socket]:
    """One port on 127.0.0.1 and ::1: the sandbox can't tell the two apart, so neither may be somebody else's.

    Raises:
        HeinzelError: If there is none.
    """
    for _ in range(TRIES):
        first = socket.create_server(("127.0.0.1", 0))
        try:
            return [first, socket.create_server(("::1", first.getsockname()[1]), family=socket.AF_INET6)]
        except OSError as exc:
            if exc.errno == errno.EADDRNOTAVAIL:  # this Mac has no ::1, so nobody listens there
                return [first]
            first.close()
    msg = "No work session: no port is free on this Mac for its network gate."
    raise HeinzelError(msg)

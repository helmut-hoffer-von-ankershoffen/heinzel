"""The only way out of a session: a proxy on the loopback that knows the hosts a person allowed (ADR 0192, 4).

The system's sandbox filters by address and port, never by name. So the session may reach one port, this one, and here
a connection goes on only to a listed host, on port 443, and only when the TLS client then asks for that same host: a
server that serves many customers would otherwise pass it on to somebody else's.
"""

__lazy_modules__ = ["heinzel.modules.work._names"]

import contextlib
import errno
import ipaddress
import socket
import threading
import time
from collections.abc import Callable, Iterable

from heinzel import HeinzelError
from heinzel.modules.work._names import missing, server_name

HTTPS = 443
PATIENCE = 20.0
"""Seconds a client has for its request and first message, and a server to answer the connection."""
LONGEST_REQUEST = 8 * 1024
LONGEST_HELLO = 5 + 16 * 1024
MOST_CONNECTIONS = 128
TRIES = 20
TRANSLATED = ipaddress.ip_network("64:ff9b::/96")
"""Addresses by which a network without IPv4 reaches it: the last four bytes are the real address (RFC 6052)."""
REMEMBERED = 100

Dial = Callable[[str], socket.socket]


def dial(host: str) -> socket.socket:
    """Connect to a listed host, at an address of the internet: a name may also lead to this Mac or into its network.

    Raises:
        OSError: If no such address answers.
    """
    for *_, place in socket.getaddrinfo(host, HTTPS, type=socket.SOCK_STREAM):
        address = ipaddress.ip_address(str(place[0]).partition("%")[0])
        address = getattr(address, "ipv4_mapped", None) or address
        behind = ipaddress.IPv4Address(address.packed[-4:]) if address in TRANSLATED else address
        if not (address.is_global and behind.is_global) or behind.is_multicast:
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
            sockets = [*self._listeners, *self._open]
        for one in sockets:
            _end(one)

    def _listen(self, listener: socket.socket) -> None:
        while True:
            try:
                client, _ = listener.accept()
            except OSError:
                if self._closed:
                    return
                time.sleep(0.05)  # out of descriptors, say: that passes
                continue
            if not self._slots.acquire(blocking=False):
                client.close()
                continue
            threading.Thread(target=self._serve, args=(client,), daemon=True).start()

    def _serve(self, client: socket.socket) -> None:
        kept = [client]
        try:
            if self._keep(client):
                client.settimeout(PATIENCE)
                self._connect(client, kept)
        except OSError:
            pass  # the client or the server went away: closing both is all there is to do
        finally:
            for one in kept:
                _end(one)
            with self._lock:
                self._open.difference_update(kept)
            self._slots.release()

    def _keep(self, one: socket.socket) -> bool:
        with self._lock:
            self._open.add(one)
            return not self._closed

    def _note(self, asked: str) -> None:
        with self._lock:
            if len(self._refused) < REMEMBERED:
                self._refused["".join(sign for sign in asked if sign.isprintable())[:300]] = None

    def _connect(self, client: socket.socket, kept: list[socket.socket]) -> None:
        head = b""
        while b"\r\n\r\n" not in head:
            head += _more(client, 4096, head, LONGEST_REQUEST)
        request, _, rest = head.partition(b"\r\n\r\n")
        words = request.split(b"\r\n")[0].decode("latin-1").split(" ")
        if len(words) != 3 or words[0] != "CONNECT":  # noqa: PLR2004 - method, target, version
            self._note(" ".join(words[:2]))
            _answer(client, "405 Only CONNECT")
            return
        host, _, port = words[1].lower().rpartition(":")
        if port != str(HTTPS) or host not in self._hosts:
            self._note(words[1])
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
        client.sendall(b"HTTP/1.1 200 Connected\r\n\r\n")
        while (left := missing(rest)) > 0:
            rest += _more(client, left, rest, LONGEST_HELLO)
        name = server_name(rest)
        if name != host:
            self._note(f"{name or 'an unnamed server'} behind {host}")
            return
        server.sendall(rest)
        client.settimeout(None)
        server.settimeout(None)
        back = threading.Thread(target=_pour, args=(server, client), daemon=True)
        back.start()
        _pour(client, server)
        back.join()


def _more(source: socket.socket, size: int, have: bytes, longest: int) -> bytes:
    """The next bytes of a message.

    Raises:
        ConnectionError: If it ends early or is too long.
    """
    more = source.recv(size)
    if not more or len(have) + len(more) > longest:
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


def _end(one: socket.socket) -> None:
    with contextlib.suppress(OSError):
        one.shutdown(socket.SHUT_RDWR)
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

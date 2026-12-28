"""hz's one way to an address outside that somebody named: only what is public, and only as it was checked.

Every address a name resolves to must be a global one, and hz connects to the very address it checked, so a name can't
lead to this computer, the home network or a cloud's own service (ADR 0140, 0204). The certificate is still verified for
the name.

A file of its own, which no published hz has loaded (ADR 0180).
"""

import http.client
import ipaddress
import socket
import ssl
from collections.abc import Callable
from typing import Final

type Resolve = Callable[[str, int], list[str]]

_SPECIAL_USE: Final = ("example", "test", "invalid", "localhost", "local", "internal", "home.arpa")
"""Names that are never a public site (RFC 2606, 6761, 6762, 8375): no request leaves for them at all."""
_EXAMPLE_DOMAINS: Final = ("example.com", "example.net", "example.org")
_NAT64: Final = ipaddress.ip_network("64:ff9b::/96")
"""Behind these a gateway reaches the IPv4 address in the last four bytes, whichever that is."""
_WORLD: Final = ipaddress.ip_network("2000::/3")
"""The only IPv6 addresses the world gives out; old forms that wrap or stand for an inner one lie outside."""


class RefusedError(Exception):
    """An address hz does not go to."""


def resolve(host: str, port: int) -> list[str]:
    """The addresses of `host`, as the system resolves them."""
    return [str(info[4][0]) for info in socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)]


def special_use(host: str) -> bool:
    """Whether `host` is a documentation, test or local-only name rather than a public site."""
    name = host.lower().rstrip(".")
    return any(name == suffix or name.endswith(f".{suffix}") for suffix in (*_SPECIAL_USE, *_EXAMPLE_DOMAINS))


def never_public(host: str) -> bool:
    """Whether `host` is no name of the internet at all; the example sites are there, and anybody may read them."""
    name = host.lower().rstrip(".")
    return any(name == suffix or name.endswith(f".{suffix}") for suffix in _SPECIAL_USE)


def is_public(address: str) -> bool:
    """Whether `address` is a global one, also what it stands for when it only wraps another."""
    ip = ipaddress.ip_address(address.split("%", 1)[0])
    if isinstance(ip, ipaddress.IPv6Address):
        inside = ip.ipv4_mapped or ip.sixtofour or (ip.teredo[1] if ip.teredo else None)
        if ip in _NAT64:
            inside = ipaddress.IPv4Address(ip.packed[-4:])
        if inside is not None:
            return inside.is_global and not inside.is_multicast
        if ip not in _WORLD:
            return False
    return ip.is_global and not ip.is_multicast


def public_address(host: str, port: int, lookup: Resolve = resolve) -> str:
    """One address of `host` to connect to, once every address it resolves to is public.

    Raises:
        RefusedError: If it resolves to nothing, or to any loopback, private, link-local or other non-global address.
    """
    try:
        addresses = lookup(host, port)
    except (OSError, UnicodeError) as error:
        raise RefusedError(host) from error
    if not addresses or not all(is_public(address) for address in addresses):
        raise RefusedError(host)
    return addresses[0]


def in_own_network(address: str) -> bool:
    """Whether `address` is this computer's own or, with IPv6, of a neighbour: a global address may stand at home.

    Nothing is sent for this: the system only says from which address it would send.
    """
    ip = ipaddress.ip_address(address.split("%", 1)[0])
    family = socket.AF_INET if ip.version == 4 else socket.AF_INET6  # noqa: PLR2004 - IPv4 and IPv6
    try:
        with socket.socket(family, socket.SOCK_DGRAM) as probe:
            probe.connect((str(ip), 9))
            own = ipaddress.ip_address(str(probe.getsockname()[0]).split("%", 1)[0])
    except OSError:
        return False
    if own == ip:
        return True
    return ip.version != 4 and ip in ipaddress.ip_network(f"{own}/64", strict=False)  # noqa: PLR2004


class PinnedHTTPS(http.client.HTTPSConnection):
    """HTTPS to an address checked beforehand, verifying the certificate for the host's name."""

    def __init__(self, host: str, port: int, address: str, context: ssl.SSLContext, wait: float) -> None:
        """`address`: where to connect, `wait`: how many seconds each step may take."""
        super().__init__(host, port, timeout=wait, context=context)
        self._address = address
        self._tls = context

    def connect(self) -> None:
        """Connect to the checked address; `sock` is there before the handshake, so that a clock can end that too."""
        raw = socket.create_connection((self._address, self.port), self.timeout)
        self.sock = tls = self._tls.wrap_socket(raw, server_hostname=self.host, do_handshake_on_connect=False)
        tls.do_handshake()


class PinnedHTTP(http.client.HTTPConnection):
    """Plain HTTP to an address checked beforehand."""

    def __init__(self, host: str, port: int, address: str, wait: float) -> None:
        """`address`: where to connect, `wait`: how many seconds each step may take."""
        super().__init__(host, port, timeout=wait)
        self._address = address

    def connect(self) -> None:
        """Connect to the checked address."""
        self.sock = socket.create_connection((self._address, self.port), self.timeout)

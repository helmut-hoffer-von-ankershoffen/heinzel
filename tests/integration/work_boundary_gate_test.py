"""The gate, a session's only way out: listed hosts, port 443, and a TLS client that asks for that very host."""

import contextlib
import socket
import threading
from collections.abc import Iterator

import pytest

from heinzel import HeinzelError
from heinzel.modules.work import _adapter_gate as gating
from heinzel.modules.work._adapter_gate import Gate, dial
from heinzel.testing import process_hang
from tests.unit.modules.work.names_test import hello, message, named

pytestmark = pytest.mark.integration

LISTED = "api.example.com"


class Servers:
    """Stands in for the internet: each connection is a pair of sockets, whose far end the test holds."""

    def __init__(self) -> None:
        self.asked: list[str] = []
        self.far: list[socket.socket] = []
        self.answers = True

    def __call__(self, host: str) -> socket.socket:
        self.asked.append(host)
        if not self.answers:
            raise ConnectionRefusedError
        near, far = socket.socketpair()
        far.settimeout(process_hang())
        self.far.append(far)
        return near


@pytest.fixture
def servers() -> Iterator[Servers]:
    made = Servers()
    yield made
    for far in made.far:
        far.close()


@pytest.fixture
def gate(servers: Servers) -> Iterator[Gate]:
    made = Gate([LISTED], servers)
    yield made
    made.close()


@contextlib.contextmanager
def asked(gate: Gate, request: str) -> Iterator[tuple[socket.socket, str]]:
    """A client that sent this request, and the first line of the answer."""
    with socket.create_connection(("127.0.0.1", gate.port), process_hang()) as client:
        client.sendall(f"{request}\r\nHost: whatever\r\n\r\n".encode())
        yield client, client.recv(4096).decode().split("\r\n")[0]


def test_a_listed_host_is_reached_and_both_sides_hear_each_other(gate, servers):
    first = hello(LISTED)
    with asked(gate, f"CONNECT {LISTED.upper()}:443 HTTP/1.1") as (client, answer):
        assert answer == "HTTP/1.1 200 Connected"
        client.sendall(first[:7])
        client.sendall(first[7:])
        assert servers.far[0].recv(len(first), socket.MSG_WAITALL) == first
        servers.far[0].sendall(b"back")
        assert client.recv(4) == b"back"
        client.sendall(b"more")
        assert servers.far[0].recv(4) == b"more"
        client.shutdown(socket.SHUT_WR)
        assert servers.far[0].recv(1) == b""
    assert servers.asked == [LISTED]
    assert gate.refused == ()


@pytest.mark.parametrize(
    ("request_", "status"),
    [
        ("CONNECT other.example:443 HTTP/1.1", "403"),
        (f"CONNECT {LISTED}:22 HTTP/1.1", "403"),
        (f"CONNECT {LISTED} HTTP/1.1", "403"),
        (f"CONNECT {LISTED}.:443 HTTP/1.1", "403"),
        (f"CONNECT x.{LISTED}:443 HTTP/1.1", "403"),
        (f"CONNECT {LISTED}\0.evil.example:443 HTTP/1.1", "403"),
        (f"CONNECT {LISTED}@evil.example:443 HTTP/1.1", "403"),
        ("CONNECT 127.0.0.1:443 HTTP/1.1", "403"),
        ("CONNECT [::1]:443 HTTP/1.1", "403"),
        (f"GET http://{LISTED}/ HTTP/1.1", "405"),
        (f"CONNECT  {LISTED}:443 HTTP/1.1", "405"),
        ("nonsense", "405"),
    ],
)
def test_whatever_else_is_asked_is_refused_and_noted(gate, servers, request_, status):
    with asked(gate, request_) as (_, answer):
        assert answer.split()[1] == status
    assert servers.asked == []
    assert len(gate.refused) == 1
    assert gate.refused[0].isprintable()


@pytest.mark.parametrize(
    ("first", "noted"),
    [
        (hello("evil.example"), "evil.example"),
        (hello(None), "an unnamed server"),
        (message(named(LISTED.encode()), (0xFE0D, b"")), "an unnamed server"),
        (b"\x17\x03\x03\x00\x01x", "an unnamed server"),
    ],
)
def test_a_client_that_asks_the_server_for_another_name_gets_nothing_through(gate, servers, first, noted):
    with asked(gate, f"CONNECT {LISTED}:443 HTTP/1.1") as (client, _):
        with contextlib.suppress(OSError):  # it may hang up before all of it is sent
            client.sendall(first)
            client.shutdown(socket.SHUT_WR)
        with contextlib.suppress(ConnectionResetError):
            assert client.recv(1) == b""
    assert servers.far[0].recv(1) == b"", "the server heard nothing"
    assert gate.refused == (f"{noted} behind {LISTED}",)


def test_a_request_without_end_is_cut(gate, servers):
    with socket.create_connection(("127.0.0.1", gate.port), process_hang()) as client:
        with contextlib.suppress(OSError):
            client.sendall(b"CONNECT " + b"a" * 3 * gating.LONGEST_REQUEST)
        with contextlib.suppress(ConnectionResetError):
            assert client.recv(1) == b""
    assert servers.asked == []


def test_a_host_that_does_not_answer_is_said_so_and_not_noted_as_refused(gate, servers):
    servers.answers = False
    with asked(gate, f"CONNECT {LISTED}:443 HTTP/1.1") as (_, answer):
        assert answer.startswith("HTTP/1.1 502 ")
    assert gate.refused == ()


def test_the_list_of_refusals_has_an_end(gate):
    for number in range(gating.REMEMBERED + 5):
        gate._note(f"{number}.example:443")
    assert len(gate.refused) == gating.REMEMBERED


def test_a_closed_gate_ends_what_is_open_and_listens_no_more(servers):
    before = threading.active_count()
    gate = Gate([LISTED], servers)
    with asked(gate, f"CONNECT {LISTED}:443 HTTP/1.1") as (client, _):
        client.sendall(hello(LISTED))
        assert servers.far[0].recv(5, socket.MSG_WAITALL)[:1] == b"\x16"
        gate.close()
        with contextlib.suppress(ConnectionResetError):
            assert client.recv(1) == b""
    with pytest.raises(OSError, match="refused"):
        socket.create_connection(("127.0.0.1", gate.port), 5)
    for thread in threading.enumerate():
        if thread.name.endswith(("(_listen)", "(_serve)", "(_pour)")):
            thread.join(process_hang())
    assert threading.active_count() <= before


def test_no_free_port_on_both_loopbacks_is_no_gate(monkeypatch):
    create = socket.create_server

    def taken(place: tuple[str, int], **options: int) -> socket.socket:
        if place[0] == "::1":
            raise OSError(48, "in use")
        return create(place, **options)

    monkeypatch.setattr(gating.socket, "create_server", taken)
    with pytest.raises(HeinzelError, match="no port is free"):
        Gate([LISTED])


@pytest.mark.parametrize(
    "address",
    [
        *("127.0.0.1", "127.8.8.8", "::1", "::ffff:127.0.0.1", "169.254.169.254", "fe80::1%en0", "0.0.0.0", "::"),  # noqa: S104 - refused
        *(
            "192.168.1.1",
            "10.0.0.5",
            "172.16.9.9",
            "100.64.0.1",
            "fd00::1",
            "::ffff:10.0.0.5",
            "224.0.0.251",
            "ff0e::1",
            "64:ff9b::10.0.0.5",
        ),
    ],
)
def test_a_listed_name_that_leads_to_this_mac_or_its_network_is_not_followed(monkeypatch, address):
    def lookup(*_: object, **__: object) -> list[tuple[object, ...]]:
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (address, 443))]

    def never(*_: object, **__: object) -> socket.socket:
        raise AssertionError(address)

    monkeypatch.setattr(gating.socket, "getaddrinfo", lookup)
    monkeypatch.setattr(gating.socket, "create_connection", never)
    with pytest.raises(OSError, match="no address of it can be used"):
        dial(LISTED)


def test_a_listed_name_is_looked_up_once_and_the_address_is_used(monkeypatch):
    near, far = socket.socketpair()
    places = [("127.0.0.1", 443), ("1.1.1.1", 443)]
    went: list[object] = []

    def connect(place: object, **_: object) -> socket.socket:
        went.append(place)
        return near

    monkeypatch.setattr(gating.socket, "getaddrinfo", lambda *_, **__: [(2, 1, 6, "", place) for place in places])
    monkeypatch.setattr(gating.socket, "create_connection", connect)
    with near, far:
        assert dial(LISTED) is near
    assert went == [("1.1.1.1", 443)]

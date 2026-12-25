"""The gate, a session's only way out: listed hosts, port 443, and a TLS client that asks for that very host."""

import contextlib
import datetime as dt
import socket
import ssl
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec

from heinzel import HeinzelError
from heinzel.modules.work import _adapter_gate as gating
from heinzel.modules.work._adapter_gate import Gate, dial
from heinzel.testing import process_hang, scaled
from tests.unit.modules.work.names_test import hello, message, named, records, two_faced

pytestmark = pytest.mark.integration

LISTED = "api.example.com"
OTHER = "api.example.org"  # as long as the listed name, so that one can stand in the place of the other
BACK = b"\x15\x03\x03\x00\x04back"  # a TLS record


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


def heard(side: socket.socket, length: int) -> bytes:
    """So many bytes, however they arrive: a socket with a time limit may hand out less, also when asked to wait."""
    got = b""
    while len(got) < length and (more := side.recv(length - len(got))):
        got += more
    return got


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
        assert heard(servers.far[0], len(first)) == first
        servers.far[0].sendall(BACK[:7])
        servers.far[0].sendall(BACK[7:] + b"and on")
        assert heard(client, len(BACK) + 6) == BACK + b"and on"
        client.sendall(b"more")
        assert heard(servers.far[0], 4) == b"more"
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
    ("request_", "noted"),
    [
        ("GET http://user:made-up@evil.example:80/x?access_token=made-up HTTP/1.1", "GET evil.example:80"),
        ("GET http://evil.example?made-up HTTP/1.1", "GET evil.example"),
        ("POST http://evil.example#made-up@x HTTP/1.1", "POST evil.example"),
        ("GET /made-up HTTP/1.1", "GET"),
        ("made-up evil.example HTTP/1.1", "an odd request evil.example"),
        ("CONNECT user:made-up@evil.example:443 HTTP/1.1", "evil.example:443"),
        ("CONNECT evil.example:443/made-up HTTP/1.1", "evil.example:443"),
        ("CONNECT [2606:4700::1]:443 HTTP/1.1", "[2606:4700::1]:443"),
        ("CONNECT made\x1bup:443 HTTP/1.1", "an odd address"),
        ("CONNECT made-up:made-up HTTP/1.1", "an odd address"),
        ("made-up", "an odd request"),
    ],
)
def test_of_what_it_refuses_the_gate_keeps_the_host_and_nothing_that_may_be_secret(gate, request_, noted):
    with asked(gate, request_):
        pass
    assert gate.refused == (noted,)


@pytest.mark.parametrize("together", [False, True])  # with the request, before the gate said yes
@pytest.mark.parametrize(
    ("first", "noted"),
    [
        (hello("evil.example"), "evil.example"),
        (hello(None), "an unnamed server"),
        (message(named(LISTED.encode()), (0xFE0D, b"")), "an unnamed server"),
        (b"\x17\x03\x03\x00\x01x", "an unnamed server"),
        (records(message(named(LISTED.encode()))[5:], 60), "an unnamed server"),  # the name in the second record
        (message() + message(named(LISTED.encode())), "an unnamed server"),
        (two_faced(LISTED, OTHER), "an unnamed server"),
    ],
)
def test_a_client_that_asks_the_server_for_another_name_gets_nothing_through(gate, servers, first, noted, together):
    request = f"CONNECT {LISTED}:443 HTTP/1.1\r\n\r\n".encode()
    with socket.create_connection(("127.0.0.1", gate.port), process_hang()) as client:
        with contextlib.suppress(OSError):  # it may hang up before all of it is sent
            client.sendall(request + (first if together else b""))
            if not together:
                assert client.recv(4096).startswith(b"HTTP/1.1 200 ")
                client.sendall(first)
            client.shutdown(socket.SHUT_WR)
        with contextlib.suppress(ConnectionResetError):
            assert client.recv(4096) in (b"", b"HTTP/1.1 200 Connected\r\n\r\n")
            assert client.recv(1) == b""
    assert servers.far[0].recv(1) == b"", "the server heard nothing"
    assert gate.refused == (f"{noted} behind {LISTED}",)


# Real servers: whose name does one take?


@pytest.fixture(scope="module")
def certificate(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A key and a certificate that are worth nothing, made for this run."""
    key = ec.generate_private_key(ec.SECP256R1())
    name, now = x509.Name([]), dt.datetime.now(dt.UTC)
    made = x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
    made = made.serial_number(1).not_valid_before(now).not_valid_after(now + dt.timedelta(days=1))
    file = tmp_path_factory.mktemp("server") / "server.pem"
    pem, plain = serialization.Encoding.PEM, serialization.NoEncryption()
    file.write_bytes(
        key.private_bytes(pem, serialization.PrivateFormat.PKCS8, plain)
        + made.sign(key, hashes.SHA256()).public_bytes(pem)
    )
    return file


class Server:
    """A real TLS server at the far end of a connection. It wants a curve no client offers first, so it asks for a
    second first message, and it notes each name it is asked for."""

    def __init__(self, far: socket.socket, certificate: Path) -> None:
        self.names: list[str] = []
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(certificate)
        context.set_ecdh_curve("secp384r1")
        context.sni_callback = lambda _, name, __: self.names.append(name)
        self.context, self.far = context, far
        self.thread = threading.Thread(target=self._serve, daemon=True)
        self.thread.start()

    def _serve(self) -> None:
        with contextlib.suppress(OSError), self.context.wrap_socket(self.far, server_side=True) as secured:
            secured.sendall(secured.recv(100).upper())

    def heard(self) -> list[str]:
        """Every name, once it is done."""
        self.thread.join(process_hang())
        return self.names


def test_a_real_server_takes_the_name_that_only_a_strict_reader_misses(certificate):
    near, far = socket.socketpair()
    server = Server(far, certificate)
    with near:
        near.sendall(two_faced(LISTED, OTHER))
        near.shutdown(socket.SHUT_WR)
        assert server.heard() == [OTHER]


class Client:
    """A real TLS client behind the gate. What it says passes through the hands of the test."""

    def __init__(self, wire: socket.socket) -> None:
        self.wire = wire
        self.came, self.said = ssl.MemoryBIO(), ssl.MemoryBIO()
        context = ssl.create_default_context()
        context.check_hostname, context.verify_mode = False, ssl.CERT_NONE
        self.tls = context.wrap_bio(self.came, self.said, server_hostname=LISTED)

    def does(self, act: Callable[[], object]) -> object:
        """Do something as far as it goes without another word of the server; `None` if it needs one."""
        try:
            return act()
        except ssl.SSLWantReadError:
            return None

    def hears(self) -> bytes:
        heard = self.wire.recv(64 * 1024)
        self.came.write(heard)
        return heard


def test_a_server_that_asks_for_another_first_message_gets_it(gate, servers, certificate):
    with asked(gate, f"CONNECT {LISTED}:443 HTTP/1.1") as (wire, _):
        server, client = Server(servers.far[0], certificate), Client(wire)
        while not client.does(lambda: client.tls.do_handshake() or "done"):
            wire.sendall(client.said.read())
            assert client.hears()
        client.tls.write(b"hello")
        wire.sendall(client.said.read())
        while not (answer := client.does(lambda: client.tls.read(100))):
            assert client.hears()
    assert answer == b"HELLO"
    assert server.heard() == [LISTED, LISTED]
    assert gate.refused == ()


@pytest.mark.parametrize("early", [False, True])
def test_the_second_first_message_may_not_name_another_server(gate, servers, certificate, early):
    with asked(gate, f"CONNECT {LISTED}:443 HTTP/1.1") as (wire, _):
        server, client = Server(servers.far[0], certificate), Client(wire)
        client.does(client.tls.do_handshake)
        first = client.said.read()
        if early:  # before the server asked: it would read on where the first message ends
            wire.sendall(first + hello(OTHER))
        else:
            wire.sendall(first)
            client.hears()
            client.does(client.tls.do_handshake)
            second = client.said.read()
            assert second.count(LISTED.encode()) == 1
            wire.sendall(second.replace(LISTED.encode(), OTHER.encode()))
        with contextlib.suppress(ConnectionResetError):
            while client.hears():
                pass
        assert server.heard() == [LISTED]
    assert gate.refused == (f"{OTHER} behind {LISTED}",)


# Slow clients


def _is_cut(client: socket.socket, sent: bytes) -> bool:
    """Whether the gate hangs up on a client that sends one byte after the other and never stops for long."""
    client.settimeout(0.02)
    until, number = time.monotonic() + scaled(5), 0
    while time.monotonic() < until:
        try:
            client.sendall(sent[number : number + 1] or b"x")
            return client.recv(1) == b""
        except TimeoutError:
            number += 1
        except ConnectionError:
            return True
    return False


def test_a_client_that_never_ends_its_request_has_one_limit_for_all_of_it(gate, monkeypatch):
    monkeypatch.setattr(gating, "PATIENCE", 0.3)
    with socket.create_connection(("127.0.0.1", gate.port), process_hang()) as client:
        assert _is_cut(client, b"CONNECT ")


def test_a_client_that_never_ends_its_first_message_has_one_limit_for_all_of_it(gate, servers, monkeypatch):
    monkeypatch.setattr(gating, "PATIENCE", 0.3)
    with asked(gate, f"CONNECT {LISTED}:443 HTTP/1.1") as (client, answer):
        assert answer == "HTTP/1.1 200 Connected"
        assert _is_cut(client, b"\x16\x03\x01\x40\x00")
    assert servers.far[0].recv(1) == b"", "the server heard nothing"


HALF = f"CONNECT {LISTED}:443 HTTP/1.1\r\n\r\n\x16"


@pytest.mark.parametrize("said", ["", "CONNECT ", HALF])
def test_clients_that_only_hold_on_keep_nobody_out(servers, monkeypatch, said):
    monkeypatch.setattr(gating, "MOST_CONNECTIONS", 3)
    gate = Gate([LISTED], servers)
    with contextlib.ExitStack() as held:
        held.callback(gate.close)
        for _ in range(7):
            client = held.enter_context(socket.create_connection(("127.0.0.1", gate.port), process_hang()))
            client.sendall(said.encode())
            if said == HALF:  # its server is there before the next client comes, so the newest one is the asker's below
                assert client.recv(4096).startswith(b"HTTP/1.1 200 ")
        for _ in range(2):  # the second one finds the first, which nobody sent away
            client, answer = held.enter_context(asked(gate, f"CONNECT {LISTED}:443 HTTP/1.1"))
            assert answer == "HTTP/1.1 200 Connected"
            client.sendall(hello(LISTED))
            assert servers.far[-1].recv(1) == b"\x16"
            servers.far[-1].sendall(BACK)
            assert heard(client, len(BACK)) == BACK
        assert len(gate._opening) <= 1


def test_nobody_takes_the_place_of_a_client_that_named_its_server(servers, monkeypatch):
    monkeypatch.setattr(gating, "MOST_CONNECTIONS", 2)
    gate = Gate([LISTED], servers)
    with contextlib.ExitStack() as held:
        held.callback(gate.close)
        for _ in range(2):
            client, _ = held.enter_context(asked(gate, f"CONNECT {LISTED}:443 HTTP/1.1"))
            client.sendall(hello(LISTED))
            assert servers.far[-1].recv(1) == b"\x16"
        with contextlib.suppress(ConnectionResetError), socket.create_connection(("127.0.0.1", gate.port), 5) as late:
            assert late.recv(1) == b""
        servers.far[-1].sendall(BACK)
        assert heard(client, len(BACK)) == BACK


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
        assert heard(servers.far[0], 5)[:1] == b"\x16"
        gate.close()
        with contextlib.suppress(ConnectionResetError):
            assert client.recv(1) == b""
    with pytest.raises(OSError, match="refused"):
        socket.create_connection(("127.0.0.1", gate.port), 5)
    for thread in threading.enumerate():
        if thread.name.endswith(("(_listen)", "(_serve)", "(_pour)")):
            thread.join(process_hang())
    assert threading.active_count() <= before


def test_a_client_that_was_let_in_just_before_the_gate_closed_gets_no_answer(gate, servers):
    near, far = socket.socketpair()
    gate.close()
    gate._slots.acquire()
    gate._waits_for(far)
    with near:
        near.sendall(f"CONNECT {LISTED}:443 HTTP/1.1\r\n\r\n".encode())
        gate._serve(far)
        with contextlib.suppress(ConnectionResetError):  # what Linux says of an end with words nobody read
            assert near.recv(100) == b""
    assert servers.asked == []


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
            "::10.0.0.5",
            "::ffff:0:10.0.0.5",
            "fec0::1",
            "5f00::1",
            "2002:a00:5::1",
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


@pytest.mark.parametrize("address", ["1.1.1.1", "2606:4700:4700::1111", "64:ff9b::101:101"])
def test_a_listed_name_is_looked_up_once_and_the_address_is_used(monkeypatch, address):
    near, far = socket.socketpair()
    places = [("127.0.0.1", 443), (address, 443)]
    went: list[object] = []

    def connect(place: object, **_: object) -> socket.socket:
        went.append(place)
        return near

    monkeypatch.setattr(gating.socket, "getaddrinfo", lambda *_, **__: [(2, 1, 6, "", place) for place in places])
    monkeypatch.setattr(gating.socket, "create_connection", connect)
    with near, far:
        assert dial(LISTED) is near
    assert went == [(address, 443)]

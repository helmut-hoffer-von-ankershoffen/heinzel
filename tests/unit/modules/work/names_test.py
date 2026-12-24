"""The gate reads the server name out of a TLS client's first message, and takes anything odd for no name."""

import ssl

import pytest

from heinzel.modules.work._names import missing, server_name

pytestmark = pytest.mark.unit


def hello(name: str | None) -> bytes:
    heard, said = ssl.MemoryBIO(), ssl.MemoryBIO()
    context = ssl.create_default_context()
    context.check_hostname = False
    with pytest.raises(ssl.SSLWantReadError):
        context.wrap_bio(heard, said, server_hostname=name).do_handshake()
    return said.read()


def message(*extensions: tuple[int, bytes]) -> bytes:
    """A first message with just these extensions."""
    body = b"".join(kind.to_bytes(2) + len(data).to_bytes(2) + data for kind, data in extensions)
    inner = b"\x03\x03" + bytes(32) + b"\x00" + b"\x00\x02\x13\x01" + b"\x01\x00" + len(body).to_bytes(2) + body
    inner = b"\x01" + len(inner).to_bytes(3) + inner
    return b"\x16\x03\x01" + len(inner).to_bytes(2) + inner


def named(*names: bytes, kind: int = 0) -> tuple[int, bytes]:
    entries = b"".join(bytes([kind]) + len(name).to_bytes(2) + name for name in names)
    return 0, len(entries).to_bytes(2) + entries


def test_a_real_client_names_its_server():
    assert server_name(hello("api.example.com")) == "api.example.com"
    assert server_name(message(named(b"API.Example.com"))) == "api.example.com"


def test_no_name_is_no_name():
    assert server_name(hello(None)) == ""
    assert server_name(message()) == ""


@pytest.mark.parametrize(
    "odd",
    [
        message(named(b"a.example"), named(b"b.example")),  # two extensions
        message(named(b"a.example", b"b.example")),  # two names in one
        message(named(b"a.example"), (0xFE0D, b"\x00")),  # an encrypted name beside the plain one
        message((0xFE0D, b""), named(b"a.example")),
        message(named(b"a.example", kind=1)),
        message(named("ä.example".encode())),
        message((0, b"")),
        b"\x17" + message(named(b"a.example"))[1:],  # no handshake
        message(named(b"a.example"))[:5] + b"\x02" + message(named(b"a.example"))[6:],  # a server's message
        b"GET / HTTP/1.1\r\n\r\n",
        b"",
    ],
)
def test_whatever_is_odd_is_no_name(odd):
    assert server_name(odd) == ""


def test_a_message_cut_anywhere_is_no_name_and_no_crash():
    whole = message(named(b"a.example"))
    assert server_name(whole) == "a.example"
    assert {server_name(whole[:end]) for end in range(len(whole))} == {""}


def test_it_knows_how_much_of_the_first_record_is_missing():
    whole = message(named(b"a.example"))
    assert [missing(b""), missing(whole[:3]), missing(whole[:5]), missing(whole)] == [5, 2, len(whole) - 5, 0]

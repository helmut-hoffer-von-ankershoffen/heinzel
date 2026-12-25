"""The gate reads the server name out of a TLS client's first message, and takes anything odd for no name."""

import itertools
import ssl

import pytest

from heinzel.modules.work._names import AGAIN, missing, server_name, wants_another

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


def records(inner: bytes, *cuts: int) -> bytes:
    """A message cut into several records."""
    places = [0, *cuts, len(inner)]
    parts = [inner[start:end] for start, end in itertools.pairwise(places)]
    return b"".join(b"\x16\x03\x01" + len(part).to_bytes(2) + part for part in parts)


def two_faced(shown: str, meant: str) -> bytes:
    """A real client's first message for `meant` in two records, which names `shown` to a reader that takes the second
    record's header for a part of the message: five bytes, by which everything behind them moves."""
    body = hello(meant)[9:]
    at = 2 + 32
    for size in (1, 2, 1):  # session, ciphers, compression
        at += size + int.from_bytes(body[at : at + size])
    head, left, own, others = body[:at], body[at + 2 :], b"", b""
    while left:
        end = 4 + int.from_bytes(left[2:4])
        own, others = (left[:end], others) if left[:2] == b"\0\0" else (own, others + left[:end])
        left = left[end:]

    def extension(kind: int, data: bytes) -> bytes:
        return kind.to_bytes(2) + len(data).to_bytes(2) + data

    skips = b"\x5a\x5a" + (1 + len(own) + 4).to_bytes(2) + b"\0"  # read early, it covers the true name
    skips_the_others = b"\x4a\x4a" + (len(others) - 5).to_bytes(2)
    extensions = extension(0x3A3A, bytes(8) + skips) + own
    extensions += extension(0x6A6A, extension(*named(shown.encode())) + skips_the_others) + others
    inner = head + len(extensions).to_bytes(2) + extensions
    return records(b"\x01" + len(inner).to_bytes(3) + inner, 4 + len(head) + 2 + 4 + 4)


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
        records(message(named(b"a.example"))[5:], 60),  # in two records, the name in the second
        records(message(named(b"a.example"), (21, bytes(80)))[5:], 100),  # the name whole in the first
        message() + message(named(b"a.example")),
        message(named(b"a.example"))[:3] + b"\x01\x00" + message(named(b"a.example"))[5:],  # more is to come
        records(message(named(b"a.example"))[5:] * 2),  # two messages in one record
        two_faced("a.example", "b.example"),
    ],
)
def test_whatever_is_odd_is_no_name(odd):
    assert server_name(odd) == ""


def test_a_message_cut_anywhere_is_no_name_and_no_crash():
    whole = message(named(b"a.example"))
    assert server_name(whole) == "a.example"
    assert {server_name(whole[:end]) for end in range(len(whole))} == {""}


def test_a_name_behind_the_first_record_is_no_name():
    whole = message(named(b"a.example"))
    assert server_name(whole[:3] + (20).to_bytes(2) + whole[5:]) == ""


def test_what_comes_behind_the_first_record_changes_nothing():
    assert server_name(message(named(b"a.example")) + message(named(b"b.example"))) == "a.example"


def answer(random: bytes, kind: bytes = b"\x02") -> bytes:
    inner = kind + (40).to_bytes(3) + b"\x03\x03" + random
    return b"\x16\x03\x03" + len(inner).to_bytes(2) + inner


@pytest.mark.parametrize(
    ("record", "wants"),
    [
        (answer(AGAIN), True),
        (answer(bytes(32)), False),
        (answer(AGAIN, kind=b"\x0b"), False),
        (b"\x15" + answer(AGAIN)[1:], False),
        (answer(AGAIN[:20]), True),  # too short to tell
        (b"\x16\x03\x03\x00\x00", True),
    ],
)
def test_it_knows_when_a_server_wants_another_first_message(record, wants):
    assert wants_another(record) is wants


def test_it_knows_how_much_of_the_first_record_is_missing():
    whole = message(named(b"a.example"))
    assert [missing(b""), missing(whole[:3]), missing(whole[:5]), missing(whole)] == [5, 2, len(whole) - 5, 0]

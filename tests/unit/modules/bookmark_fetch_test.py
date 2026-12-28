"""hz fetches a bookmarked site's own favicon (ADR 0140): public HTTPS only, bounded, small images only."""

import struct

import pytest

from heinzel.modules.system.bookmark import _fetch
from heinzel.modules.system.bookmark._fetch import (
    MAX_SVG_BYTES,
    RefusedError,
    fetch_favicon,
    icon_links,
    keepable,
    public_address,
    smallest_ico,
)
from heinzel.services.core import _outside

pytestmark = pytest.mark.unit

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 40


def ico(*images: tuple[int, bytes]) -> bytes:
    """An ICO holding `images` as (side, bytes), in that order."""
    offset = 6 + 16 * len(images)
    head = struct.pack("<HHH", 0, 1, len(images))
    entries, body = b"", b""
    for side, image in images:
        entries += bytes([side % 256, side % 256, 0, 0]) + struct.pack("<HHII", 1, 32, len(image), offset + len(body))
        body += image
    return head + entries + body


@pytest.mark.parametrize(
    "address",
    ["127.0.0.1", "10.0.0.8", "192.168.1.2", "169.254.169.254", "::1", "fe80::1%en0", "fd00::1", "100.64.0.1"],
)
def test_a_site_resolving_to_any_non_public_address_is_never_contacted(address):
    with pytest.raises(RefusedError):
        public_address("icons.fixture.net", 443, lambda _host, _port: ["93.184.215.14", address])


def test_a_public_site_is_connected_to_by_its_checked_address():
    assert public_address("icons.fixture.net", 443, lambda _host, _port: ["93.184.215.14"]) == "93.184.215.14"
    with pytest.raises(RefusedError):
        public_address("icons.fixture.net", 443, lambda _host, _port: [])


def test_only_https_without_sign_in_details_is_fetched():
    for url in ("http://icons.fixture.net/", "https://user:pw@icons.fixture.net/", "file:///etc/hosts", "https:///"):
        with pytest.raises(RefusedError):
            _fetch._open(url, 1000, lambda _host, _port: ["93.184.215.14"])


def test_a_loopback_site_fails_before_any_connection(monkeypatch):
    def no_connection(*_args, **_kwargs):
        msg = "connected"
        raise AssertionError(msg)

    monkeypatch.setattr(_outside.socket, "create_connection", no_connection)
    assert fetch_favicon("https://intranet.fixture.net", 6000, lambda _host, _port: ["127.0.0.1"]) is None


@pytest.mark.parametrize(
    "origin",
    ["https://example.com", "https://docs.example.org", "https://a.example", "https://b.test", "https://x.local"],
)
def test_documentation_and_local_names_are_never_asked(monkeypatch, origin):
    monkeypatch.setattr(_fetch, "_open", lambda *_args: pytest.fail("asked"))
    assert fetch_favicon(origin, 6000) is None


def test_the_page_names_its_icons_small_first_then_its_svg():
    page = """<html><head>
      <link rel="apple-touch-icon" href="/touch.png">
      <link rel="icon" type="image/svg+xml" href="/icon.svg">
      <link rel="icon" href="//cdn.icons.fixture.net/large.png" sizes="192x192">
      <link rel="shortcut icon" href="small.ico" sizes="16x16 32x32">
      <link rel="icon" href="http://icons.fixture.net/plain.png">
      <link rel="stylesheet" href="/style.css">
    </head></html>"""
    assert icon_links(page, "https://icons.fixture.net/home/") == [
        "https://icons.fixture.net/home/small.ico",
        "https://icons.fixture.net/icon.svg",
        "https://cdn.icons.fixture.net/large.png",
        "https://icons.fixture.net/touch.png",
    ]


def test_a_large_ico_gives_up_its_largest_image_that_fits():
    small, middle, large = b"S" * 300, b"M" * 1100, b"L" * 9000
    data = ico((16, small), (48, large), (32, middle))
    single = smallest_ico(data, 6000)
    assert single == ico((32, middle))
    assert keepable(data, 6000) == ("image/x-icon", single)
    assert smallest_ico(ico((48, large)), 6000) is None
    assert smallest_ico(b"\x00\x00\x01\x00\xff\xff", 6000) is None


def test_only_a_small_known_image_is_kept():
    assert keepable(PNG, 6000) == ("image/png", PNG)
    assert keepable(b"GIF89a....", 6000) == ("image/gif", b"GIF89a....")
    assert keepable(b"<svg/>", 6000) == ("image/svg+xml", b"<svg/>")
    declared = b'\xef\xbb\xbf<?xml version="1.0"?>\n<!-- mark --><svg/>'
    assert keepable(declared, 6000) == ("image/svg+xml", declared)
    assert keepable(b"<!-- page --><html><svg></svg></html>", 6000) is None
    assert keepable(b"<svg>" + b" " * MAX_SVG_BYTES, 6000) is None
    assert keepable(PNG + b"\x00" * 6000, 6000) is None


def test_the_site_is_asked_for_its_named_icon_then_favicon_ico(monkeypatch):
    asked: list[str] = []
    page = b'<link rel="icon" href="/a.png"><link rel="icon" href="/b.png" sizes="32x32">'
    answers = {
        "https://icons.fixture.net/": ("text/html; charset=utf-8", page),
        "https://icons.fixture.net/b.png": ("image/png", b"not an image"),
        "https://icons.fixture.net/a.png": ("image/png", PNG + b"\x00" * 9000),
        "https://icons.fixture.net/favicon.ico": ("image/x-icon", ico((16, b"I" * 200))),
    }

    def fake_open(url, limit, _lookup):
        asked.append(url)
        if url not in answers:
            raise RefusedError(url)
        media, body = answers[url]
        assert len(body) <= limit
        return url, body, media.split(";")[0]

    monkeypatch.setattr(_fetch, "_open", fake_open)
    assert fetch_favicon("https://icons.fixture.net", 6000) == ("image/x-icon", ico((16, b"I" * 200)))
    assert asked == [
        "https://icons.fixture.net/",
        "https://icons.fixture.net/b.png",
        "https://icons.fixture.net/a.png",
        "https://icons.fixture.net/favicon.ico",
    ]
    answers.pop("https://icons.fixture.net/favicon.ico")
    assert fetch_favicon("https://icons.fixture.net", 6000) is None

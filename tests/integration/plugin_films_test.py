"""A plugin view plays its own mp4 films: `media-src 'self'`, mp4 only, bounded, with byte ranges (ADR 0039, 0094)."""

import hashlib

import pytest
from fastapi.testclient import TestClient

from heinzel import Module
from heinzel.heads import web
from heinzel.heads.web import _ranges
from heinzel.modules.system.ui import UiService

pytestmark = pytest.mark.integration

TOKEN = "synthetic-plugin-film-test-session"
AUTH = {"Authorization": f"Bearer {TOKEN}"}
BASE = "http://127.0.0.1:8000"
FILM = bytes(range(256)) * 40  # 10240 bytes, each offset recognisable
MIB = 1024 * 1024
EXPECTED_DIRECTIVES = {
    "default-src": ["'none'"],
    "script-src": ["'self'", web.SPLASH_SCRIPT],
    "style-src": ["'self'", "'unsafe-inline'"],
    "img-src": ["'self'", "data:", "https://raw.githubusercontent.com"],
    "font-src": ["'self'"],
    "connect-src": ["'self'"],
    "manifest-src": ["'self'"],
    "worker-src": ["'self'"],
    "base-uri": ["'none'"],
    "form-action": ["'none'"],
    "frame-ancestors": ["'none'"],
    "media-src": ["'self'"],
}


def directives(policy: str) -> dict[str, list[str]]:
    parsed: dict[str, list[str]] = {}
    for part in policy.split(";"):
        name, *sources = part.split()
        assert name not in parsed, f"{name} twice: the browser ignores the second"
        parsed[name] = sources
    return parsed


def _film_view(make_kernel, tmp_path, files):
    module = Module("gallery", "A plugin with films.")

    @module.operation
    def read() -> int:
        """Read the gallery's value."""
        return 7

    bundle = tmp_path / "gallery"
    bundle.mkdir(parents=True)
    (bundle / "index.js").write_text("export default sdk => () => null;")
    for name, content in files.items():
        (bundle / name).parent.mkdir(parents=True, exist_ok=True)
        (bundle / name).write_bytes(content)
    module.view(bundle, abi=1, name="wall", source="read", title="Wall", fallback="Use the CLI.")
    return make_kernel(builtins=True, gallery=module)


def _client(kernel, base_url=BASE):
    return TestClient(web.build(kernel, port=8000, token=TOKEN, static=None), base_url=base_url)


def _base(client) -> str:
    entry = next(e for e in client.get("/api/system/ui/views", headers=AUTH).json() if e["id"] == "gallery:wall")
    assert entry["problem"] is None, entry["problem"]
    return entry["bundle"].removesuffix("index.js")


def test_the_csp_adds_only_media_from_this_origin(make_kernel):
    assert directives(web.CSP) == EXPECTED_DIRECTIVES
    client = _client(make_kernel(builtins=True))
    for path in ("/api/system/ui/views", "/plugin-assets/none/0/x.mp4"):
        policy = client.get(path, headers=AUTH).headers["content-security-policy"]
        assert directives(policy) == EXPECTED_DIRECTIVES
    assert web.page_csp(make_kernel(builtins=True)) == web.CSP
    for loosened in ("frame-src", "object-src", "child-src", "prefetch-src"):
        assert loosened not in web.CSP


@pytest.mark.parametrize(
    ("name", "media"), [("clip.mp4", "video/mp4"), ("CLIP.MP4", "video/mp4"), ("a.m4a", "audio/mp4")]
)
def test_a_film_is_sent_whole_as_its_type_with_ranges_offered(make_kernel, tmp_path, name, media):
    client = _client(_film_view(make_kernel, tmp_path, {name: FILM}))
    answer = client.get(_base(client) + name)
    assert answer.status_code == 200
    assert answer.content == FILM
    assert answer.headers["content-type"] == media
    assert answer.headers["x-content-type-options"] == "nosniff"
    assert answer.headers["accept-ranges"] == "bytes"
    assert answer.headers["cache-control"] == "private, max-age=31536000, immutable"
    assert answer.headers["etag"] == f'"{hashlib.sha256(FILM).hexdigest()[:32]}"'
    assert answer.headers["cross-origin-resource-policy"] == "same-origin"  # no other site may embed it
    assert "content-encoding" not in answer.headers


@pytest.mark.parametrize(
    ("asked", "start", "end"),
    [
        ("bytes=0-9", 0, 9),
        ("bytes=10-", 10, len(FILM) - 1),
        ("bytes=-5", len(FILM) - 5, len(FILM) - 1),
        ("bytes=-999999", 0, len(FILM) - 1),  # a suffix longer than the film is all of it
        ("bytes=100-999999", 100, len(FILM) - 1),  # an end past the film is cut
        (f"bytes={len(FILM) - 1}-{len(FILM) - 1}", len(FILM) - 1, len(FILM) - 1),
        ("bytes = 3 - 4", 3, 4),
    ],
)
def test_one_range_of_a_film_is_a_206(make_kernel, tmp_path, asked, start, end):
    client = _client(_film_view(make_kernel, tmp_path, {"clip.mp4": FILM}))
    answer = client.get(_base(client) + "clip.mp4", headers={"Range": asked})
    assert answer.status_code == 206
    assert answer.content == FILM[start : end + 1]
    assert answer.headers["content-range"] == f"bytes {start}-{end}/{len(FILM)}"
    assert answer.headers["content-length"] == str(end - start + 1)
    assert answer.headers["content-type"] == "video/mp4"
    assert answer.headers["accept-ranges"] == "bytes"
    assert answer.headers["x-content-type-options"] == "nosniff"
    assert answer.headers["cache-control"] == "private, max-age=31536000, immutable"


@pytest.mark.parametrize("asked", [f"bytes={len(FILM)}-", f"bytes={len(FILM) + 5}-{len(FILM) + 9}", "bytes=-0"])
def test_a_range_past_the_film_is_a_416(make_kernel, tmp_path, asked):
    client = _client(_film_view(make_kernel, tmp_path, {"clip.mp4": FILM}))
    answer = client.get(_base(client) + "clip.mp4", headers={"Range": asked})
    assert answer.status_code == 416
    assert answer.content == b""
    assert answer.headers["content-range"] == f"bytes */{len(FILM)}"
    assert answer.headers["cache-control"] == "no-store"


@pytest.mark.parametrize(
    "asked", ["bytes=0-1,4-5", "items=0-1", "bytes=5-2", "bytes=-", "bytes=a-b", "bytes=" + "9" * 20 + "-"]
)
def test_a_range_it_does_not_serve_gets_the_whole_film(make_kernel, tmp_path, asked):
    client = _client(_film_view(make_kernel, tmp_path, {"clip.mp4": FILM}))
    answer = client.get(_base(client) + "clip.mp4", headers={"Range": asked})
    assert (answer.status_code, answer.content) == (200, FILM)
    assert "content-range" not in answer.headers


def test_if_range_takes_the_range_only_for_this_film(make_kernel, tmp_path):
    client = _client(_film_view(make_kernel, tmp_path, {"clip.mp4": FILM}))
    url = _base(client) + "clip.mp4"
    tag = client.get(url).headers["etag"]
    same = client.get(url, headers={"Range": "bytes=0-1", "If-Range": tag})
    assert (same.status_code, same.content) == (206, FILM[:2])
    for other in ('"0123"', "Wed, 21 Oct 2015 07:28:00 GMT", f"W/{tag}"):
        whole = client.get(url, headers={"Range": "bytes=0-1", "If-Range": other})
        assert (whole.status_code, whole.content) == (200, FILM)


def test_an_empty_film_refuses_every_range(make_kernel, tmp_path):
    client = _client(_film_view(make_kernel, tmp_path, {"clip.mp4": b""}))
    url = _base(client) + "clip.mp4"
    assert client.get(url).status_code == 200
    for asked in ("bytes=0-", "bytes=-1"):
        answer = client.get(url, headers={"Range": asked})
        assert (answer.status_code, answer.headers["content-range"]) == (416, "bytes */0")


def test_another_site_or_host_gets_no_film(make_kernel, tmp_path):
    kernel = _film_view(make_kernel, tmp_path, {"clip.mp4": FILM})
    client = _client(kernel)
    url = _base(client) + "clip.mp4"
    for headers in (
        {"Sec-Fetch-Site": "cross-site"},
        {"Sec-Fetch-Site": "same-site"},
        {"Origin": "https://elsewhere.example"},
        {"Origin": "http://127.0.0.1:9999"},
        {"Origin": "https://elsewhere.example", "Range": "bytes=0-9"},
    ):
        answer = client.get(url, headers=headers)
        assert answer.status_code == 403, headers
        assert FILM[:16] not in answer.content
    rebound = _client(kernel, base_url="http://films.example:8000")  # DNS rebinding: a foreign Host
    assert rebound.get(url).status_code == 403
    assert rebound.get(url, headers={"Range": "bytes=0-9"}).status_code == 403


def test_only_the_declared_unchanged_film_is_served(make_kernel, tmp_path):
    kernel = _film_view(make_kernel, tmp_path, {"clip.mp4": FILM, "deep/inner.mp4": FILM})
    client = _client(kernel)
    base = _base(client)
    fingerprint = base.rstrip("/").rsplit("/", 1)[-1]
    assert client.get(base + "deep/inner.mp4").status_code == 200
    for refused in (
        base.replace(fingerprint, "0" * 64) + "clip.mp4",
        base.replace("/gallery/", "/system/") + "clip.mp4",
        base + "missing.mp4",
        base + "..%2F..%2Fsecret.mp4",
        base + "deep/..%2F..%2F..%2Fsecret.mp4",
        base + "%2Fetc%2Fpasswd.mp4",
        base + ".hidden.mp4",
    ):
        answer = client.get(refused, headers={"Range": "bytes=0-9"})
        assert answer.status_code == 404, refused
        assert "accept-ranges" not in answer.headers
    (tmp_path / "gallery" / "clip.mp4").write_bytes(FILM[::-1])  # changed after discovery
    assert client.get(base + "clip.mp4", headers={"Range": "bytes=0-9"}).status_code == 404


@pytest.mark.parametrize(
    "name", ["clip.webm", "clip.mov", "clip.ogv", "clip.mkv", "clip.m4v", "clip.mp4.webm", "a.mp3"]
)
def test_other_media_are_not_films(make_kernel, tmp_path, name):
    client = _client(_film_view(make_kernel, tmp_path, {name: FILM}))
    answer = client.get(_base(client) + name, headers={"Range": "bytes=0-9"})
    assert (answer.status_code, answer.content) == (200, FILM)  # whole, never a range
    assert answer.headers["content-type"] == "application/octet-stream"
    assert answer.headers["x-content-type-options"] == "nosniff"
    assert "accept-ranges" not in answer.headers


def test_a_film_may_hold_32_mib_to_the_byte(make_kernel, tmp_path):
    exact = _film_view(make_kernel, tmp_path / "exact", {"clip.mp4": b"\x00" * (32 * MIB)})
    client = _client(exact)
    answer = client.get(_base(client) + "clip.mp4", headers={"Range": "bytes=-4"})
    assert (answer.status_code, answer.headers["content-range"]) == (
        206,
        f"bytes {32 * MIB - 4}-{32 * MIB - 1}/{32 * MIB}",
    )
    over = _film_view(make_kernel, tmp_path / "over", {"clip.mp4": b"\x00" * (32 * MIB + 1)})
    problem = next(e for e in over.resolve(UiService).views() if e.id == "gallery:wall").problem
    assert problem is not None


def test_an_oversize_film_refuses_its_bundle_with_a_clear_error(make_kernel, tmp_path, monkeypatch):
    from heinzel.kernel.look import _views

    monkeypatch.setattr(_views, "MAX_VIEW_FILM", 1024)
    (tmp_path / "x").mkdir()
    (tmp_path / "x" / "big.mp4").write_bytes(b"\x00" * 1025)
    with pytest.raises(ValueError, match=r"A view film exceeds 0 MiB: big\.mp4"):
        _views.read_bundle_file(tmp_path / "x", "big.mp4")
    kernel = _film_view(make_kernel, tmp_path, {"big.mp4": b"\x00" * 1025})
    entry = next(e for e in kernel.resolve(UiService).views() if e.id == "gallery:wall")
    assert entry.problem is not None
    assert entry.bundle is None  # nothing of a refused bundle has an address


def test_films_have_their_own_total_and_pictures_keep_theirs(make_kernel, tmp_path, monkeypatch):
    from heinzel.kernel.look import _views

    five = b"\x00" * (5 * MIB)
    kept = _film_view(make_kernel, tmp_path / "kept", {"a.mp4": five, "b.mp4": five})
    assert next(e for e in kept.resolve(UiService).views() if e.id == "gallery:wall").problem is None
    picture = _film_view(make_kernel, tmp_path / "picture", {"a.png": five})  # a picture's own 4 MiB still holds
    assert next(e for e in picture.resolve(UiService).views() if e.id == "gallery:wall").problem is not None
    monkeypatch.setattr(_views, "MAX_VIEW_FILMS_TOTAL", 8 * MIB)
    over = _film_view(make_kernel, tmp_path / "over", {"a.mp4": five, "b.mp4": five})
    assert next(e for e in over.resolve(UiService).views() if e.id == "gallery:wall").problem is not None


@pytest.mark.parametrize(
    ("header", "size", "expected"),
    [
        (None, 10, None),
        ("bytes=0-0", 10, (0, 0)),
        ("bytes=9-", 10, (9, 9)),
        ("bytes=10-", 10, False),
        ("bytes=-10", 10, (0, 9)),
        ("bytes=-0", 10, False),
        ("bytes=0-", 0, False),
        ("bytes=2-1", 10, None),
        ("bytes=0-1, 3-4", 10, None),
        ("BYTES=0-1", 10, None),
    ],
)
def test_the_range_parser(header, size, expected):
    assert _ranges.requested_range(header, size) == expected

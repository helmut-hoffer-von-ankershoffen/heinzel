"""The web head (ADR 0039): the app at `/`, the API at `/api` behind a session token, all under a strict CSP."""

import base64
import hashlib
from html.parser import HTMLParser
from pathlib import Path

import pytest
from fastapi import FastAPI, Response
from fastapi.responses import StreamingResponse
from fastapi.testclient import TestClient

from heinzel import HeinzelError, Kernel, Module
from heinzel.heads import api, web
from heinzel.heads._exposure import exposed
from heinzel.heads.web._compress import MAX_BODY, ViewCompression
from heinzel.kernel import ModuleRecord, Origin, boot
from heinzel.testing.heads import OperationNotExposedError, operate

pytestmark = pytest.mark.integration

REPO = Path(__file__).resolve().parents[2]
TOKEN = "s3ssion-token-for-tests"
BASE = "http://127.0.0.1:8000"
AUTH = {"Authorization": f"Bearer {TOKEN}"}


def notes() -> Module:
    module = Module("notes", "Test-only operations.")

    @module.operation
    def title() -> str:
        """Show a title."""
        return "Weekly"

    @module.operation(heads={"cli", "web"})
    def private() -> str:
        """Show what only the token-protected web head may."""
        return "for your eyes"

    @module.operation(read_only=False)
    def touch() -> str:
        """Change something."""
        return "touched"

    return module


@pytest.fixture
def static(tmp_path):
    (tmp_path / "assets").mkdir()
    (tmp_path / "index.html").write_text("<!doctype html><title>hz</title><div id=root></div>", encoding="utf-8")
    (tmp_path / "assets" / "app-1234.js").write_text("console.log('hz')", encoding="utf-8")
    (tmp_path / "favicon.svg").write_text("<svg/>", encoding="utf-8")
    (tmp_path.parent / "secret.txt").write_text("outside", encoding="utf-8")
    return tmp_path


@pytest.fixture
def kernel(make_kernel):
    return make_kernel(builtins=True, notes=notes())


@pytest.fixture
def client(kernel, static):
    return TestClient(web.build(kernel, port=8000, token=TOKEN, static=static), base_url=BASE)


def test_the_api_needs_the_session_token_as_a_bearer_header(client):
    assert client.get("/api/notes/title", headers=AUTH).json() == "Weekly"
    for headers in ({}, {"Authorization": "Bearer wrong"}, {"Authorization": TOKEN}, {"X-Hz-Token": TOKEN}):
        response = client.get("/api/notes/title", headers=headers)
        assert response.status_code == 401
        assert "Authorization: Bearer" in response.json()["error"]
        assert response.headers["WWW-Authenticate"] == "Bearer"


def test_a_cookie_does_not_stand_in_for_the_token(client):
    client.cookies.set("token", TOKEN)
    assert client.get("/api/notes/title").status_code == 401


def test_the_rest_heads_refusals_still_apply_under_api(client):
    other_origin = {**AUTH, "Origin": "http://evil.example.test"}
    assert client.post("/api/notes/touch", headers=other_origin).status_code == 403
    cross_site = {**AUTH, "Sec-Fetch-Site": "cross-site"}
    assert client.get("/api/notes/title", headers=cross_site).status_code == 403
    rebinding = {**AUTH, "Host": "attacker.example.test:8000"}
    assert client.get("/api/notes/title", headers=rebinding).status_code == 403
    assert client.post("/api/notes/touch", headers={**AUTH, "Origin": BASE}).json() == "touched"


def test_pages_are_refused_to_another_host_or_site_too(client):
    assert client.get("/", headers={"Host": "attacker.example.test:8000"}).status_code == 403
    assert client.get("/", headers={"Sec-Fetch-Site": "cross-site"}).status_code == 403


def test_every_response_carries_the_csp_and_the_other_security_headers(client):
    responses = [
        client.get("/"),
        client.get("/doctor"),
        client.get("/assets/app-1234.js"),
        client.get("/api/notes/title", headers=AUTH),
        client.get("/api/notes/title"),
        client.get("/", headers={"Host": "attacker.example.test:8000"}),
    ]
    for response in responses:
        assert response.headers["Content-Security-Policy"] == web.CSP
        assert response.headers["X-Content-Type-Options"] == "nosniff"
        assert response.headers["Referrer-Policy"] == "no-referrer"
        assert response.headers["X-Frame-Options"] == "DENY"
        assert response.headers["Cross-Origin-Opener-Policy"] == "same-origin"
    assert "default-src 'none'" in web.CSP
    # Inline styles only, for the terminal (ADR 0045) and the splash; scripts stay this origin's and the splash's hash.
    assert f"script-src 'self' {web.SPLASH_SCRIPT};" in web.CSP
    assert "style-src 'self' 'unsafe-inline';" in web.CSP
    assert web.CSP.count("unsafe-inline") == 1
    assert "unsafe-eval" not in web.CSP
    assert "img-src 'self' data: https://raw.githubusercontent.com;" in web.CSP


class InlineScripts(HTMLParser):
    """The text of every script element without a `src`, whatever its other attributes, as a browser parses them."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=False)  # a script's text is raw: the hash covers it as written
        self.scripts: list[str] = []
        self._inside = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        # HTMLParser lowercases tag and attribute names, so `SRC=` and `src = "…"` count as a src too.
        if tag == "script" and not any(name == "src" for name, _ in attrs):
            self._inside = True
            self.scripts.append("")

    def handle_endtag(self, tag: str) -> None:
        if tag == "script":
            self._inside = False

    def handle_data(self, data: str) -> None:
        if self._inside:
            self.scripts[-1] += data


def inline_scripts(page: str) -> list[str]:
    parser = InlineScripts()
    parser.feed(page)
    parser.close()
    return parser.scripts


def script_hash(source: str) -> str:
    """A script's CSP source: `'sha256-<base64>'` of its exact text."""
    return f"'sha256-{base64.b64encode(hashlib.sha256(source.encode()).digest()).decode()}'"


def script_sources(csp: str) -> list[str]:
    directive = next(part.strip() for part in csp.split(";") if part.strip().startswith("script-src "))
    return directive.split()[1:]


def test_the_csp_allows_the_splash_script_by_its_hash_and_no_other_inline_script():
    page = (REPO / "web" / "index.html").read_text(encoding="utf-8")
    inline = inline_scripts(page)
    assert len(inline) == 1, "web/index.html has one inline script, the splash's"
    assert script_hash(inline[0]) == web.SPLASH_SCRIPT, f"update SPLASH_SCRIPT to {script_hash(inline[0])}"
    assert script_sources(web.CSP) == ["'self'", web.SPLASH_SCRIPT]
    for other in ("alert(1)", inline[0] + " ", inline[0].replace("hz.splash", "hz.other")):
        assert script_hash(other) not in web.CSP
    assert inline_scripts('<script SRC="/a.js"></script><script src = "/b.js"></script><SCRIPT type=x>y</SCRIPT>') == [
        "y"
    ]
    assert not any(source in web.CSP for source in ("'unsafe-hashes'", "'strict-dynamic'", "'nonce-"))


def test_the_built_page_keeps_the_splash_script_as_written():
    built = web.STATIC / "index.html"
    if not built.is_file():
        pytest.skip("the web app isn't built (make web-build)")
    inline = inline_scripts(built.read_text(encoding="utf-8"))
    assert [script_hash(source) for source in inline] == [web.SPLASH_SCRIPT], "the build is stale: make web-build"


def test_caching_api_answers_never_and_hashed_assets_forever(client):
    assert client.get("/api/notes/title", headers=AUTH).headers["Cache-Control"] == "no-store"
    assert "immutable" in client.get("/assets/app-1234.js").headers["Cache-Control"]
    assert client.get("/").headers["Cache-Control"] == "no-store"


# The page's own scripts and styles, packed once by the build (web/src/pwa/packed.ts): sent as they are to a browser
# that takes Brotli. The packed bytes are made up here: hz only passes them on.
PLAIN, PACKED = b"console.log('hz');" * 100, b"packed by the build"


@pytest.fixture
def packed(static, client):
    (static / "compressed").mkdir()
    (static / "assets" / "app-5678.js").write_bytes(PLAIN)
    (static / "compressed" / "app-5678.js.br").write_bytes(PACKED)
    return lambda method="GET", path="/assets/app-5678.js", **headers: client.request(
        method, path, headers={name.replace("_", "-"): value for name, value in headers.items()}
    )


@pytest.mark.parametrize("accept", ["br", "gzip, deflate, br", "gzip;q=0.5, BR;q=0.9, zstd"])
@pytest.mark.parametrize("method", ["GET", "HEAD"])
def test_a_browser_that_takes_brotli_gets_the_file_the_build_packed(packed, method, accept):
    response = packed(method, accept_encoding=accept)
    assert response.status_code == 200
    assert response.headers["Content-Encoding"] == "br"
    assert response.headers["Content-Length"] == str(len(PACKED))
    assert response.headers["Vary"] == "Accept-Encoding"
    assert response.headers["Content-Type"] == "text/javascript; charset=utf-8"
    assert response.headers["Content-Security-Policy"] == web.CSP
    assert "immutable" in response.headers["Cache-Control"]
    assert response.content == (PACKED if method == "GET" else b"")


@pytest.mark.parametrize("accept", ["", "identity", "gzip, deflate", "br;q=0, gzip", "br; q=0.0", "br;q=nonsense"])
def test_every_other_client_gets_the_plain_file(packed, accept):
    response = packed(accept_encoding=accept)
    assert response.content == PLAIN
    assert "Content-Encoding" not in response.headers
    assert response.headers["Vary"] == "Accept-Encoding"
    assert response.headers["Accept-Ranges"] == "bytes"


def test_a_file_without_a_packed_one_is_plain_for_everybody(packed):
    response = packed(path="/assets/app-1234.js", accept_encoding="br")
    assert response.text == "console.log('hz')"
    assert "Content-Encoding" not in response.headers


def test_each_form_has_its_own_etag_and_a_304(packed):
    tags = {}
    for accept in ("br", "gzip"):
        tags[accept] = packed(accept_encoding=accept).headers["ETag"]
        same = packed(accept_encoding=accept, if_none_match=tags[accept])
        assert (same.status_code, same.content) == (304, b"")
        assert same.headers["ETag"] == tags[accept]
        assert same.headers["Vary"] == "Accept-Encoding"
    assert tags["br"] != tags["gzip"]
    assert packed(accept_encoding="gzip", if_none_match=tags["br"]).content == PLAIN


def test_a_part_is_always_a_part_of_the_plain_file(packed):
    part = packed(accept_encoding="br", range="bytes=0-9")
    assert (part.status_code, part.content) == (206, PLAIN[:10])
    assert part.headers["Content-Range"] == f"bytes 0-9/{len(PLAIN)}"
    # What a client holds of the packed form is no start of the plain one: it gets the whole file.
    held = packed(accept_encoding="br").headers["ETag"]
    whole = packed(accept_encoding="br", range="bytes=10-", if_range=held)
    assert (whole.status_code, whole.content) == (200, PLAIN)


@pytest.mark.parametrize("name", ["a%00b.js", "%00", *("a" * length + ".js" for length in (247, 250, 252, 253, 300))])
@pytest.mark.parametrize("signed_in", [True, False])
@pytest.mark.parametrize("accept", ["br", "identity"])
def test_a_name_no_file_can_have_is_not_found_for_everybody(packed, name, signed_in, accept):
    headers = AUTH if signed_in else {}
    assert packed(path=f"/assets/{name}", accept_encoding=accept, **headers).status_code == 404


def test_the_packed_files_have_no_address_of_their_own(packed, static):
    assert PACKED not in packed(path="/compressed/app-5678.js.br").content  # a route of the app, so its page
    assert packed(path="/assets/app-5678.js.br").status_code == 404
    (static.parent / "secret.br").write_bytes(b"outside")
    for path in ("/assets/../../secret", "/assets/%2e%2e/%2e%2e/secret", "/assets/..%2f..%2fsecret"):
        assert b"outside" not in packed(path=path, accept_encoding="br").content


def test_the_built_app_has_its_packed_files():
    built = REPO / "src/heinzel/heads/web/static"
    if not (built / "index.html").is_file():
        pytest.skip("the web app isn't built here; the test-web lane runs `make web-build` first")
    names = {file.name.removesuffix(".br") for file in (built / "compressed").iterdir()}
    assert any(name.endswith(".js") for name in names), "the build is stale: make web-build"
    assert names <= {file.name for file in (built / "assets").iterdir()}


def test_the_app_is_served_at_every_route_it_has(client):
    for path in ("/", "/doctor", "/contracts/me%3Aweekly-digest", "/settings?q=hz"):
        response = client.get(path)
        assert response.status_code == 200
        assert "<div id=root>" in response.text
    assert client.get("/favicon.svg").text == "<svg/>"


def test_no_file_outside_the_app_is_served(client):
    for path in ("/../secret.txt", "/%2e%2e/secret.txt", "/assets/../../secret.txt"):
        assert "outside" not in client.get(path).text


def test_the_api_alone_serves_no_pages(kernel):
    client = TestClient(web.build(kernel, port=8000, token=TOKEN, static=None), base_url=BASE)
    assert client.get("/api/notes/title", headers=AUTH).json() == "Weekly"
    assert client.get("/").status_code == 404


def test_an_installation_without_the_built_app_says_how_to_build_it(kernel, tmp_path):
    with pytest.raises(HeinzelError, match="make web-build"):
        web.build(kernel, port=8000, token=TOKEN, static=tmp_path)


def test_the_openapi_document_is_behind_the_token_and_the_cdn_docs_are_off(client):
    assert client.get("/api/openapi.json").status_code == 401
    assert client.get("/api/openapi.json", headers=AUTH).json()["paths"]["/notes/private"]
    assert client.get("/api/docs", headers=AUTH).status_code == 404


# What the web head must never expose, whatever its token (ADR 0039): money or unattended work, interactive steps.
NEVER_ON_THE_WEB = {
    "heinzel_wake",
    "system_daemon_tick",
    "system_credential_set",
    "system_credential_remove",
    "system_plugin_new",
}


def test_the_web_head_exposes_what_the_token_protects_and_never_what_spends_or_asks(kernel):
    names = {item.name for item in exposed(kernel, web.HEAD)}
    assert not names & NEVER_ON_THE_WEB
    # Installing/removing the daemon is available to the person in confirmed Settings actions,
    # while the chat policy still refuses an agent-proposed persistence change.
    assert {"system_daemon_install", "system_daemon_uninstall"} <= names
    assert {"org_show", "heinzel_discover", "system_runner_ask", "notes_private"} <= names


def test_the_rest_head_keeps_its_set_and_its_lack_of_a_token(kernel):
    names = {item.name for item in exposed(kernel, api.HEAD)}
    assert not names & {"org_show", "heinzel_discover", "system_runner_ask", "notes_private"}
    assert operate("api", kernel, "notes.title").payload == "Weekly"
    with pytest.raises(OperationNotExposedError):
        operate("api", kernel, "notes.private")


# Gzip for a view's assets and its source's answer, an ETag with 304 for the assets only, and nothing else (ADR 0094).
GZIP = {"Accept-Encoding": "gzip"}
ROWS = [{"name": f"picture {index}", "caption": "a quiet harbour at dawn " * 3} for index in range(60)]


@pytest.fixture
def view_served(tmp_path: Path) -> tuple[TestClient, dict[str, str]]:
    bundle = tmp_path / "bundle"
    bundle.mkdir()
    (bundle / "index.js").write_text("export default sdk => () => null;\n" * 200, encoding="utf-8")
    (bundle / "tiny.css").write_text(".a{color:red}", encoding="utf-8")
    (bundle / "pic.png").write_bytes(b"\x89PNG\r\n\x1a\n" + bytes(range(256)) * 20)
    module = Module("served", "Ships a view.")

    @module.operation(read_only=True)
    def read() -> list[dict[str, str]]:
        """The pictures for the view."""
        return ROWS

    @module.operation(read_only=True)
    def broken() -> int:
        """A source that fails."""
        problem = "not today"
        raise HeinzelError(problem)

    module.view(bundle, abi=1, name="inspector", source="read", title="Inspector", fallback="Use the CLI.")
    module.view(bundle, abi=1, name="failing", source="broken", title="Failing", fallback="Use the CLI.")
    origin = Origin(distribution="heinzel-served", version="1.0.0", builtin=False)
    kernel = Kernel(records=[*boot().modules, ModuleRecord(qualname="served", module=module, origin=origin)])
    client = TestClient(web.build(kernel, port=8000, token=TOKEN, static=None), base_url="http://127.0.0.1:8000")
    entries = {e["id"]: e for e in client.get("/api/system/ui/views", headers=AUTH).json()}
    entry = entries["served:inspector"]
    base = entry["bundle"].rsplit("/", 1)[0]
    return client, {
        "source": "/api" + entry["source"]["path"],
        "broken": "/api" + entries["served:failing"]["source"]["path"],
        "asset": entry["bundle"],
        "base": base,
    }


def test_a_view_source_is_gzipped_and_keeps_no_store_without_an_etag(
    view_served: tuple[TestClient, dict[str, str]],
) -> None:
    client, urls = view_served
    answer = client.get(urls["source"], headers=AUTH | GZIP)
    assert answer.status_code == 200
    assert answer.json() == ROWS
    assert answer.headers["content-encoding"] == "gzip"
    assert int(answer.headers["content-length"]) < len(answer.content)
    assert answer.headers["cache-control"] == "no-store"  # an authenticated read is never written to disk (ADR 0039)
    assert "etag" not in answer.headers
    assert "Accept-Encoding" in answer.headers["vary"]
    plain = client.get(urls["source"], headers=AUTH | {"Accept-Encoding": "identity"})
    assert "content-encoding" not in plain.headers
    refused = client.get(urls["source"], headers=AUTH | {"Accept-Encoding": "gzip;q=0"})
    assert "content-encoding" not in refused.headers
    assert client.get(urls["source"], headers=AUTH | {"If-None-Match": "*"}).status_code == 200


def test_other_api_answers_a_query_a_failure_or_no_token_are_untouched(
    view_served: tuple[TestClient, dict[str, str]],
) -> None:
    client, urls = view_served
    refused = client.get(urls["source"], headers=GZIP)
    assert refused.status_code == 401
    assert "content-encoding" not in refused.headers
    reflected = client.get(urls["source"] + "?echo=x", headers=AUTH | GZIP)  # input beside the answer: BREACH
    assert "content-encoding" not in reflected.headers
    listed = client.get("/api/system/ui/views", headers=AUTH | GZIP)  # not a view source
    assert "content-encoding" not in listed.headers
    assert listed.headers["cache-control"] == "no-store"
    failed = client.get(urls["broken"], headers=AUTH | GZIP)
    assert failed.status_code != 200
    assert "content-encoding" not in failed.headers
    assert client.head(urls["source"], headers=AUTH | GZIP).status_code == 405  # HEAD is not routed today


def test_view_assets_get_an_etag_and_a_304_and_gzip_above_a_kilobyte(
    view_served: tuple[TestClient, dict[str, str]],
) -> None:
    client, urls = view_served
    script = client.get(urls["asset"], headers=GZIP)
    assert script.headers["content-encoding"] == "gzip"
    assert int(script.headers["content-length"]) < len(script.content)
    zipped = script.headers["etag"]
    plain = client.get(urls["asset"], headers={"Accept-Encoding": "identity"}).headers["etag"]
    assert zipped != plain
    for named in (zipped, f"W/{zipped}", f'"other", {zipped}', "*"):
        again = client.get(urls["asset"], headers=GZIP | {"If-None-Match": named})
        assert again.status_code == 304
        assert again.content == b""
    # A client that stored the identity answer and now asks with gzip: the 304 carries the tag that matched.
    assert client.get(urls["asset"], headers=GZIP | {"If-None-Match": plain}).headers["etag"] == plain
    assert client.get(urls["asset"], headers=GZIP | {"If-None-Match": '"other"'}).status_code == 200
    tiny = client.get(urls["base"] + "/tiny.css", headers=GZIP)
    assert "content-encoding" not in tiny.headers
    assert "etag" in tiny.headers
    picture = client.get(urls["base"] + "/pic.png", headers=GZIP)
    assert "content-encoding" not in picture.headers
    assert client.get(urls["base"] + "/pic.png", headers={"If-None-Match": picture.headers["etag"]}).status_code == 304
    ranged = client.get(urls["asset"], headers=GZIP | {"Range": "bytes=0-9"})
    assert "content-encoding" not in ranged.headers


def test_a_large_body_and_an_event_stream_pass_through_unbuffered() -> None:
    app = FastAPI()
    sent: list[str] = []

    async def events():
        for index in range(3):
            sent.append(f"event {index}")
            yield f"data: {'x' * 2048}\n\n"

    @app.get("/api/feed")
    def stream() -> StreamingResponse:
        return StreamingResponse(events(), media_type="text/event-stream")

    @app.get("/plugin-assets/big.js")
    def big() -> Response:
        return Response(b"x" * (MAX_BODY + 1), media_type="text/javascript")

    app.add_middleware(ViewCompression, sources=lambda: frozenset({"/api/feed"}))
    client = TestClient(app)
    with client.stream("GET", "/api/feed", headers=GZIP) as answer:
        first = next(answer.iter_raw())
        assert "content-encoding" not in answer.headers
        assert len(sent) < 3  # the first event arrived before the last was made
        assert first.startswith(b"data: ")
    large = client.get("/plugin-assets/big.js", headers=GZIP)
    assert "content-encoding" not in large.headers
    assert "etag" not in large.headers


def test_two_requests_that_miss_the_asset_cache_at_once_count_once() -> None:
    import anyio
    import httpx

    body = ("export const a = " + repr("lorem ipsum " * 40000) + ";\n").encode()  # above OFF_LOOP: a thread each
    app = FastAPI()

    @app.get("/plugin-assets/a.js")
    def asset() -> Response:
        return Response(body, media_type="text/javascript")

    middleware = ViewCompression(app, sources=frozenset)

    async def both() -> list[httpx.Response]:
        transport = httpx.ASGITransport(app=middleware)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            answers: list[httpx.Response] = []

            async def one() -> None:
                answers.append(await client.get("/plugin-assets/a.js", headers=GZIP))

            async with anyio.create_task_group() as group:
                group.start_soon(one)
                group.start_soon(one)
            return answers

    answers = anyio.run(both)
    assert [answer.status_code for answer in answers] == [200, 200]
    packed = [entry[1] for entry in middleware._packed.values()]
    assert len(packed) == 1
    assert middleware._packed_bytes == len(packed[0] or b"")

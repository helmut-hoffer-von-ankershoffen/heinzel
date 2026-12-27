"""An unknown provider contributes every common surface against a plugin-free core."""

import hashlib
import json

import anyio
import pytest
from fastapi.testclient import TestClient
from mcp import Client

from heinzel import (
    DetailLine,
    LiveClock,
    MetricWidget,
    Module,
    Navigate,
    NoticeKind,
    Notifications,
    ServiceContract,
    StatusItem,
    StatusMeter,
)
from heinzel.heads import mcp, web
from heinzel.modules.system.ui import UiService
from heinzel.testing.heads import OperationNotExposedError, operate

pytestmark = pytest.mark.integration
TOKEN = "synthetic-plugin-contract-test-session"
AUTH = {"Authorization": f"Bearer {TOKEN}"}


@pytest.fixture(params=["sprocket", "unforeseen"])
def provider(request, tmp_path):
    module = Module(request.param, "A provider core has never heard of.")

    @module.operation
    def read() -> int:
        """Read the provider's value."""
        return 7

    @module.operation(read_only=False, private=True, heads={"cli", "mcp", "web"})
    def publish(notifications: Notifications) -> str:
        """Publish one notice through the ordinary notification policy."""
        notice = notifications.emit(
            NoticeKind.PLUGIN, "A provider notice", route="/", command="hz system info", key="synthetic:notice"
        )
        return notice.title if notice else "Off"

    @module.status(source="read", order=123, slots={"footer": True, "sidebar": True})
    def value(number: int) -> StatusItem:
        return StatusItem(
            text=f"Value {number}",
            presentation="ticker",
            meters=[StatusMeter(label="Capacity", value=70, tone="ok")],
            segments=[DetailLine(text="Here", live=LiveClock(zone="UTC"))],
        )

    @module.widget(source="read", order=124)
    def today(number: int) -> MetricWidget:
        return MetricWidget(label="Provider value", value=str(number))

    module.action(
        "inspect",
        label="Inspect provider",
        icon="globe",
        effect=Navigate(path=f"/?panel={module.name}:inspector"),
        order=125,
    )
    module.nav(title="Provider", icon="globe", sidebar=Navigate(path=f"/?panel={module.name}:inspector"), order=126)
    bundle = tmp_path / module.name
    bundle.mkdir()
    (bundle / "index.js").write_text("export default sdk => () => sdk.React.createElement('p', null, 'Plugin view');")
    (bundle / "style.css").write_text(".provider { color: inherit; }")
    module.view(bundle, abi=1, name="inspector", source="read", title="Inspector", fallback="Use the CLI.", order=127)
    return module


def test_unknown_provider_operations_have_cli_mcp_and_api_parity(make_kernel, provider):
    kernel = make_kernel(builtins=True, **{provider.name: provider})
    output = operate("cli", kernel, f"{provider.name}.read")
    assert output.status == 0, output.detail
    assert output.payload == 7
    assert operate("api", kernel, f"{provider.name}.read").payload == 7

    async def invoke():
        async with Client(mcp.build(kernel)) as client:
            answer = await client.call_tool(f"{provider.name}_read")
            assert not answer.is_error
            return json.loads(answer.content[0].text)

    assert anyio.run(invoke) == 7


def test_unknown_provider_contributes_widgets_notices_status_navigation_and_view(make_kernel, provider):
    kernel = make_kernel(builtins=True, **{provider.name: provider})
    ui = kernel.resolve(UiService)
    status = next(entry for entry in ui.status() if entry.module == provider.name)
    assert status.order == 123
    assert status.item.meters[0].value == 70
    assert status.item.segments[0].live.zone == "UTC"
    assert next(entry for entry in ui.widgets() if entry.module == provider.name).widget.value == "7"
    assert next(entry for entry in ui.actions() if entry.module == provider.name).order == 125
    assert next(entry for entry in ui.navigation() if entry.module == provider.name).order == 126
    view = ui.views()[0]
    assert (view.id, view.order, view.problem) == (f"{provider.name}:inspector", 127, None)
    assert view.source.path == f"/{provider.name}/read"
    output = operate("cli", kernel, f"{provider.name}.publish")
    assert output.status == 0, output.detail
    assert output.payload == "A provider notice"
    assert kernel.resolve(Notifications).recent()[0].kind is NoticeKind.PLUGIN


def test_only_active_unchanged_installed_assets_are_served(make_kernel, provider):
    kernel = make_kernel(builtins=True, **{provider.name: provider})
    client = TestClient(web.build(kernel, port=8000, token=TOKEN, static=None), base_url="http://127.0.0.1:8000")
    assert client.get("/api/system/ui/views").status_code == 401
    entry = client.get("/api/system/ui/views", headers=AUTH).json()[0]
    assert client.get(entry["bundle"]).headers["content-type"].startswith("text/javascript")
    assert client.get(entry["styles"][0]).headers["content-type"].startswith("text/css")
    assert client.get(entry["bundle"], headers={"Host": "elsewhere.example"}).status_code == 403
    assert client.get("/plugin-sdk/v1/react.js").status_code == 200
    assert client.get("/plugin-sdk/v1/missing.js").status_code == 404
    directory = next(
        let.directory for let in provider.lets if getattr(let, "source", None) == "read" and hasattr(let, "directory")
    )
    (directory / "index.js").write_text("changed after discovery")
    assert client.get(entry["bundle"]).status_code == 404
    absent = TestClient(
        web.build(make_kernel(builtins=True), port=8000, token=TOKEN, static=None), base_url="http://127.0.0.1:8000"
    )
    assert absent.get(entry["bundle"]).status_code == 404
    disabled = make_kernel(
        builtins=True,
        settings_=kernel.settings.model_copy(update={"disabled_modules": [provider.name]}),
        **{provider.name: provider},
    )
    assert disabled.resolve(UiService).views() == []


def test_incompatible_view_does_not_break_the_python_plugin(make_kernel, provider):
    view = next(let for let in provider.lets if hasattr(let, "abi"))
    provider._lets.remove(view)
    provider.view(view.directory, abi=999, name=view.name, source=view.source, title=view.title, fallback=view.fallback)
    kernel = make_kernel(builtins=True, **{provider.name: provider})
    entry = kernel.resolve(UiService).views()[0]
    assert entry.problem
    assert entry.bundle is None
    assert entry.source is None
    assert operate("cli", kernel, f"{provider.name}.read").payload == 7


class ReadingContract(ServiceContract):
    """An implementation-free interface, as shipped by an SDK or neutral contract package."""

    def value(self) -> int:
        """Read a provider value."""
        raise NotImplementedError


@pytest.mark.parametrize("provider_name", ["source-a", "source-b"])
def test_plugins_consume_an_interface_without_importing_its_provider(make_kernel, provider_name):
    provider = Module(provider_name, "An interchangeable implementation.")
    consumer = Module("consumer", "Depends on a contract, never a provider.")

    class Reading(ReadingContract):
        def value(self) -> int:
            return 42

    provider.service(ReadingContract, Reading)

    @consumer.operation
    def read(source: ReadingContract) -> int:
        """Read through the public interface."""
        return source.value()

    kernel = make_kernel(builtins=True, consumer=consumer, **{provider_name: provider})
    result = operate("cli", kernel, "consumer.read")
    assert result.status == 0, result.detail
    assert result.payload == 42
    # The same core works with neither implementation nor its consumer installed.
    assert make_kernel(builtins=True).modules


@pytest.mark.parametrize("route", ["/settings", "/today", "/plugins/another/inspector", "/plugins/{owner}/inspector"])
def test_page_views_can_only_claim_their_owned_route(make_kernel, provider, route):
    view = next(let for let in provider.lets if hasattr(let, "abi"))
    provider._lets.remove(view)
    route = route.format(owner=provider.name)
    provider.view(
        view.directory,
        abi=1,
        name=view.name,
        source=view.source,
        title=view.title,
        fallback=view.fallback,
        slot="page",
        route=route,
    )
    kernel = make_kernel(builtins=True, **{provider.name: provider})
    entry = kernel.resolve(UiService).views()[0]
    if route == f"/plugins/{provider.name}/inspector":
        assert entry.problem is None
        assert entry.bundle
    else:
        assert "owned" in entry.problem
        assert entry.bundle is None
    assert kernel.invoke(next(let for let in provider.lets if getattr(let, "name", "") == "read")) == 7


def _contract_consumer(indirect, annotated):
    from typing import Annotated

    from pydantic import Field

    contract_type = (
        Annotated[ReadingContract, Field(description="Required public interface.")] if annotated else ReadingContract
    )
    consumer = Module("consumer", "Uses an optional installed provider through its required public contract.")

    class ConsumerService:
        def __init__(self, source: contract_type):
            self.source = source

    consumer.service(ConsumerService)
    if indirect:

        @consumer.operation
        def dependent(service: ConsumerService) -> int:
            """Use a service that in turn needs the public contract."""
            return service.source.value()
    else:

        @consumer.operation
        def dependent(source: contract_type) -> int:
            """Use the required public contract directly."""
            return source.value()

    @consumer.operation
    def healthy() -> str:
        """Remain usable without a provider."""
        return "ready"

    return consumer, dependent


@pytest.mark.parametrize("state", ["absent", "disabled", "replacement"])
@pytest.mark.parametrize("indirect", [False, True])
@pytest.mark.parametrize("annotated", [False, True])
def test_missing_or_disabled_contract_only_removes_dependent_operations(make_kernel, state, indirect, annotated):
    from heinzel import HeinzelError, Settings

    consumer, dependent = _contract_consumer(indirect, annotated)
    provider = Module("provider", "Provides a public contract.")
    replacement = Module("replacement", "An interchangeable public-contract implementation.")

    class Reading(ReadingContract):
        def value(self) -> int:
            return 42

    provider.service(ReadingContract, Reading)
    replacement.service(ReadingContract, Reading)

    modules = {"consumer": consumer}
    if state != "absent":
        modules["provider"] = provider
    if state == "replacement":
        modules["replacement"] = replacement
    settings = Settings(disabled_modules=frozenset({"provider"}))
    kernel = make_kernel(builtins=True, settings_=settings, **modules)
    present = state == "replacement"
    assert kernel.available(dependent) is present
    assert operate("api", kernel, "consumer.healthy").payload == "ready"
    assert operate("cli", kernel, "consumer.healthy").payload == "ready"
    for head in ("api", "cli"):
        if present:
            assert operate(head, kernel, "consumer.dependent").status == (200 if head == "api" else 0)
        else:
            with pytest.raises(OperationNotExposedError):
                operate(head, kernel, "consumer.dependent")

    async def tools():
        async with Client(mcp.build(kernel)) as client:
            names = {tool.name for tool in (await client.list_tools()).tools}
            assert ("consumer_dependent" in names) is present
            result = await client.call_tool("consumer_healthy")
            assert not result.is_error
            assert result.content[0].text == "ready"

    anyio.run(tools)
    if not present:
        with pytest.raises(HeinzelError, match="No module provides ReadingContract"):
            kernel.call(dependent)


def _picture_view(make_kernel, tmp_path, files):
    module = Module("gallery", "A picture-rich plugin.")

    @module.operation
    def read() -> int:
        """Read the gallery's value."""
        return 7

    bundle = tmp_path / "gallery"
    bundle.mkdir(parents=True)
    (bundle / "index.js").write_text("export default sdk => () => null;")
    for name, content in files.items():
        (bundle / name).write_bytes(content)
    view = module.view(bundle, abi=1, name="wall", source="read", title="Wall", fallback="Use the CLI.")
    return make_kernel(builtins=True, gallery=module), view


@pytest.mark.parametrize(
    ("name", "media"),
    [
        ("a.jpg", "image/jpeg"),
        ("b.JPEG", "image/jpeg"),
        ("c.png", "image/png"),
        ("d.webp", "image/webp"),
        ("e.svg", "application/octet-stream"),  # an SVG can run script: never a picture here
        ("f.html", "application/octet-stream"),
        ("g.svg.jpg", "image/jpeg"),  # the last suffix alone counts: never parsed as SVG
        ("h.jpg.svg", "application/octet-stream"),
        ("i.html.png.txt", "application/octet-stream"),
        ("J.JS", "text/javascript"),
    ],
)
def test_view_pictures_are_sent_as_their_type_and_never_sniffed(make_kernel, tmp_path, name, media):
    kernel, view = _picture_view(make_kernel, tmp_path, {name: b"\x00picture bytes"})
    client = TestClient(web.build(kernel, port=8000, token=TOKEN, static=None), base_url="http://127.0.0.1:8000")
    entry = next(e for e in client.get("/api/system/ui/views", headers=AUTH).json() if e["id"] == "gallery:wall")
    answer = client.get(entry["bundle"].removesuffix("index.js") + name)
    assert answer.status_code == 200
    assert answer.headers["content-type"].partition(";")[0] == media
    assert answer.headers["x-content-type-options"] == "nosniff"
    assert view.fingerprint in entry["bundle"]


def test_a_picture_rich_view_fits_400_files_and_24_mib_and_no_more(make_kernel, tmp_path):
    picture = b"\xff\xd8" + b"\x00" * 61_000  # 399 of them and the entry: 400 files, about 23.2 MiB
    kernel, view = _picture_view(make_kernel, tmp_path, {f"p{index:03}.jpg": picture for index in range(399)})
    assert view.diagnostic is None
    assert len(view.files) == 400
    entry = kernel.resolve(UiService).views()[0]
    assert entry.problem is None
    over, _ = _picture_view(make_kernel, tmp_path / "more", {f"p{index:03}.jpg": b"x" for index in range(400)})
    assert over.resolve(UiService).views()[0].problem is not None  # 401 files
    big = b"\x00" * (4 * 1024 * 1024)  # 7 files of 4 MiB: 28 MiB
    heavy, _ = _picture_view(make_kernel, tmp_path / "heavy", {f"h{index}.png": big for index in range(7)})
    assert heavy.resolve(UiService).views()[0].problem is not None


def test_the_total_limit_is_24_mib_to_the_byte(make_kernel, tmp_path):
    entry = len(b"export default sdk => () => null;")
    room = 24 * 1024 * 1024 - entry
    files = {f"p{index}.png": b"\x00" * (4 * 1024 * 1024) for index in range(5)}
    files["last.png"] = b"\x00" * (room - 5 * 4 * 1024 * 1024)
    _, view = _picture_view(make_kernel, tmp_path / "exact", files)
    assert view.diagnostic is None
    files["last.png"] += b"\x00"
    _, over = _picture_view(make_kernel, tmp_path / "over", files)
    assert over.diagnostic is not None


def test_a_refused_bundle_is_never_read_for_a_request(make_kernel, tmp_path, monkeypatch):
    from heinzel.kernel.look import _views

    monkeypatch.setattr(_views, "MAX_VIEW_TOTAL", 64)  # over the total: refused only after reading files
    kernel, refused = _picture_view(make_kernel, tmp_path, {"p.jpg": b"x" * 64})
    assert refused.diagnostic is not None
    reads: list[str] = []
    real = _views.read_bundle_file
    monkeypatch.setattr(_views, "read_bundle_file", lambda root, name: reads.append(name) or real(root, name))
    client = TestClient(web.build(kernel, port=8000, token=TOKEN, static=None), base_url="http://127.0.0.1:8000")
    for path in ("/plugin-assets/gallery/wall/" + "0" * 64 + "/index.js", "/plugin-assets/other/view/f/index.js"):
        assert client.get(path).status_code == 404
    assert reads == []  # neither the asking request nor another view's re-reads the refused bundle
    assert refused.prepared() is refused
    (refused.directory / "q.jpg").write_bytes(b"y" * 64)  # the folder changes, the bundle stays refused
    for _ in range(3):
        assert client.get("/plugin-assets/gallery/wall/" + "0" * 64 + "/index.js").status_code == 404
    assert len(reads) <= 3  # read again once after the change, not on every request
    reads.clear()
    assert client.get("/plugin-assets/gallery/wall/" + "0" * 64 + "/index.js").status_code == 404
    assert reads == []


def test_a_tree_of_many_folders_is_refused_while_walking(tmp_path):
    from heinzel import ViewLet

    bundle = tmp_path / "crowded"
    bundle.mkdir()
    (bundle / "index.js").write_text("export default sdk => () => null;")
    for index in range(401):
        (bundle / f"d{index:03}").mkdir()
    view = ViewLet(name="wall", directory=bundle, source="read", title="Wall", fallback="Use the CLI.")
    assert view.diagnostic is not None


# Films: `media-src 'self'`, mp4 only, bounded, with byte ranges (ADR 0039, 0094).
FILM_BASE = "http://127.0.0.1:8000"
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


def _client(kernel, base_url=FILM_BASE):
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
    # The page alone may frame, and only a page of this origin that allows it: the shut-in one of a widget (ADR 0238).
    assert web.page_csp(make_kernel(builtins=True)) == f"{web.STRICT}; frame-src 'self'; {web.MEDIA_SELF}"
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


def test_large_film_revalidates_before_answering_a_range(make_kernel, tmp_path):
    film = b"x" * (4 * MIB + 1)
    client = _client(_film_view(make_kernel, tmp_path, {"clip.mp4": film}))
    url = _base(client) + "clip.mp4"
    first = client.get(url, headers={"Range": "bytes=0-1"})
    assert (first.status_code, first.content) == (206, b"xx")
    tag = first.headers["etag"]
    for conditional in ({"If-None-Match": tag}, {"If-None-Match": f"W/{tag}", "Range": "bytes=99-100"}):
        response = client.get(url, headers=conditional)
        assert (response.status_code, response.content, response.headers["etag"]) == (304, b"", tag)
    (tmp_path / "gallery" / "clip.mp4").write_bytes(b"y" * len(film))
    assert client.get(url, headers={"If-None-Match": tag}).status_code == 404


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

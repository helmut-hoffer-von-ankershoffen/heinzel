"""An unknown provider contributes every common surface against a plugin-free core."""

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

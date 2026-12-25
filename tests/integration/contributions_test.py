"""Contributions end to end (ADR 0056): the CLI and the web head list them, the REST head never does.

The built-in ones are enough: the daemon's status item and the org agenda's, which degrades without a calendar.
"""

import importlib
import sys
from pathlib import Path
from typing import Annotated

import pytest
from fastapi.testclient import TestClient
from pydantic import Field

from heinzel import DetailLine, Kernel, Module, RunOperation, StatusItem, WidgetAction
from heinzel.heads import web
from heinzel.kernel import ModuleRecord, Origin, boot, plugin_icons
from heinzel.testing.heads import OperationNotExposedError, operate

pytestmark = pytest.mark.integration

TOKEN = "s3ssion-token-for-tests"
AUTH = {"Authorization": f"Bearer {TOKEN}"}


@pytest.fixture
def kernel() -> Kernel:
    return boot()


def hz(kernel: Kernel, operation: str, **arguments: object) -> tuple[int, object]:
    result = operate("cli", kernel, operation, **arguments)
    return result.status, result.detail if result.status else result.payload


def test_the_cli_lists_the_built_in_status_items_with_their_slots(kernel):
    code, entries = hz(kernel, "system.ui.status")
    assert code == 0
    by_id = {entry["id"]: entry for entry in entries}  # type: ignore[union-attr]
    assert by_id["system.daemon:daemon"]["item"]["text"] == "Background service not installed"
    assert by_id["system.daemon:daemon"]["slots"] == {"footer": True}
    agenda = by_id["org:meeting"]
    # Optional: without a usable calendar it degrades, never fails. Which one depends on the installed plugins: none
    # bound, or the only calendar adapter bound by itself (ADR 0055) but not signed in.
    assert agenda["problem"] is None
    assert agenda["item"]["text"] in {"No calendar", "Calendar unavailable"}
    assert agenda["item"]["detail"][0]["tone"] == "warn"


def test_the_listing_runs_nothing_and_hide_writes_the_choice(kernel):
    code, listed = hz(kernel, "system.ui.list")
    assert code == 0
    assert {"id": "org:meeting", "module": "org", "kind": "status", "title": "Meeting"}.items() <= next(
        info
        for info in listed
        if info["id"] == "org:meeting"  # type: ignore[union-attr]
    ).items()
    code, after = hz(kernel, "system.ui.hide", item="org:meeting")
    assert code == 0
    assert next(info for info in after if info["id"] == "org:meeting")["slots"] == {"footer": False}  # type: ignore[union-attr]
    code, refused = hz(kernel, "system.ui.hide", item="org:meeting", slot="today")
    assert code == 1
    assert "org:meeting shows in footer" in str(refused)


def test_the_web_head_serves_them_behind_its_token(kernel):
    client = TestClient(web.build(kernel, port=8000, token=TOKEN, static=None), base_url="http://127.0.0.1:8000")
    assert client.get("/api/system/ui/status").status_code == 401
    answer = client.get("/api/system/ui/status", params={"item": "system.daemon:daemon"}, headers=AUTH)
    assert answer.status_code == 200
    (entry,) = answer.json()
    install = entry["item"]["actions"][0]["effect"]
    assert install["kind"] == "operation"  # the app runs it after a confirmation; it types nothing into a terminal
    assert install["call"]["path"] == "/system/daemon/install"
    assert install["call"]["command"] == "hz system daemon install"
    assert install["call"]["read_only"] is False
    assert client.get("/api/system/ui/actions", headers=AUTH).status_code == 200
    assert client.get("/api/system/ui/widgets", headers=AUTH).status_code == 200
    shown = client.post("/api/system/ui/hide", params={"item": "system.daemon:daemon"}, headers=AUTH)
    assert shown.status_code == 200
    assert client.get("/api/system/ui/status", params={"item": "nope"}, headers=AUTH).status_code == 400


def test_the_web_head_restores_a_slot_in_one_call(kernel):
    client = TestClient(web.build(kernel, port=8000, token=TOKEN, static=None), base_url="http://127.0.0.1:8000")
    assert client.post("/api/system/ui/restore", params={"slot": "footer"}).status_code == 401
    nothing_hidden = client.post("/api/system/ui/restore", headers=AUTH)
    assert nothing_hidden.status_code == 200
    assert client.post("/api/system/ui/hide", params={"item": "org:meeting"}, headers=AUTH).status_code == 200
    restored = client.post("/api/system/ui/restore", params={"slot": "footer"}, headers=AUTH)
    assert restored.status_code == 200
    assert next(info for info in restored.json() if info["id"] == "org:meeting")["slots"] == {"footer": True}
    assert client.post("/api/system/ui/restore", params={"slot": "nowhere"}, headers=AUTH).status_code == 422


def acme() -> Module:
    """A module whose status item offers a write the app runs only after the person confirms it."""
    module = Module("acme", "Acme reviews.")
    synced: list[bool] = []

    @module.operation
    def report() -> int:
        """Count the open reviews."""
        return len(synced)

    @module.operation(read_only=False)
    def sync(dry_run: Annotated[bool, Field(description="Only show.")] = False) -> int:
        """Sync the reviews."""
        synced.append(dry_run)
        return len(synced)

    @module.status(source="report")
    def reviews(count: int) -> StatusItem:
        return StatusItem(
            text=f"Synced {count} times",
            detail=[
                DetailLine(text="One waits", effect=RunOperation(operation="sync")),
                DetailLine(text="Rest is read"),
            ],
            actions=[
                WidgetAction(
                    label="Sync",
                    effect=RunOperation(
                        operation="sync",
                        arguments={"dry_run": True},
                        confirm="Sync the reviews now",
                        show_command=False,
                    ),
                )
            ],
        )

    return module


def test_a_confirmed_call_reaches_the_operation_the_server_named(make_kernel):
    client = TestClient(
        web.build(make_kernel(builtins=True, acme=acme()), port=8000, token=TOKEN, static=None),
        base_url="http://127.0.0.1:8000",
    )
    (entry,) = client.get("/api/system/ui/status", params={"item": "acme:reviews"}, headers=AUTH).json()
    call = entry["item"]["actions"][0]["effect"]["call"]
    assert call == {
        "method": "POST",
        "path": "/acme/sync",
        "query": {"dry_run": True},
        "body": None,
        "command": "hz acme sync --dry-run",
        "summary": "Sync the reviews.",
        "read_only": False,
        "confirm": "Sync the reviews now",
        "confirm_detail": None,
        "show_command": False,
        "saving": None,
        "saved": None,
        "not_saved": None,
        # A status item's write always asks in the dialog (ADR 0186).
        "consent": None,
        "consent_operation": None,
        "consent_plugin": None,
    }
    pressed, said = entry["item"]["detail"]
    assert pressed["effect"]["call"]["path"] == "/acme/sync"  # a line's press is the server's own call too
    assert pressed["effect"]["call"]["read_only"] is False
    assert said["effect"] is None
    assert client.post(f"/api{call['path']}", params=call["query"], headers=AUTH).json() == 1
    (entry,) = client.get("/api/system/ui/status", params={"item": "acme:reviews"}, headers=AUTH).json()
    assert entry["item"]["text"] == "Synced 1 times"


def test_the_rest_head_has_none_of_them(kernel):
    for path in ("status", "actions", "widgets", "list"):
        with pytest.raises(OperationNotExposedError):
            operate("api", kernel, f"system.ui.{path}")
    with pytest.raises(OperationNotExposedError):
        operate("api", kernel, "system.ui.hide", item="org:meeting")


def weather() -> Module:
    """A module whose merged Today card shows a graphic with compact rows and took over an older card's id."""
    from heinzel import GraphicRow, GraphicWidget, Timeline, TimelineSegment

    module = Module("weather", "Weather.")

    @module.operation
    def forecast() -> int:
        """The forecast."""
        return -3

    @module.widget(source="forecast", replaces=("forecast-today",))
    def weather_today(result: int) -> GraphicWidget:
        return GraphicWidget(
            label="Weather today",
            value=f"{result}°C",
            caption="Berlin",
            detail="Partly cloudy · feels like -7°C, wear a scarf",
            rows=[
                GraphicRow(label="Sun", icon="cloud-snow", icon_label="Snow", value="-4 to 0°C", detail="0% rain"),
                GraphicRow(
                    label="Mon",
                    value="-2 to 3°C",
                    hint="Dry and bright",
                    timeline=Timeline(
                        summary="Daylight 08:00 to 16:00; now 14:20",
                        segments=[TimelineSegment(start_minute=480, end_minute=960, kind="work")],
                        now_minute=860,
                    ),
                ),
            ],
        )

    return module


def test_a_graphic_with_rows_reads_the_same_on_the_cli_mcp_and_web_heads(make_kernel):
    kernel = make_kernel(builtins=True, weather=weather())
    payloads = {}
    for head in ("cli", "mcp", "web"):
        result = operate(head, kernel, "system.ui.widgets", item="weather:forecast-today")  # the old id
        assert result.status in {0, 200}, result.detail
        payload = result.payload
        # MCP wraps a list result as structured content's `result`.
        payloads[head] = payload["result"] if isinstance(payload, dict) and set(payload) == {"result"} else payload
    assert payloads["cli"] == payloads["mcp"] == payloads["web"]
    (entry,) = payloads["web"]  # type: ignore[misc]
    assert entry["id"] == "weather:weather-today"
    widget = entry["widget"]
    assert widget["detail"] == "Partly cloudy · feels like -7°C, wear a scarf"
    assert [row["label"] for row in widget["rows"]] == ["Sun", "Mon"]
    assert widget["rows"][0]["icon_label"] == "Snow"
    assert widget["rows"][1]["timeline"] == {
        "summary": "Daylight 08:00 to 16:00; now 14:20",
        "segments": [{"start_minute": 480, "end_minute": 960, "kind": "work"}],
        "now_minute": 860,
    }
    listed = operate("web", kernel, "system.ui.list").payload
    info = next(i for i in listed if i["module"] == "weather")  # type: ignore[union-attr]
    assert info["replaces"] == ["weather:forecast-today"]


def test_the_web_head_serves_a_plugin_icon_by_its_content_and_runs_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    package = tmp_path / "heinzel_served"
    (package / "icons").mkdir(parents=True)
    (package / "__init__.py").write_text(
        'from heinzel import Module\n\nmodule = Module("served", "Ships an icon.")\n', encoding="utf-8"
    )
    svg = b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 16 16"><rect width="16" height="16"/></svg>'
    (package / "icons" / "media.svg").write_bytes(svg)
    monkeypatch.syspath_prepend(str(tmp_path))
    importlib.invalidate_caches()
    try:
        declared = importlib.import_module("heinzel_served").module
        origin = Origin(distribution="heinzel-served", version="1.0.0", builtin=False)
        record = ModuleRecord(qualname="served", module=declared, origin=origin)
        kernel = Kernel(records=[*boot().modules, record])
        client = TestClient(web.build(kernel, port=8000, token=TOKEN, static=None), base_url="http://127.0.0.1:8000")
        url = plugin_icons.plugin_icon_url(kernel.modules, record, "media")
        assert url is not None
        answer = client.get(url)  # an <img> carries no token
        assert answer.status_code == 200
        assert answer.content == svg
        assert answer.headers["content-type"] == "image/svg+xml"
        assert answer.headers["content-security-policy"] == plugin_icons.ICON_CSP
        assert answer.headers["x-content-type-options"] == "nosniff"
        assert answer.headers["cache-control"] == "private, max-age=31536000, immutable"
        for other in (url.replace("/media/", "/other/"), url.replace("/served/", "/system/")):
            miss = client.get(other)
            assert miss.status_code == 404
            assert miss.headers["cache-control"] == "no-store"
        wrong_digest = client.get("/plugin-icons/served/media/" + "0" * 64 + ".svg")
        assert wrong_digest.status_code == 404
        assert wrong_digest.headers["cache-control"] == "no-store"
        assert client.get("/plugin-icons/served/..%2Fmedia/" + "0" * 64 + ".svg").status_code == 404
        (package / "icons" / "media.svg").write_bytes(svg.replace(b'"16"/>', b'"8"/>'))
        assert client.get(url).status_code == 404  # the URL names the content it was made for
    finally:
        sys.modules.pop("heinzel_served", None)


# A plugin view's assets (ADR 0094). Module scripts can't carry the session token, so `/plugin-assets` answers
# without it, behind the exact-origin guard alone: its content is public to whoever reaches the server. Its address
# names the content (a file whose digest changed is a 404), so a browser may keep it for good.
@pytest.fixture
def view_served(tmp_path: Path) -> tuple[TestClient, str, Path]:
    bundle = tmp_path / "bundle"
    bundle.mkdir()
    (bundle / "index.js").write_text("export default sdk => () => null;", encoding="utf-8")
    module = Module("served", "Ships a view.")

    @module.operation(read_only=True)
    def read() -> int:
        """A value for the view."""
        return 1

    view = module.view(bundle, abi=1, name="inspector", source="read", title="Inspector", fallback="Use the CLI.")
    origin = Origin(distribution="heinzel-served", version="1.0.0", builtin=False)
    kernel = Kernel(records=[*boot().modules, ModuleRecord(qualname="served", module=module, origin=origin)])
    client = TestClient(web.build(kernel, port=8000, token=TOKEN, static=None), base_url="http://127.0.0.1:8000")
    entry = next(e for e in client.get("/api/system/ui/views", headers=AUTH).json() if e["id"] == "served:inspector")
    assert entry["bundle"].endswith(f"/{view.fingerprint}/index.js")
    return client, entry["bundle"], bundle


def test_assets_answer_without_the_token_and_the_views_list_does_not(view_served: tuple[TestClient, str, Path]) -> None:
    client, url, _ = view_served
    assert client.get("/api/system/ui/views").status_code == 401  # what the views are stays behind the token
    assert client.get(url).status_code == 200  # an asset is read without sign-in: never put private data in one
    assert client.get(url, headers={"Origin": "https://elsewhere.example"}).status_code == 403
    assert client.get(url, headers={"Sec-Fetch-Site": "cross-site"}).status_code == 403


def test_a_fingerprinted_asset_is_kept_for_good_and_a_miss_is_not(view_served: tuple[TestClient, str, Path]) -> None:
    client, url, bundle = view_served
    answer = client.get(url)
    assert answer.headers["cache-control"] == "private, max-age=31536000, immutable"  # never a shared cache
    fingerprint = url.split("/")[-2]
    for refused in (
        url.replace("index.js", "other.js"),  # a name the bundle doesn't hold
        url.replace(fingerprint, "0" * 64),  # another content's address
    ):
        missing = client.get(refused)
        assert missing.status_code == 404
        assert missing.headers["cache-control"] == "no-store"
    assert client.get(url.replace(f"/{fingerprint}/", "//")).status_code == 404  # no fingerprint: no route
    (bundle / "index.js").write_text("export default 2;", encoding="utf-8")
    changed = client.get(url)  # the address names the content it was made for: a changed file is never served
    assert changed.status_code == 404
    assert changed.headers["cache-control"] == "no-store"

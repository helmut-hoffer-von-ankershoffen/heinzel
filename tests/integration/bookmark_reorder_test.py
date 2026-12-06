"""Reordering the navigation's bookmarks goes through the `move` operation on every head (owner 2026-12-06).

The web app moves an entry one step or by drag with `move` (a folder and the entry to put it before); the order is
kept by hz, so the CLI, the web head and a fresh read all see it.
"""

import json

import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from heinzel.heads import api
from heinzel.heads.cli import build

pytestmark = pytest.mark.integration

HEADERS = {"Authorization": "Bearer fixture-session"}
runner = CliRunner()


@pytest.fixture
def kernel(make_kernel, settings, tmp_path):
    owned = settings.model_copy(update={"data_dir": tmp_path / "data", "cache_dir": tmp_path / "cache"})
    return make_kernel(builtins=True, settings_=owned)


def order(items: list[dict]) -> list[str]:
    return [item["title"] for item in items]


def test_the_web_head_reorders_up_and_down_and_keeps_the_order(kernel):
    client = TestClient(api.build(kernel, head="web", token="fixture-session"), base_url="http://localhost")
    ids = {}
    for name in ("A", "B", "C"):
        answer = client.post(
            "/system/bookmark/add", params={"url": f"https://example.com/{name}", "title": name}, headers=HEADERS
        )
        assert answer.status_code == 200
        ids[name] = answer.json()["changed"]
    # Down one step: before the entry after the next one, as the sidebar sends it.
    moved = client.post("/system/bookmark/move", params={"entry": ids["A"], "before": ids["C"]}, headers=HEADERS)
    assert order(moved.json()["bookmarks"]) == ["B", "A", "C"]
    # Up one step, and to the end by leaving `before` out.
    moved = client.post("/system/bookmark/move", params={"entry": ids["C"], "before": ids["A"]}, headers=HEADERS)
    assert order(moved.json()["bookmarks"]) == ["B", "C", "A"]
    moved = client.post("/system/bookmark/move", params={"entry": ids["B"]}, headers=HEADERS)
    assert order(moved.json()["bookmarks"]) == ["C", "A", "B"]
    listing = client.get("/system/bookmark/list", headers=HEADERS)
    assert order(listing.json()["bookmarks"]) == ["C", "A", "B"]


def test_a_refused_reorder_changes_nothing_and_the_cli_sees_the_same_order(kernel):
    app = build(kernel)
    ids = []
    for name in ("A", "B"):
        result = runner.invoke(app, ["system", "bookmark", "add", f"https://example.com/{name}", "--json"])
        assert result.exit_code == 0, result.output
        ids.append(json.loads(result.output)["changed"])
    unknown = runner.invoke(app, ["system", "bookmark", "move", ids[0], "--before", "b-00000000", "--json"])
    assert unknown.exit_code != 0
    moved = runner.invoke(app, ["system", "bookmark", "move", ids[1], "--before", ids[0], "--json"])
    assert moved.exit_code == 0, moved.output
    assert [item["id"] for item in json.loads(moved.output)["bookmarks"]] == [ids[1], ids[0]]
    listing = runner.invoke(app, ["system", "bookmark", "list", "--json"])
    assert [item["id"] for item in json.loads(listing.output)["bookmarks"]] == [ids[1], ids[0]]

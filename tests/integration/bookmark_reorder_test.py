"""Reordering the navigation's bookmarks goes through the `move` operation on every head (owner 2026-12-06).

The web app moves an entry one step or by drag with `move` (a folder and the entry to put it before); the order is
kept by hz, so the CLI, the web head and a fresh read all see it.
"""

from typing import Any, cast

import pytest

from heinzel.testing.heads import Head, operate

pytestmark = pytest.mark.integration


@pytest.fixture
def kernel(make_kernel, settings, tmp_path):
    owned = settings.model_copy(update={"data_dir": tmp_path / "data", "cache_dir": tmp_path / "cache"})
    return make_kernel(builtins=True, settings_=owned)


def titles(payload: object) -> list[str]:
    return [item["title"] for item in cast("dict[str, Any]", payload)["bookmarks"]]


def ids_of(payload: object) -> list[str]:
    return [item["id"] for item in cast("dict[str, Any]", payload)["bookmarks"]]


def add(kernel, head: Head, name: str) -> str:
    result = operate(head, kernel, "system.bookmark.add", url=f"https://example.com/{name}", title=name)
    assert result.error_kind is None, result.detail
    return cast("dict[str, Any]", result.payload)["changed"]


@pytest.mark.parametrize("head", ["web", "cli"])
def test_a_head_reorders_up_and_down_and_keeps_the_order(kernel, head):
    ids = {name: add(kernel, head, name) for name in ("A", "B", "C")}
    # Down one step: before the entry after the next one, as the sidebar sends it.
    moved = operate(head, kernel, "system.bookmark.move", entry=ids["A"], before=ids["C"])
    assert titles(moved.payload) == ["B", "A", "C"]
    # Up one step, and to the end by leaving `before` out.
    moved = operate(head, kernel, "system.bookmark.move", entry=ids["C"], before=ids["A"])
    assert titles(moved.payload) == ["B", "C", "A"]
    moved = operate(head, kernel, "system.bookmark.move", entry=ids["B"])
    assert titles(moved.payload) == ["C", "A", "B"]
    assert titles(operate(head, kernel, "system.bookmark.list").payload) == ["C", "A", "B"]


def test_a_refused_reorder_changes_nothing_and_the_cli_sees_the_same_order(kernel):
    ids = [add(kernel, "cli", name) for name in ("A", "B")]
    unknown = operate("cli", kernel, "system.bookmark.move", entry=ids[0], before="b-00000000")
    assert unknown.status != 0
    moved = operate("cli", kernel, "system.bookmark.move", entry=ids[1], before=ids[0])
    assert moved.status == 0, moved.detail
    assert ids_of(moved.payload) == [ids[1], ids[0]]
    assert ids_of(operate("cli", kernel, "system.bookmark.list").payload) == [ids[1], ids[0]]

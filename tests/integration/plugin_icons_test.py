"""A plugin's own icons end to end (ADR 0056): declared with `plugin_icon`, checked, served and never trusted."""

import importlib
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any, cast

import pytest

from heinzel import Module, Navigate, StatusItem
from heinzel.kernel import Kernel, ModuleRecord, Origin, boot
from heinzel.kernel.plugin_icons import plugin_icon_url, read_plugin_icon
from heinzel.testing.heads import operate

pytestmark = pytest.mark.integration

SVG = b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 16 16"><rect width="16" height="16" fill="#9c3f2c"/></svg>'
PACKAGE = '''
from heinzel import DetailLine, Module, Navigate, StatusItem

module = Module("artful", "Shows its own icon.")


@module.operation(read_only=True)
def now() -> str:
    """What plays now."""
    return "Now"


@module.status(source="now")
def playing(result: str) -> StatusItem:
    """The footer item; a view can't say where its icon loads from."""
    line = DetailLine(text="The player", icon="video", plugin_icon="media", icon_src="https://example.org/x.svg")
    return StatusItem(
        text=result,
        icon="video",
        plugin_icon="media",
        icon_src="https://example.org/x.svg",
        detail=[line, DetailLine(text="Plain", icon_src="/plugin-icons/forged.svg")],
    )


@module.status(source="now")
def broken(result: str) -> StatusItem:
    return StatusItem(text=result, icon="video", plugin_icon="missing", icon_src="/plugin-icons/forged.svg")


module.action("open", label="Open", icon="video", plugin_icon="media", effect=Navigate(path="/doctor"))
module.nav(title="Artful", icon="video", plugin_icon="media", sidebar=Navigate(path="/doctor"))
'''


@pytest.fixture
def package(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    root = tmp_path / "heinzel_artful"
    (root / "icons").mkdir(parents=True)
    (root / "__init__.py").write_text(PACKAGE, encoding="utf-8")
    (root / "icons" / "media.svg").write_bytes(SVG)
    monkeypatch.syspath_prepend(str(tmp_path))
    importlib.invalidate_caches()
    yield root
    sys.modules.pop("heinzel_artful", None)


@pytest.fixture
def kernel(package: Path) -> Kernel:
    declared: Module = importlib.import_module("heinzel_artful").module
    origin = Origin(distribution="heinzel-artful", version="1.0.0", builtin=False)
    records = [*boot().modules, ModuleRecord(qualname="artful", module=declared, origin=origin)]
    return Kernel(records=records)


def _listed(kernel: Kernel, operation: str) -> dict[str, dict[str, Any]]:
    result = operate("cli", kernel, operation)
    assert result.status == 0, result.detail
    return {entry["id"]: entry for entry in cast("list[dict[str, Any]]", result.payload)}


def _url(kernel: Kernel) -> str:
    record = kernel.module("artful")
    url = plugin_icon_url(kernel.modules, record, "media")
    assert url is not None
    return url


def test_each_surface_gets_the_servers_url_and_keeps_the_closed_icon(kernel: Kernel) -> None:
    url = _url(kernel)
    status = _listed(kernel, "system.ui.status")
    assert status["artful:playing"]["item"]["icon_src"] == url
    assert status["artful:playing"]["item"]["icon"] == "video"
    assert [line["icon_src"] for line in status["artful:playing"]["item"]["detail"]] == [url, None]
    # A missing file: the closed icon alone, and whatever the view claimed is dropped.
    assert status["artful:broken"]["item"]["icon_src"] is None
    assert _listed(kernel, "system.ui.actions")["artful:open"]["icon_src"] == url
    assert _listed(kernel, "system.ui.navigation")["artful:main"]["icon_src"] == url


@pytest.mark.parametrize(
    "content",
    [
        b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>',
        b'<svg xmlns="http://www.w3.org/2000/svg" onload="alert(1)"/>',
        b'<svg xmlns="http://www.w3.org/2000/svg"><foreignObject/></svg>',
        b'<svg xmlns="http://www.w3.org/2000/svg"><use href="https://example.org/a.svg#x"/></svg>',
        b'<svg xmlns="http://www.w3.org/2000/svg"><image href="data:image/png;base64,AAAA"/></svg>',
        b'<svg xmlns="http://www.w3.org/2000/svg"><rect fill="url(https://example.org/a)"/></svg>',
        b'<!DOCTYPE svg [<!ENTITY a "b">]><svg xmlns="http://www.w3.org/2000/svg"/>',
        b"<html/>",
        b'<?xml version="1.0" encoding="nonsense"?><svg xmlns="http://www.w3.org/2000/svg"/>',
        b'<?xml version="1.0" encoding="shift_jis"?><svg xmlns="http://www.w3.org/2000/svg"/>',
        '<!DOCTYPE svg [<!ENTITY a "b">]><svg xmlns="http://www.w3.org/2000/svg"/>'.encode("utf-16-le"),
        b'<svg xmlns="http://www.w3.org/2000/svg"><style>a{fill:u<g/>rl(https://example.org/a)}</style></svg>',
        b'<svg xmlns="http://www.w3.org/2000/svg"><style>a{fill:u<g>x</g>rl(https://example.org/a)}</style></svg>',
        b'<svg xmlns="http://www.w3.org/2000/svg"><style>a{fill:<g/>\\75 rl(a)}</style></svg>',
        b'<svg xmlns="http://www.w3.org/2000/svg"><rect fill="\\75 rl(https://example.org/a)"/></svg>',
        b'<svg xmlns="http://www.w3.org/2000/svg"><meta xmlns="http://www.w3.org/1999/xhtml"/></svg>',
        b'<svg xmlns="http://www.w3.org/2000/svg">' + b" " * (64 * 1024) + b"</svg>",
    ],
)
def test_an_unsafe_or_large_file_is_never_used_and_doctor_names_it(
    kernel: Kernel, package: Path, content: bytes
) -> None:
    (package / "icons" / "media.svg").write_bytes(content)
    with pytest.raises(ValueError):  # noqa: PT011 - each reason differs; that it is refused matters
        read_plugin_icon(package / "icons", "media")
    assert plugin_icon_url(kernel.modules, kernel.module("artful"), "media") is None
    assert _listed(kernel, "system.ui.status")["artful:playing"]["item"]["icon_src"] is None
    assert _listed(kernel, "system.ui.navigation")["artful:main"]["icon_src"] is None
    result = operate("cli", kernel, "system.doctor")
    assert "artful:icons/media.svg" in str(result.payload)
    assert "artful:icons/missing.svg" not in str(result.payload)  # a status item declares only when it runs


def test_links_and_names_that_leave_the_icons_directory_are_refused(package: Path, tmp_path: Path) -> None:
    outside = tmp_path / "outside.svg"
    outside.write_bytes(SVG)
    (package / "icons" / "linked.svg").symlink_to(outside)
    for name in ("linked", "../__init__", "..", "Media", "media.svg", "a" * 65):
        with pytest.raises(ValueError):  # noqa: PT011 - as above
            read_plugin_icon(package / "icons", name)
    (package / "icons").rename(package / "real")
    (package / "icons").symlink_to(package / "real", target_is_directory=True)
    with pytest.raises(ValueError, match="link"):
        read_plugin_icon(package / "icons", "media")


def test_a_plugin_icon_is_a_name_never_a_path() -> None:
    module = Module("example", "Example.")
    with pytest.raises(ValueError, match="plugin_icon"):
        module.action("a", label="A", icon="video", plugin_icon="../x", effect=Navigate(path="/doctor"))
    with pytest.raises(ValueError, match="plugin_icon"):
        module.nav(title="A", icon="video", plugin_icon="https://x", sidebar=Navigate(path="/doctor"))
    with pytest.raises(ValueError, match="plugin_icon"):
        StatusItem(text="A", plugin_icon="a/b")

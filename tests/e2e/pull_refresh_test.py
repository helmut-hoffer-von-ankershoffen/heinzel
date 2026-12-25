"""One finger pulls a page down and hz reads it again, once (bead 6yhuf): Today, and a plugin's short and long page.

Also here, in the same lane: the (i) that says where a card's numbers come from."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from heinzel import Config, Module, Settings, asked_afresh
from heinzel.testing import scaled
from tests.e2e._browser_result import check_browser, require_browser, wait_browser
from tests.e2e._mounted import MountedServer
from tests.e2e._person import known_person
from tests.e2e.docs_test import GuardedCommand
from tests.e2e.durable_five_minute_journey_test import BROWSER_CACHE, web_build

pytestmark = pytest.mark.e2e
ROOT = Path(__file__).resolve().parents[2]
BUNDLE = ROOT / "tests/fixtures/pull_pages"


def pages_module(reads: list[tuple[str, bool]]) -> Module:
    """`pulldemo`: two page views of one bundle; `reads` keeps which source was asked and whether afresh."""
    module = Module("pulldemo", "A fixture with a short and a long page.")

    def answer(name: str, lines: int) -> dict[str, str | int]:
        reads.append((name, asked_afresh()))
        return {"title": f"A {name} page", "lines": lines, "reads": sum(name == read for read, _ in reads)}

    @module.operation(private=True)
    def short() -> dict[str, str | int]:
        """What the short page shows."""
        return answer("short", 2)

    @module.operation(private=True)
    def long() -> dict[str, str | int]:
        """What the long page shows."""
        return answer("long", 60)

    for name in ("short", "long"):
        module.view(
            BUNDLE,
            abi=1,
            name=name,
            source=name,
            title=f"A {name} page",
            fallback="This page cannot be shown here.",
            slot="page",
            route=f"/plugins/pulldemo/{name}",
            refresh=600,  # no read of its own while the journey counts
        )
    return module


# Both engines run on Linux; the hosted Mac's browser lanes are at their share, and nothing here is a Mac's.
@pytest.mark.skipif(sys.platform == "darwin" and "CI" in os.environ, reason="runs in the Linux browser lanes")
@pytest.mark.timeout(600)
@pytest.mark.parametrize("engine", ["chromium", "webkit"])
def test_a_pull_reads_the_page_again_exactly_once(make_kernel, tmp_path, monkeypatch, engine):
    known_person(monkeypatch)
    web_build.ensure_built()
    for name, folder in {
        "HOME": "home",
        "HZ_CONFIG_HOME": "hz-config",
        "XDG_CONFIG_HOME": "config",
        "XDG_DATA_HOME": "xdg-data",
        "XDG_STATE_HOME": "xdg-state",
        "XDG_CACHE_HOME": "xdg-cache",
    }.items():
        monkeypatch.setenv(name, str(tmp_path / folder))
    (tmp_path / "home").mkdir()
    monkeypatch.setenv("PLAYWRIGHT_BROWSERS_PATH", str(BROWSER_CACHE))
    settings = Settings(
        data_dir=tmp_path / "data",
        cache_dir=tmp_path / "cache",
        state_dir=tmp_path / "state",
        log_dir=tmp_path / "logs",
    )
    reads: list[tuple[str, bool]] = []
    kernel = make_kernel(
        builtins=True, settings_=settings, config=Config.load(tmp_path / "home"), pulldemo=pages_module(reads)
    )

    with MountedServer(kernel, monkeypatch) as server:
        run = [sys.executable, str(ROOT / "scripts/web_build.py"), "exec", "node", "e2e/pull-refresh.mjs"]
        guarded = GuardedCommand([*run, server.url, engine], cwd=ROOT, env=os.environ.copy())
        try:
            returncode = require_browser(wait_browser(guarded, 240))
        finally:
            guarded.stop()
        stdout, stderr = guarded.capture.text("stdout"), guarded.capture.text("stderr")
        check_browser(returncode, (stderr + "\n" + stdout).replace(server.token, "<redacted-session>"))
    assert json.loads(stdout.strip().splitlines()[-1]) == {"errors": [], "pulled": ["short", "long", "today"]}
    # What hz itself saw: the opening read of each page, then one per pull that went past its point, each asked afresh.
    # The short page: a pull, Refresh from the menu, then on an iPad its opening and two pulls in a row. The long
    # one: the pull at its top.
    assert [asked for name, asked in reads if name == "long"] == [False, True]
    assert [asked for name, asked in reads if name == "short"] == [False, True, True, False, True, True]


# Both engines run on Linux; the hosted Mac's browser lanes are at their share, and nothing here is a Mac's.
@pytest.mark.skipif(sys.platform == "darwin" and "CI" in os.environ, reason="runs in the Linux browser lanes")
@pytest.mark.timeout(900)
def test_the_sign_stands_in_one_corner_and_opens_its_lines_everywhere():
    """The (i) of a card, in both engines at three widths, light and dark."""
    run = [sys.executable, str(ROOT / "scripts" / "web_build.py")]
    subprocess.run(
        [*run, "exec", "playwright-core", "install", "chromium", "webkit"],
        cwd=ROOT,
        capture_output=True,
        check=True,
        timeout=scaled(600),
    )
    shots = os.environ.get("HZ_SCREENSHOTS")
    result = subprocess.run(
        [*run, "exec", "node", "e2e/about-numbers.mjs", *([f"{shots}/about-numbers"] if shots else [])],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
        timeout=scaled(300),
    )
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout.strip().splitlines()[-1]) == [
        {"browser": engine, "width": width, "mode": mode}
        for engine in ("chromium", "webkit")
        for width in ("1600", "900", "390")
        for mode in ("light", "dark")
    ]

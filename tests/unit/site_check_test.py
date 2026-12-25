"""A wait of the built-site check that fails says what the page was doing, so a single failure can be explained."""

import importlib.util
import sys
from pathlib import Path
from types import ModuleType
from unittest.mock import MagicMock

import pytest

pytestmark = pytest.mark.unit
SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"


class PageTimeoutError(Exception):
    pass


@pytest.fixture
def check(monkeypatch):
    """The script with a stand-in for Playwright, which only its own `uv run --script` environment installs."""
    api = ModuleType("playwright.sync_api")
    api.TimeoutError = PageTimeoutError
    api.expect = MagicMock()
    api.sync_playwright = MagicMock()
    monkeypatch.setitem(sys.modules, "playwright", ModuleType("playwright"))
    monkeypatch.setitem(sys.modules, "playwright.sync_api", api)
    monkeypatch.syspath_prepend(str(SCRIPTS))
    spec = importlib.util.spec_from_file_location("site_check", SCRIPTS / "site_check.py")
    assert spec
    assert spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize(
    ("frames", "idle", "why"),
    [
        (0, 5000, "the page got no animation frames"),
        (3, 4900, "the animation frames stopped"),
        (300, 8, "the page kept scrolling"),
    ],
)
def test_a_page_that_never_rests_says_why(check, frames, idle, why):
    page = MagicMock()
    page.wait_for_function.side_effect = PageTimeoutError
    page.evaluate.return_value = {"frames": frames, "msSinceFrame": idle, "drawerOpen": True}
    with pytest.raises(check.SiteError, match=f'webkit-390: {why}: .*"drawerOpen": true'):
        check.wait_for_rest(page, "webkit-390")


def test_a_gallery_on_the_wrong_picture_says_where_its_track_stands(check):
    check.expect.return_value.to_have_text.side_effect = AssertionError
    page = MagicMock()
    page.evaluate.return_value = {"plugin": "Example", "scrollLeft": 320}
    with pytest.raises(check.SiteError, match=r'picture 1 of 6: \{"plugin": "Example", "scrollLeft": 320\}'):
        check.shows_picture(page, 1, 6)

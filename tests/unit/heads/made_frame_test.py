"""The page in which the script of a widget runs lets nothing in or out (ADR 0238)."""

import base64
import gzip
import hashlib
from html.parser import HTMLParser
from pathlib import Path

import pytest
from fastapi import Response

from heinzel.heads import web
from heinzel.heads.web import _made_frame

pytestmark = pytest.mark.unit

PAGE = Path(__file__).parents[3] / "web/public/made-frame.html"


class Scripts(HTMLParser):
    """The text of each script of a page, read as a browser reads it."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=False)
        self.found, self._inside = [], False

    def handle_starttag(self, tag, attrs):
        if tag == "script":
            self._inside = True
            self.found.append("")

    def handle_endtag(self, tag):
        self._inside = self._inside and tag != "script"

    def handle_data(self, data):
        if self._inside:
            self.found[-1] += data


def shut(status=200):
    response = Response("x", status_code=status, media_type="text/html")
    web.secure(response, _made_frame.PATH)
    return response.headers


def test_the_only_scripts_that_may_run_are_the_ones_in_the_file():
    page = Scripts()
    page.feed(PAGE.read_text(encoding="utf-8"))
    page.close()
    digests = [base64.b64encode(hashlib.sha256(each.encode()).digest()).decode() for each in page.found]
    assert [f"'sha256-{each}'" for each in digests] == [*_made_frame.SCRIPTS]


def test_its_policy_gives_it_no_origin_no_net_and_no_other_place():
    said = dict(part.strip().partition(" ")[::2] for part in shut()["content-security-policy"].split(";"))
    assert said == {
        "sandbox": "allow-scripts",
        "default-src": "'none'",
        "script-src": " ".join(_made_frame.SCRIPTS),
        "worker-src": "blob:",
        "style-src": "'unsafe-inline'",
        "img-src": "data:",
        "connect-src": "'none'",
        "form-action": "'none'",
        "base-uri": "'none'",
        "frame-ancestors": "'self'",
        "webrtc": "'block'",
    }
    assert shut()["x-frame-options"] == "SAMEORIGIN"


def test_no_other_page_may_be_framed():
    for path in ("/", "/index.html", "/made-frame.html/x", "/api/system/info"):
        response = Response("x", media_type="text/html")
        web.secure(response, path)
        assert "frame-ancestors 'none'" in response.headers["content-security-policy"]
        assert response.headers["x-frame-options"] == "DENY"


def test_the_kit_in_the_frame_is_small_and_asks_for_nothing():
    """ADR 0244: at most 60 kB packed, and no word in it that loads, sends or keeps something."""
    page = PAGE.read_text(encoding="utf-8")
    kit = page[page.index("<!-- kit script:") : page.index("<!-- end of the kit's script -->")]
    assert len(gzip.compress(page.encode())) < 60 * 1024
    for word in (
        "fetch(",
        "XMLHttpRequest",
        "WebSocket",
        "innerHTML",
        "eval(",
        "postMessage",
        "localStorage",
        "import(",
    ):
        assert word not in kit

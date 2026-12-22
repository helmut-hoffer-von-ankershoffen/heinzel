"""Guard the conditions the iOS page keeps: a captured scene phase stays `inactive` for the page's whole life."""

from pathlib import Path

import pytest

pytestmark = pytest.mark.unit
APP = (Path(__file__).resolve().parents[3] / "apple/App/HeinzelApp.swift").read_text(encoding="utf-8")


def test_the_closures_a_page_keeps_read_the_live_state_of_the_app() -> None:
    page = APP[APP.index("return WorkspaceView(endpoint: endpoint") :]
    for name in ("isMenuWorkspaceCurrent: {", "isEnrollmentViewCurrent: {"):
        body = page.split(name, 1)[1].split("\n        }, ", 1)[0]
        assert "Self.inFront" in body, name
        assert "scenePhase" not in body, f"{name} keeps the phase of the moment the page was made"

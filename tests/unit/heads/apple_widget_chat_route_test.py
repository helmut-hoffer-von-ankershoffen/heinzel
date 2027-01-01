"""A widget's chat link reaches the page with the workspace view's current state, not the state it was created with.

The coordinator kept the `isWidgetWorkspaceCurrent` closure from when its page was made. After the app opened from a
Heinzel widget that closure still answered for the old view state, so `openChat` refused and the app showed Today
instead of the chat (iOS Simulator, 0.9.59 sweep).
"""

import re
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit
APP = Path(__file__).resolve().parents[3] / "apple/App"
VIEW = (APP / "WorkspaceView.swift").read_text(encoding="utf-8")
NAVIGATION = (APP / "Navigation.swift").read_text(encoding="utf-8")


def update_body() -> str:
    start = VIEW.index("private func updateWidgetActivity(_ coordinator: Navigation) {")
    return VIEW[start : VIEW.index("\n    }", start)]


def test_each_update_hands_the_coordinator_the_current_workspace_check_before_opening_a_chat() -> None:
    body = update_body()
    refresh = "coordinator.isWidgetWorkspaceCurrent = isWidgetWorkspaceCurrent"
    assert refresh in body
    assert body.index(refresh) < body.index("guard isSelected()") < body.index("coordinator.openChat(chatRequest)")


def test_the_coordinator_check_can_be_replaced() -> None:
    assert not re.search(r"\blet isWidgetWorkspaceCurrent: \(\) -> Bool", NAVIGATION)
    assert re.search(r"\bvar isWidgetWorkspaceCurrent: \(\) -> Bool", NAVIGATION)


def test_a_page_that_is_up_goes_to_the_chat_in_place_and_loads_anew_only_when_it_cannot() -> None:
    body = NAVIGATION.split("private func load(chat request: HeinzelChatRequest) {", 1)[1].split("\n    }\n", 1)[0]
    assert body.index("await openInPlace(request, in: workspace)") < body.index(
        "workspace.load(URLRequest(url: again))"
    )
    place = NAVIGATION.split("private func openInPlace(", 1)[1].split("\n    }\n", 1)[0]
    assert "window.heinzelNativeContract" in place
    assert '"action": "open-chat"' in place


def test_leaving_the_app_asks_the_cards_to_read_again() -> None:
    """The app writes their state every 45 seconds; who answers and goes Home sooner would see the old question."""
    body = NAVIGATION.split("func setWidgetActivityEnabled(", 1)[1].split("\n    }\n", 1)[0]
    leaving = body.split("guard enabled else {", 1)[1].split("\n        }\n", 1)[0]
    assert "guard widgetActivity != nil else { return }" in leaving
    assert leaving.index("widgetActivity?.cancel()") < leaving.index("ActivityWidgetData.reload()")


def test_every_card_that_shows_a_heinzel_is_told_when_a_notice_arrives() -> None:
    """The notice extension does not compile the widgets' data, so it repeats their kinds."""
    root = APP.parent
    service = (root / "NotificationService/NotificationService.swift").read_text(encoding="utf-8")
    told = set(re.findall(r'"(Heinzel[A-Za-z]+)"', service.split("for kind in [", 1)[1].split("]", 1)[0]))
    data = (root / "Shared/ActivityWidgetData.swift").read_text(encoding="utf-8")
    kinds = dict(re.findall(r'static let (\w*[kK]ind) = "(\w+)"', data))
    assert told == {kinds[name] for name in ("kind", "pinnedKind", "rosterKind", "musicChatKind", "writeKind")}

"""The cards for the person's devices through the web head: who may ask, what is gone, a press that counts once."""

import json
import time
from datetime import UTC, datetime

import pytest

from heinzel import CurrentUser
from heinzel.modules.heinzel._artifact_journal import ArtifactJournal
from heinzel.modules.heinzel._artifact_models import Artifact, GivenValue, Page
from heinzel.modules.heinzel._change_models import Author
from heinzel.modules.heinzel._native_models import Memory, Native
from heinzel.modules.heinzel._session_crud import SessionCrud
from heinzel.modules.system.notify._device_action import signed_headers
from heinzel.modules.system.notify._push import b64
from tests.integration.web_share_test import DEVICE, TOKEN, World

pytestmark = pytest.mark.integration
PRESS = "/api/_web/device-action/widget-press"
PLUS = {
    "is": "button",
    "press": {"do": "add", "to": "glasses", "by": 1},
    "parts": [{"is": "icon", "name": "plus", "say": "One more"}],
}
WATER = Native(
    faces={"small": {"is": "column", "parts": [{"is": "number", "value": {"$": "glasses"}}, PLUS]}},
    memory={"glasses": Memory(goal=8, anew="day")},
)


class Cards(World):
    """One paired device with the widget's credential, and a Heinzel whose cards a test puts there."""

    def __init__(self, make_kernel, monkeypatch, scopes=("widget.press",)) -> None:
        super().__init__(make_kernel, monkeypatch, scopes)
        paired = self.client.post("/api/_web/device", headers=self.session, json={"name": "tablet"}).json()
        self.device = {"Authorization": f"Bearer {paired['token']}"}
        issued = self.client.post("/api/_web/widget-credential", headers=self.device).json()
        self.widget = {"Authorization": "Bearer " + issued["token"], "X-Hz-Workspace-Id": issued["workspace_id"]}
        self.crud = self.kernel.resolve(SessionCrud)

    def put(self, name="art-0000000a", places=("device",), **more):
        shows = more.pop("shows", None) or GivenValue(value="21", unit="°C")
        artifact = Artifact(
            artifact_id=name, title="Pool", shows=shows, places=list(places), made_at=datetime.now(UTC), **more
        )
        with self.kernel.resolve(CurrentUser).local("cli"):
            ArtifactJournal(self.crud).make(self.heinzel, artifact, Author("heinzel"))
        return name

    def take_away(self, name) -> None:
        with self.kernel.resolve(CurrentUser).local("cli"):
            ArtifactJournal(self.crud).remove(self.heinzel, name, Author("heinzel"))

    def get(self, path, headers=None, **asked):
        return self.client.get(f"/api/_web/{path}", headers=self.widget if headers is None else headers, params=asked)

    def press(self, **body):
        said, self.sent = json.dumps(body).encode(), self.sent + 1
        nonce = b64(self.sent.to_bytes(16, "big"))
        headers = signed_headers(self.key, DEVICE, "POST", PRESS, said, int(time.time()), nonce)
        return self.client.post(PRESS, content=said, headers=headers)


@pytest.fixture
def cards(make_kernel, monkeypatch):
    return Cards(make_kernel, monkeypatch)


def water(cards):
    return cards.put(shows=Page.model_construct(kind="page", html="", script="", data=[]), native=WATER)


def button_of(card):
    [button] = [each for each in card["faces"]["small"]["root"]["parts"] if each["is"] == "button"]
    return button["key"]


def number_of(card):
    [number] = [each for each in card["faces"]["small"]["root"]["parts"] if each["is"] == "number"]
    return number["value"]


def test_the_widget_gets_its_cards_and_nothing_new_twice(cards):
    empty = cards.get("widget-cards")
    assert (empty.status_code, empty.json()["cards"]) == (200, [])
    assert cards.get("widget-card", place=1).json() == {"error": "empty"}
    name = cards.put()
    [line] = cards.get("widget-cards").json()["cards"]
    assert (line["id"], line["title"], line["chosen"], line["private"]) == (name, "Pool", True, False)
    by_id, by_place = cards.get("widget-card", id=name), cards.get("widget-card", place=1)
    assert by_id.status_code == 200, by_id.text
    assert by_id.headers["cache-control"] == "no-store"
    body = by_id.json()
    assert body["revision"] == by_place.json()["revision"] == line["revision"]
    assert body["workspace_id"] == cards.widget["X-Hz-Workspace-Id"]
    assert (body["version"], body["chat"]) == (1, cards.heinzel)
    again = cards.get("widget-card", {**cards.widget, "If-None-Match": by_id.headers["etag"]}, id=name)
    assert (again.status_code, again.content) == (304, b"")


def test_what_is_not_on_a_device_is_gone_like_what_never_was(cards):
    on_today = cards.put("art-0000000b", places=("today",))
    removed = cards.put("art-0000000c")
    cards.take_away(removed)
    answers = [
        cards.get("widget-card", id=each) for each in (on_today, removed, "art-ffffffff", "../../etc", "x" * 200)
    ]
    assert {(each.status_code, each.text) for each in answers} == {(404, '{"error":"gone"}')}
    assert cards.get("widget-picture", id="pic-000000000000000000000000").json() == {"error": "gone"}
    assert cards.get("widget-cards").json()["cards"] == []
    pressed = cards.press(id=on_today, revision="", key="p-00000000", press="press-0001")
    assert (pressed.status_code, pressed.json()) == (404, {"error": "gone"})


def test_a_retired_heinzel_leaves_no_card_on_a_device(cards):
    name = cards.put()
    assert cards.get("widget-card", id=name).status_code == 200
    with cards.kernel.resolve(CurrentUser).local("cli"):
        cards.crud.retire(cards.heinzel, request_id="over")
    assert cards.get("widget-card", id=name).json() == {"error": "gone"}
    assert cards.get("widget-cards").json()["cards"] == []


def test_only_the_widget_of_this_workspace_reads(cards):
    name = cards.put()
    other = {**cards.widget, "X-Hz-Workspace-Id": "another"}
    for path in ("widget-cards", "widget-card", "widget-picture"):
        for headers in ({}, other, cards.device, cards.session):
            assert cards.get(path, headers, id=name).status_code == 401, (path, headers.keys())
    for path in ("my-widget-cards", "my-widget-card"):
        assert cards.get(path, {}, id=name).status_code == 401
        assert cards.get(path, cards.widget, id=name).status_code == 401
        assert cards.get(path, cards.session, id=name).status_code == 200
    body = {"id": name, "revision": "", "key": "p-00000000", "press": "press-0001"}
    assert cards.client.post(PRESS, json=body, headers=cards.widget).status_code in {400, 401, 403}
    assert cards.client.post("/api/_web/my-widget-press", json=body, headers=cards.widget).status_code == 401
    assert cards.client.delete("/api/_web/widget-credential", headers=cards.device).status_code == 200
    assert cards.get("widget-card", id=name).status_code == 401


def test_switched_off_none_of_it_is_there(cards, monkeypatch):
    name = water(cards)
    monkeypatch.setenv("HZ_NATIVE_WIDGETS", "false")
    for path in ("widget-cards", "widget-card", "widget-picture"):
        assert cards.get(path, id=name).status_code == 404
        assert cards.get(f"my-{path}", cards.session, id=name).status_code == 404
    assert cards.press(id=name, revision="", key="p-00000000", press="press-0001").status_code == 404


def test_a_press_counts_once_and_only_what_its_button_does(cards):
    name = water(cards)
    card = cards.get("widget-card", id=name).json()
    body = {"id": name, "revision": card["revision"], "key": button_of(card), "press": "press-0001"}
    first = cards.press(**body)
    assert first.status_code == 200, first.text
    assert (number_of(first.json()), first.json()["revision"] != card["revision"]) == (1, True)
    assert number_of(cards.press(**body).json()) == 1, "the same press again"
    late = cards.press(**{**body, "press": "press-0002"})
    assert number_of(late.json()) == 2, "an older card counts while its button does the same"
    wrong = cards.press(**{**body, "key": "p-00000000", "press": "press-0003"})
    assert (wrong.status_code, wrong.json()) == (409, {"error": "changed"})
    reused = cards.press(**{**body, "key": "p-00000000"})
    assert reused.status_code == 409, "the id of a press belongs to its button"
    for more in ({"by": 100}, {"do": "set"}, {"press": "short"}, {"id": "../x"}):
        assert cards.press(**{**body, "press": "press-0004", **more}).status_code == 422
    assert number_of(cards.get("widget-card", id=name).json()) == 2


def test_the_page_of_the_mac_presses_for_its_widget(cards):
    name = water(cards)
    card = cards.get("my-widget-card", cards.session, id=name).json()
    body = {"id": name, "revision": card["revision"], "key": button_of(card), "press": "press-0001"}
    pressed = cards.client.post("/api/_web/my-widget-press", headers=cards.session, json=body)
    assert pressed.status_code == 200, pressed.text
    assert number_of(pressed.json()) == 1
    other = {**cards.session, "Origin": "https://example.com", "Sec-Fetch-Site": "cross-site"}
    assert cards.client.post("/api/_web/my-widget-press", headers=other, json=body).status_code == 403
    long = {**body, "revision": "x" * 300_000}
    assert cards.client.post("/api/_web/my-widget-press", headers=cards.session, json=long).status_code in {413, 422}


def test_only_the_app_can_press_for_an_icloud_widget(cards):
    name = water(cards)
    card = cards.get("widget-card", id=name).json()
    body = {"id": name, "revision": card["revision"], "key": button_of(card), "press": "press-0001"}
    shared = cards.client.post("/api/_web/device", headers=cards.session, json={"name": "iCloud sign-in"}).json()
    page = {"Authorization": f"Bearer {shared['token']}"}
    path = "/api/_web/my-widget-press"
    assert cards.client.post(path, headers=cards.widget, json=body).status_code == 401
    for _ in range(2):
        result = cards.client.post(path, headers=page, json=body)
        assert result.status_code == 200
        assert number_of(result.json()) == 1


def test_too_many_presses_in_a_minute_wait(cards):
    name = water(cards)
    card = cards.get("my-widget-card", cards.session, id=name).json()
    for at in range(61):
        body = {"id": name, "revision": "", "key": button_of(card), "press": f"press-{at:04}"}
        last = cards.client.post("/api/_web/my-widget-press", headers=cards.session, json=body)
    assert (last.status_code, last.json()) == (429, {"error": "often"})


def test_a_device_without_the_right_to_press_only_reads(make_kernel, monkeypatch):
    monkeypatch.setenv("HZ_FEATURES", "push_notices")
    cards = Cards(make_kernel, monkeypatch, scopes=("share.send",))
    name = water(cards)
    key = button_of(cards.get("widget-card", id=name).json())
    assert cards.press(id=name, revision="", key=key, press="press-0001").status_code in {401, 403}
    assert number_of(cards.get("widget-card", id=name).json()) == 0
    assert TOKEN not in cards.get("widget-card", id=name).text


def test_the_query_is_one_of_two(cards):
    cards.put()
    for asked in ({}, {"id": "art-0000000a", "place": 1}, {"place": 0}, {"place": 5}, {"place": "x"}, {"version": 2}):
        assert cards.get("widget-card", **asked).status_code == 400, asked

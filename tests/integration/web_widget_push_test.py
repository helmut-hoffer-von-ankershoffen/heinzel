"""The token of a device's widgets through the web head, and the look that tells them of a changed card (ADR 0249)."""

import pytest

from heinzel import Notifications
from heinzel.heads.web._widget_cards import FEATURE as CARDS
from heinzel.heads.web._widget_push import cards_now, tell_widgets, telling_widgets
from heinzel.modules.heinzel._artifact_models import Page
from heinzel.modules.heinzel._native_models import Native
from heinzel.testing import scaled
from tests.integration.web_widget_cards_test import Cards

pytestmark = pytest.mark.integration
PATH = "/api/_web/widget-push"
SECRET = Native(faces={"small": {"is": "text", "words": "At the doctor's", "private": True}})
SAID = {"token": "cd" * 32, "environment": "production", "topic": "team.example.app.push-type.widgets"}


@pytest.fixture
def features(monkeypatch):
    def switch(*names: str) -> None:
        monkeypatch.setenv("HZ_FEATURES", ",".join(name for name in names if name != CARDS))
        monkeypatch.setenv("HZ_NATIVE_WIDGETS", str(CARDS in names).lower())

    switch(CARDS, "push_notices")
    return switch


@pytest.fixture
def cards(make_kernel, monkeypatch, features):
    return Cards(make_kernel, monkeypatch)


def test_only_the_paired_device_itself_names_a_token(cards):
    assert cards.client.post(PATH, json=SAID).status_code == 401
    assert cards.client.post(PATH, headers=cards.session, json=SAID).status_code == 403
    assert cards.client.post(PATH, headers=cards.widget, json=SAID).status_code == 401, "it only reads"
    # The tablet is paired but gets no pushes: its widgets get none either.
    assert cards.client.post(PATH, headers=cards.device, json=SAID).status_code == 503


@pytest.mark.parametrize(
    "said", [{**SAID, "device": "another"}, {**SAID, "token": "x"}, {**SAID, "environment": "home"}, {"token": 1}, []]
)
def test_it_can_name_nobody_else_and_nothing_odd(cards, said):
    assert cards.client.post(PATH, headers=cards.device, json=said).status_code == 422


def test_too_much_is_refused_unread(cards):
    answer = cards.client.post(PATH, headers=cards.device, content=b" " * 5000)
    assert answer.status_code == 413


@pytest.mark.parametrize("on", [(), (CARDS,), ("push_notices",)])
def test_while_a_switch_is_off_there_is_nothing(cards, features, on):
    features(*on)
    for method in ("POST", "DELETE"):
        assert cards.client.request(method, PATH, headers=cards.device, json=SAID).status_code == 404
    assert tell_widgets(cards.kernel) == 0


def test_it_can_be_taken_back(cards):
    answer = cards.client.request("DELETE", PATH, headers=cards.device)
    assert (answer.status_code, answer.json()) == (200, {"registered": False})


def test_an_open_card_and_a_private_one_change_different_digests(cards):
    empty = cards_now(cards.kernel)
    cards.put()
    opened = cards_now(cards.kernel)
    assert opened == cards_now(cards.kernel), "nothing changed, nothing is told"
    assert opened[0] != empty[0]
    cards.put("art-0000000b", shows=Page.model_construct(kind="page", html="", script="", data=[]), native=SECRET)
    assert [each["private"] for each in cards.get("widget-cards").json()["cards"]] == [True, False]
    private = cards_now(cards.kernel)
    assert private[0] == opened[0], "a private card never shows in what anybody may know of"
    assert private[1] != opened[1]
    cards.take_away("art-0000000a")
    assert cards_now(cards.kernel)[0] == empty[0]


def test_a_look_hands_over_two_digests_and_nothing_of_a_card(cards, monkeypatch):
    cards.put()
    heard = []
    port = cards.kernel.resolve(Notifications)
    monkeypatch.setattr(port, "widgets_look", lambda asked: heard.append(asked()) or 1)
    assert tell_widgets(cards.kernel) == 1
    [(opened, private)] = heard
    assert all(len(each) == 64 and set(each) <= set("0123456789abcdef") for each in (opened, private))


def test_the_looking_goes_on_after_a_failure_and_ends_with_the_server(cards, monkeypatch):
    from heinzel.heads.web import _widget_push

    monkeypatch.setattr(_widget_push, "EVERY_SECONDS", 0.01)
    looks = []

    def look(_kernel) -> int:
        looks.append(1)
        if len(looks) == 1:
            msg = "once"
            raise OSError(msg)
        again.set()
        return 0

    again = _widget_push.threading.Event()
    monkeypatch.setattr(_widget_push, "tell_widgets", look)
    with telling_widgets(cards.kernel):
        assert again.wait(scaled(10))

"""A typed "undo that" after the chat has seen data or a web page: one press undoes the change. All made up."""

import pytest

from heinzel.modules.heinzel import _web_fetch
from heinzel.modules.heinzel._older_in_memory import profile_of
from heinzel.modules.heinzel._page_fetch import Brought
from tests.unit.modules.heinzel_search_turns_test import SITE, after_mail, house, says  # noqa: F401

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]


def mail(house, monkeypatch) -> None:  # noqa: F811
    after_mail(house)


def web_page(house, monkeypatch) -> None:  # noqa: F811
    def bring(address, *_, **__):
        return Brought(address, media="text/plain", body=b"The trains go at noon.")

    monkeypatch.setattr(_web_fetch, "bring", bring)
    says(house, f"Read {SITE}/2", "page", ("web_fetch", {"address": f"{SITE}/2"}))


def hat(house) -> str | None:  # noqa: F811
    return profile_of(house.crud, house.session).appearance.hat


@pytest.mark.parametrize("seen", [mail, web_page])
def test_undo_that_after_the_chat_saw_data_is_one_press(house, monkeypatch, seen):  # noqa: F811
    before = hat(house)
    says(house, "Wear a blue hat", "look", ("heinzel_change", {"look": {"hat": "blue"}}))
    assert hat(house) == "blue"
    seen(house, monkeypatch)

    turn = says(house, "undo that", "undo", ("heinzel_change", {"undo": "last"}))
    assert "one Undo button" in house.heard
    assert hat(house) == "blue"

    from heinzel.modules.heinzel._undo_button import UndoButtons

    def buttons():  # the page asks anew each time
        return UndoButtons(house.crud, house.session)

    [one] = buttons().seen()
    assert one.turn_id == turn
    buttons().press(house.kernel, "web-session", one.turn_id, one.digest)
    assert hat(house) == before
    assert buttons().seen() == []

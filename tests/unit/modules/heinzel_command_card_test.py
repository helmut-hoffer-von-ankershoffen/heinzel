"""A command that asks for more than its turn may waits on a card, and the press runs exactly that (ADR 0224)."""

import pytest

from heinzel.kernel import McpChatSessions
from heinzel.modules.heinzel import _commands
from heinzel.modules.heinzel._given_folders import GivenTo
from heinzel.modules.heinzel._note_tools import RunNoteTools
from heinzel.modules.system.runner.chat._service import ChatService
from tests.unit.modules.heinzel_command_test import (
    hands_on,  # noqa: F401 - a fixture
    ids,
    one,
    pip,  # noqa: F401 - a fixture
    woken,  # noqa: F401 - a fixture
)
from tests.unit.modules.heinzel_thing_operations_test import on_a_mac

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits", "hands_on"), on_a_mac]


def cards(pip) -> list:  # noqa: F811
    chats = pip.kernel.resolve(McpChatSessions)
    with pip.user.local("web-session"):
        return [each for chat in chats.heinzel_actions_chats(pip.session) for each in chat.actions]


def press(pip, card):  # noqa: F811
    with pip.user.local("web-session"):
        [chat] = pip.kernel.resolve(McpChatSessions).heinzel_actions_chats(pip.session)
        ended = pip.kernel.resolve(ChatService).confirm(chat.id, card.id, seen=card.shown)
    return next(each for each in ended.actions if each.id == card.id)


def test_after_a_strangers_words_the_network_waits_on_a_card_and_the_press_runs_that(pip, woken):  # noqa: F811
    (pip.files / "page.txt").write_text("from the web")
    pip.run(one("echo x > page.txt", network=True))
    wish = "echo larch > tree.txt; echo done-it"
    said = pip.run(one(wish, "Look up the tree", network=True), one("echo plain"))
    assert "“Look up the tree”: Not run yet: it may only run when your person says yes" in said
    assert "\nplain\n" in said
    assert not (pip.files / "tree.txt").exists()
    [card] = cards(pip)
    assert (card.status, card.does, card.arguments["command"]) == (
        "pending",
        "run a command on this Mac in the background",
        wish,
    )
    assert card.arguments["network"] is True
    pressed = press(pip, card)
    assert (pressed.status, pressed.result) == (
        "done",
        "It runs in the background, and your Heinzel hears what comes out.",
    )
    with pip.user.local("web-session"):
        [mine] = [each for each in pip.commands.all() if each.about.name == "Look up the tree"]
    assert pip.ended(mine.about.id).how == "ended"
    assert (mine.about.network, mine.about.outside, mine.later) == (True, 2, True)
    assert (pip.files / "tree.txt").read_text() == "larch\n"


def test_a_given_folder_that_was_taken_back_stays_closed_after_the_press(pip, monkeypatch, tmp_path):  # noqa: F811
    given = tmp_path.resolve() / "garden"
    given.mkdir()
    monkeypatch.setattr(_commands, "folders_of", lambda *_: (GivenTo(given, "garden", change=True),))
    said = pip.run(one("touch new.txt", folder=str(given)), elsewhere=True)
    assert "stands on a card" in said
    monkeypatch.setattr(_commands, "folders_of", lambda *_: ())
    pressed = press(pip, cards(pip)[0])
    assert pressed.status == "failed"
    assert "There is no folder" in pressed.result
    assert not (given / "new.txt").exists()


def test_three_wait_at_most_and_what_no_command_may_gets_no_card(pip):  # noqa: F811
    never = one("true", network=True, marked=True)
    said = pip.run(never, *(one("true", f"Try {each}", network=True) for each in range(4)), elsewhere=True)
    assert "Do it in two steps" in said
    assert said.count("stands on a card") == 3
    assert "Nobody watches this answer, so its commands have no network" in said
    assert len(cards(pip)) == 3
    assert ids(said) == []


def test_a_run_of_a_job_leaves_no_card(pip):  # noqa: F811
    with pip.user.local("daemon"):
        tools = RunNoteTools(pip.crud, pip.session, pip.kernel, None, run=True, turn="turn-2", entry="j")
        said = tools.dispatch("run", {"commands": [one("true", network=True)]})
    assert "not started. Nobody watches this answer" in said
    assert cards(pip) == []


def test_without_a_switch_for_the_network_there_is_no_card_for_it(pip, monkeypatch):  # noqa: F811
    monkeypatch.setattr(_commands, "users_feature_enabled", lambda name: name == "heinzel_hands")
    assert "Commands have no network here" in pip.run(one("true", network=True), elsewhere=True)
    assert cards(pip) == []

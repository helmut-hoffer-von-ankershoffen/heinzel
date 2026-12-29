"""What the AI gets of the things a message points at, and that pointing opens nothing (ADR 0232)."""

import json

import pytest

from heinzel import CurrentUser, HeinzelError
from heinzel.kernel.ai._agent_writes import Caller, calling
from heinzel.modules.heinzel import _thing_folder, _thing_models
from heinzel.modules.heinzel._about_a_card import accept
from heinzel.modules.heinzel._data_journal import turns_that_heard_a_stranger, turns_that_read
from heinzel.modules.heinzel._point_models import Pointed
from heinzel.modules.heinzel._session_crud import _digest
from heinzel.modules.heinzel._session_models import MessageRequest, a_message
from heinzel.modules.heinzel._shared_space import FILES, NOTES, shared_folder
from heinzel.modules.heinzel._turn_activity import interactive_turn_id
from tests.unit.modules.heinzel_thing_turn_test import Chat, prompt, results, same_so_far

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits", "switched_on")]


@pytest.fixture
def switched_on(monkeypatch):
    monkeypatch.setattr(_thing_models, "users_feature_enabled", lambda _name: True)


class Pointing(Chat):
    """A chat whose person points at things."""

    def __init__(self, kernel, user) -> None:
        super().__init__(kernel, user)
        self.kernel = kernel
        self.space = shared_folder(kernel.settings)
        (self.space / FILES / "2026").mkdir(parents=True)
        (self.space / NOTES).mkdir()

    def points(self, text: str, *refs: tuple[str, str, str], calls=()):
        """Send a message that points at things: each with its reference, kind and name."""
        found = [Pointed(ref=ref, kind=kind, name=name, at=text.index(f"@{name}")) for ref, kind, name in refs]
        real = self.crud.accept

        def with_points(session, request):
            return real(session, a_message(request.request_id, request.text, "follow_up", None, found))

        self.crud.accept = with_points
        try:
            return self.says(text, calls=calls)
        finally:
            self.crud.accept = real

    def turn(self) -> str:
        return interactive_turn_id(f"turn-{self.turns}")

    def events(self):
        with self.user.local("cli"):
            return self.crud.repository.control_read(self.session).events


@pytest.fixture
def pip(make_kernel) -> Pointing:
    kernel = make_kernel(builtins=True)
    return Pointing(kernel, kernel.resolve(CurrentUser))


OFFER = ("space:2026/offer.txt", "file", "offer.txt")


def pointed(asked) -> list[dict]:
    """What the message says it points at; notes that fit it stand behind it."""
    return [each for each in prompt(asked)[0] if each["role"] == "user"][-1]["pointed"]


def test_a_file_is_named_and_read_as_it_is_at_that_moment(pip):
    offer = pip.space / FILES / "2026" / "offer.txt"
    offer.write_text("Four chairs, 200 euro")
    asked = pip.points("What is in @offer.txt?", OFFER)
    assert pointed(asked) == [{"in_text": "@offer.txt", "kind": "file", "file": "files", "path": "2026/offer.txt"}]
    assert "Four chairs" not in str(asked)
    assert pip.turn() not in turns_that_heard_a_stranger(pip.events())  # naming marks nothing
    offer.write_text("Six chairs, 280 euro")
    read = [("file_read", {"file": "files", "path": "2026/offer.txt"})]
    assert "Six chairs" in results(pip.says("And now?", calls=read))[0]
    assert pip.turn() in turns_that_heard_a_stranger(pip.events())
    assert pip.turn() in turns_that_read(pip.events())


def test_a_name_nobody_chose_is_only_text(pip):
    (pip.space / FILES / "offer.txt").write_text("Four chairs")
    asked = pip.says("What is in @offer.txt?")
    assert "'pointed'" not in str(prompt(asked))  # its hat is pointed, too
    assert "Four chairs" not in str(pip.asked)
    assert pip.turn() not in turns_that_heard_a_stranger(pip.events())


def test_every_chat_finds_words_in_the_shared_files_and_hears_a_stranger_by_it(pip):
    (pip.space / FILES / "2026" / "offer.txt").write_text("Four chairs, 200 euro")
    pip.says("Who sells chairs?", calls=[("file_find", {"file": "files", "words": ["chairs"]})])
    [said] = results(pip.asked)
    assert "2026/offer.txt:" in said
    assert "Four chairs" in said
    assert pip.turn() in turns_that_heard_a_stranger(pip.events())
    assert pip.turn() in turns_that_read(pip.events())


def test_with_nothing_in_the_shared_files_there_is_no_tool_for_them(pip):
    (pip.space / FILES / "2026").rmdir()
    (pip.space / FILES / ".DS_Store").write_text("x")
    pip.says("Hello")
    assert not pip.tools & {"file_read", "file_find"}


def test_the_talk_before_stays_the_same_so_that_a_store_is_of_use(pip):
    (pip.space / FILES / "2026" / "offer.txt").write_text("Four chairs")
    first = pip.points("What is in @offer.txt?", OFFER)
    assert same_so_far(first, pip.says("Thank you"))


def test_what_is_gone_is_said(pip):
    [entry] = pointed(pip.points("Read @offer.txt", OFFER))
    assert "no longer there" in entry["problem"]


def test_a_folder_is_listed_below_its_path(pip):
    (pip.space / FILES / "2026" / "offer.txt").write_text("Four chairs")
    (pip.space / FILES / "other.txt").write_text("x")
    calls = [("file_find", {"file": "files", "below": "2026"})]
    [said] = results(pip.points("What is in @2026?", ("space:2026", "folder", "2026"), calls=calls))
    assert said.startswith("1 file.")
    assert "offer.txt" in said


def test_a_note_and_a_heinzel_are_named_for_their_own_tools(pip):
    (pip.space / NOTES / "Nele.md").write_text("Figs")
    with pip.user.local("cli"):
        emma = pip.crud.new_chat("two", "Emma").session_id
    asked = pip.points(
        "Ask @Emma about @Nele", (f"heinzel:{emma}", "heinzel", "Emma"), ("note:Nele.md", "note", "Nele")
    )
    assert pointed(asked) == [
        {"in_text": "@Emma", "kind": "heinzel", "heinzel": emma},
        {"in_text": "@Nele", "kind": "note", "note": "Nele"},
    ]


def test_a_given_folder_is_read_until_it_is_taken_back(pip, monkeypatch, tmp_path):
    home = (tmp_path / "home").resolve()
    (home / "Garden").mkdir(parents=True)
    (home / "Garden" / "plan.md").write_text("Roses by the wall.")
    monkeypatch.setattr(_thing_folder, "_home", lambda: home)
    with pip.user.local("web-session"):
        folder = pip.files.give(str(home / "Garden")).file
    plan = (f"given:{folder}:plan.md", "file", "plan.md")
    read = [("file_read", {"file": folder, "path": "plan.md"})]
    assert "Roses" in results(pip.points("Read @plan.md", plan, calls=read))[0]
    with pip.user.local("web-session"):
        pip.files.take_back(str(home / "Garden"))
    asked = pip.points("Again @plan.md", plan, calls=read)
    assert "Roses" not in results(asked)[0]
    assert pointed(asked)[0]["problem"] == "This folder is no longer open to you."


@pytest.mark.parametrize("path", ["../Notes/Nele.md", ".hidden", "out/secret.txt"])
def test_no_read_leaves_the_shared_space(pip, path, tmp_path):
    (pip.space / NOTES / "Nele.md").write_text("Figs, secret")
    (pip.space / FILES / ".hidden").write_text("secret")
    (tmp_path / "away").mkdir()
    (tmp_path / "away" / "secret.txt").write_text("secret")
    (pip.space / FILES / "out").symlink_to(tmp_path / "away")
    (pip.space / FILES / "2026" / "offer.txt").write_text("x")
    calls = [("file_read", {"file": "files", "path": path})]
    [said] = results(pip.points("Read @offer.txt", OFFER, calls=calls))
    assert "no such file" in said


def test_only_the_person_points_and_a_message_without_has_the_digest_it_had(pip):
    text = "Read @offer.txt"
    request = a_message("r1", text, "follow_up", None, [Pointed(ref=OFFER[0], kind="file", name="offer.txt", at=5)])
    with (
        pip.user.local("web-session"),
        calling(Caller("claude-code", "mcp")),
        pytest.raises(HeinzelError, match="Only its person"),
    ):
        accept(pip.crud, pip.session, request, None)
    plain = MessageRequest(request_id="r1", text="Hello")
    assert "pointed" not in plain.model_dump(mode="json")
    assert _digest(plain.model_dump(mode="json")) == _digest(
        json.loads('{"request_id": "r1", "text": "Hello", "when_busy": "follow_up", "attachment_ids": []}')
    )


def test_the_person_gets_back_where_each_stands(pip):
    pip.points("Read @offer.txt", OFFER)
    with pip.user.local("web-session"):
        [asked, _] = pip.crud.snapshot(pip.session).messages
    assert [(each.name, each.at) for each in asked.pointed] == [("offer.txt", 5)]
    [line] = [each for each in pip.events() if each.kind == "message.accepted"]
    assert line.data["pointed"] == ["files"]
    assert "offer" not in str(line.data)

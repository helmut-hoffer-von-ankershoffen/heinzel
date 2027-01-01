"""What a person adds to a chat before they send it, and what the message keeps of it (ADR 0214)."""

import base64
import os
import struct
import zlib
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from heinzel import CallIdentity, CurrentUser, HeinzelError
from heinzel.kernel._lets import OperationLet
from heinzel.kernel.ai._agent_writes import Caller, calling
from heinzel.modules.heinzel import _context, _thing_fence, _thing_folder, _thing_models, _thing_text
from heinzel.modules.heinzel._commands import Commands
from heinzel.modules.heinzel._context_kept import Measured
from heinzel.modules.heinzel._picture_destination import CLAUDE_FILES, PictureDestination
from heinzel.modules.heinzel._session_crud import SessionCrud
from heinzel.modules.heinzel._thing_fence import can_open
from heinzel.modules.heinzel._thing_journal import CAME, ThingJournal, goes_at, tidy_all
from heinzel.modules.heinzel._user_chat import UserChatService
from heinzel.services.core import _user_features
from heinzel.spec import _feature_flags

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits", "switched_on")]

ALL = frozenset({"private:read", "private:write"})
NOTES = "The boiler is serviced in March.\nThe key hangs behind the door.\n"
on_a_mac = pytest.mark.skipif(not can_open(), reason="Photos and PDFs are opened on a Mac only")


@pytest.fixture
def switched_on(monkeypatch):
    monkeypatch.setattr(_thing_models, "users_feature_enabled", lambda _name: True)


@pytest.fixture
def kernel(make_kernel):
    return make_kernel(builtins=True)


@pytest.fixture
def user(kernel) -> CurrentUser:
    return kernel.resolve(CurrentUser)


@pytest.fixture
def session(kernel, user) -> str:
    with user.local("cli"):
        return kernel.resolve(SessionCrud).new_chat("create", "Pip").session_id


@pytest.fixture
def through(kernel, user, session):
    """Call an operation as the person at the page, or as somebody else."""

    def call(name, /, way="web-session", caller="person", **arguments):
        [let] = [let for record, let in kernel.lets(OperationLet) if (record.qualname, let.name) == ("heinzel", name)]
        identity = CallIdentity(user.owner(), way, "someone", "hz", ALL)
        given = arguments if name == "folders" else {"session_id": session} | arguments
        with user.using(identity), calling(Caller(caller, way, attended=True)):
            return kernel.invoke(let, **given)

    return call


@pytest.fixture
def files(kernel, user, session):
    with user.local("cli"):
        yield ThingJournal(kernel.resolve(SessionCrud), session)


@pytest.fixture
def add(through):
    return lambda name, raw: through("file-add", name=name, content=base64.b64encode(raw).decode())


def png(width: int, height: int, *, bits: int = 24) -> bytes:
    """A picture in one colour; with one bit a point it is small, however many points it has."""

    def part(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    line = b"\x20\x80\x40" * width if bits == 24 else b"\0" * (width // 8 + 1)
    lines = (b"\0" + line) * height
    head = struct.pack(">IIBBBBB", width, height, *((8, 2) if bits == 24 else (1, 0)), 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + part(b"IHDR", head) + part(b"IDAT", zlib.compress(lines)) + part(b"IEND", b"")


def test_a_text_is_added_seen_and_taken_away(through, add):
    one = add("../notes.md", NOTES.encode())
    assert (one.kind, one.name, one.bytes, one.sent, one.preview) == ("text", "notes.md", len(NOTES), False, "")
    assert timedelta(hours=23) < one.goes_at - datetime.now(UTC) <= timedelta(hours=24)
    assert add("again.md", NOTES.encode()).id == one.id
    assert [each.id for each in through("files", unsent=True).files] == [one.id]
    assert through("file-view", file=one.id).text == NOTES
    with pytest.raises(HeinzelError, match="no such page"):
        through("file-view", file=one.id, page=2)
    assert through("file-drop", file=one.id).files == []
    with pytest.raises(HeinzelError):
        through("file-view", file=one.id)


def test_bound_uploads_keep_their_destination_after_reload_and_have_separate_ids(through, files, monkeypatch):
    photo = b"\xff\xd8\xffsample"
    monkeypatch.setattr(_thing_fence, "picture", lambda *_: _thing_fence.Picture(photo, 1, 1))
    upload = {"name": "screenshot.jpg", "content": base64.b64encode(photo).decode()}
    ordinary = through("file-add", **upload)
    plugin = SimpleNamespace(destination=PictureDestination("Example AI", "v1-" + "a" * 64))
    monkeypatch.setattr(UserChatService, "plugin_selected", lambda *_: plugin)
    receipts = []
    for key in ("a", "b"):
        plugin.destination = PictureDestination("Example AI", "v1-" + key * 64)
        menu = through("adding")
        approval = {"expected_goes_to": menu.goes_to, "expected_destination_id": menu.destination_id}
        receipt = through("file-add", **upload, **approval)
        assert (receipt.expected_goes_to, receipt.expected_destination_id) == plugin.destination
        assert through("file-add", **upload, **approval).id == receipt.id
        receipts.append(receipt)
    first, second = receipts
    assert len({ordinary.id, first.id, second.id}) == 3
    assert {each.id: each.expected_destination_id for each in through("files").files} == {
        first.id: first.expected_destination_id,
        second.id: second.expected_destination_id,
        ordinary.id: None,
    }
    assert files.raw(files.get(first.id)) == photo
    legacy = files.get(first.id).model_copy(update={"expected_destination_id": None})
    assert not files._path(legacy).exists()
    assert not files._path(legacy.model_copy(update={"expected_goes_to": None})).exists()
    for incomplete in ({}, {"expected_destination_id": first.expected_destination_id}):
        with pytest.raises(HeinzelError, match="destination changed"):
            through("file-add", **upload, expected_goes_to="Example AI", **incomplete)
    with pytest.raises(HeinzelError, match="destination changed"):
        through("file-add", **upload, expected_destination_id=second.expected_destination_id)
    with pytest.raises(HeinzelError, match="Only a picture"):
        through("file-add", name="words.txt", content="d29yZHM=", **approval)


def test_a_message_takes_it_along_and_still_shows_it_later(through, add):
    one = add("costs.csv", b"what,euro\noil,120\nsoap,3\n")
    through("chat", request_id="first", message="", things=[one.id])
    [message] = through("session").messages
    assert [(each.id, each.kind, each.name, each.sent, each.goes_at) for each in message.things] == [
        (one.id, "table", "costs.csv", True, None)
    ]
    assert through("files", unsent=True).files == []
    through("file-drop", file=one.id)
    [message] = through("session").messages
    assert [(each.name, each.here) for each in message.things] == [("costs.csv", False)]


def test_how_full_a_chat_is_names_its_files_until_they_are_taken_away(through, add, monkeypatch):
    one, two = add("costs.csv", b"what,euro\noil,120\n"), add("notes.txt", NOTES.encode())
    through("chat", request_id="first", message="", things=[one.id])
    [files] = [part for part in through("chat-context").parts if part.kind == "files"]
    assert [(each.what, each.id, each.name, each.can) for each in files.items] == [
        ("file", one.id, "costs.csv", "remove")  # what waits for the next message is not in the talk yet
    ]
    assert 0 < files.tokens < 100
    assert two.id not in str(files)
    now = datetime.now(UTC)
    parts = {"rules": 1, "talk": 1, "work": 0, "files": {one.id: 5000}, "places": [], "rate": 0.3}
    seen = Measured(at=now, model=None, limit=200_000, tokens=9000, cached=True, **parts)
    for at in (now, now - timedelta(hours=2)):  # its own files go with the question that waits, however long the pause
        monkeypatch.setattr(_context, "last_kept", lambda *_, at=at: seen.model_copy(update={"at": at}))
        [files] = [part for part in through("chat-context").parts if part.kind == "files"]
        assert 1500 <= files.tokens < 1600
    through("file-drop", file=one.id)
    assert "files" not in [part.kind for part in through("chat-context").parts]


def test_an_older_hz_whose_files_were_replaced_while_it_runs_has_the_files_switched_off(monkeypatch):
    monkeypatch.setattr(_thing_models, "users_feature_enabled", _user_features.users_feature_enabled)
    monkeypatch.setattr(_feature_flags, "SWITCHES", frozenset[str]())
    assert _thing_models.switched_on() is False


def test_a_message_without_any_says_nothing_of_things(through):
    through("chat", request_id="first", message="Hello")
    [message] = through("session").messages
    assert "things" not in message.model_dump()


@pytest.mark.parametrize(
    ("message", "things", "says"),
    [("  ", [], "add a file"), ("Hi", ["f-aaaaaa"], "no longer here"), ("Hi", ["f-aaaaaa"] * 11, "at most")],
)
def test_a_message_that_can_not_go(through, message, things, says):
    with pytest.raises(HeinzelError, match=says):
        through("chat", request_id="first", message=message, things=things)
    assert through("session").messages == []


@pytest.mark.parametrize(
    ("raw", "says"), [(b"", "empty"), (b"\0\1\2\3" * 40, "can't be opened"), (b"<svg/>\0", "can't be opened")]
)
def test_what_is_refused_says_why_with_its_name(through, raw, says):
    with pytest.raises(HeinzelError, match=says):
        through("file-add", name="thing.bin", content=base64.b64encode(raw).decode())
    assert through("files").files == []


def test_tidying_leaves_what_it_can_not_read_and_what_came_just_now(kernel, session, user, add):
    """A file of a newer hz is no waste, and a file is on the disk a moment before its line in the journal."""
    kept = add("notes.md", NOTES.encode())
    with user.local("cli"):
        crud = kernel.resolve(SessionCrud)
        files = ThingJournal(crud, session)
        folder = files.above() / session
        newer, fresh, old = (folder / f"f-{name}.film" for name in ("aaaaaa", "bbbbbb", "cccccc"))
        for path in (newer, fresh, old):
            path.write_bytes(b"film")
        os.utime(old, (0, 0))
        os.utime(newer, (0, 0))
        with crud.repository.control_writer(session) as writer:
            writer.append(CAME, key="came-newer", data={"file": "f-aaaaaa"})
        assert tidy_all(crud) == 4
        assert [path.exists() for path in (newer, fresh, old)] == [True, True, False]
        assert files.pages(files.get(kept.id)) == [NOTES]


def test_what_was_not_sent_goes_after_a_day(kernel, session, user, through, add):
    add("notes.md", NOTES.encode())
    sent = add("more.md", b"Something else.")
    through("chat", request_id="first", message="Look", things=[sent.id])
    with user.local("cli"):
        files = ThingJournal(kernel.resolve(SessionCrud), session)
        later = datetime.now(UTC) + timedelta(hours=25)
        assert [each.name for each in files.all(later)] == ["more.md"]
        assert files.tidy(later) > 0
        assert files.pages(files.get(sent.id)) == ["Something else."]


@pytest.mark.parametrize("came_from", ["chat", "web", "here"])
def test_a_sent_file_stays_as_long_as_the_talk_wherever_it_came_from(files, through, add, came_from):
    """The same bytes are one file: what the Heinzel had already is the one its person sends."""
    files.take(NOTES.encode(), "notes.md", came_from)
    never = files.take(b"Nobody sent this.", "other.md", came_from)
    one = add("notes.md", NOTES.encode())
    through("chat", request_id="first", message="Look", things=[one.id])
    years = datetime.now(UTC) + timedelta(days=1000)
    assert [each.name for each in files.all(years)] == ["notes.md"]
    assert files.tidy(years) > 0
    assert files.pages(files.get(one.id)) == [NOTES]
    assert goes_at(never) - never.came_at == timedelta(days=1 if came_from == "chat" else 30)


@pytest.mark.parametrize("name", ["files", "folders", "adding"])
def test_nobody_but_the_person_sees_them(through, name):
    with pytest.raises(HeinzelError):
        through(name, way="mcp", caller="agent")


def test_the_menu_says_which_company_reads_what_is_sent(monkeypatch, through):
    """Through the service a chat really has: one that stood in for it hid that it could not be asked."""
    monkeypatch.setattr(UserChatService, "claude_level", lambda *_: None)
    said = through("adding")
    assert (said.pictures, said.folders, said.goes_to) == (False, False, "")
    assert "No AI works here" in said.pictures_why
    monkeypatch.setattr(UserChatService, "claude_level", lambda *_: "medium")
    said = through("adding")
    assert (said.pictures, said.folders, said.goes_to) == (can_open(), True, "Claude")
    assert said.destination_id == CLAUDE_FILES.id
    plugin = SimpleNamespace(destination=PictureDestination("Example AI", "v1-" + "a" * 64))
    monkeypatch.setattr(UserChatService, "plugin_selected", lambda *_: plugin)
    assert (through("adding").goes_to, through("adding").binds_goes_to) == ("Example AI", True)
    plugin.destination = PictureDestination("example", "")
    assert (through("adding").goes_to, through("adding").binds_goes_to, through("adding").destination_id) == (
        "example",
        False,
        None,
    )

    monkeypatch.setattr(UserChatService, "plugin_selected", Mock(side_effect=HeinzelError("Choose another model")))
    assert (through("adding").folders, through("adding").folders_why) == (False, "Choose another model")


def test_a_message_that_is_tried_again_takes_the_same_files_along(through, add):
    one = add("notes.md", NOTES.encode())
    for request in ("first", "again"):
        through("chat", request_id=request, message="Look", things=[one.id])
    assert [[each.id for each in message.things] for message in through("session").messages] == [[one.id], [one.id]]


def test_dark_it_adds_nothing_and_says_so(monkeypatch, through, add):
    monkeypatch.setattr(_thing_models, "users_feature_enabled", lambda _name: False)
    said = through("adding")
    assert (said.pictures, said.folders) == (False, False)
    assert said.pictures_why
    assert through("files").files == []
    with pytest.raises(HeinzelError, match="switched off"):
        add("notes.md", NOTES.encode())


def test_switched_off_again_what_is_here_can_still_be_taken_away(monkeypatch, through, add):
    one = add("notes.md", NOTES.encode())
    monkeypatch.setattr(_thing_models, "users_feature_enabled", lambda _name: False)
    with pytest.raises(HeinzelError, match="switched off"):
        through("file-view", file=one.id)
    assert [each.id for each in through("files").files] == [one.id]
    through("file-drop", file=one.id)
    assert through("files").files == []


def test_a_large_table_is_added_up_when_it_comes_and_not_again(monkeypatch, add, user, kernel, session):
    one = add("costs.csv", b"what;euro\noil;1.120,50\nsoap;3,00\n")
    monkeypatch.setattr(_thing_text, "sums", lambda *_: pytest.fail("added up twice"))
    with user.local("cli"):
        files = ThingJournal(kernel.resolve(SessionCrud), session)
        opened = files.opened(files.get(one.id))
    assert "euro 1123.50" in opened.sums(opened.table())


def test_before_the_press_a_folder_under_git_says_that_all_ever_committed_can_be_read(monkeypatch, tmp_path, through):
    (tmp_path / "home/shop/.git").mkdir(parents=True)
    (tmp_path / "home/Letters").mkdir()
    monkeypatch.setattr(_thing_folder, "_home", lambda: tmp_path / "home")
    monkeypatch.setattr(Commands, "able", lambda *_: True)
    said = [through("folders", path=str(tmp_path / "home" / each)).history for each in ("shop", "Letters")]
    assert said == [True, False]
    through("folder-add", path=str(tmp_path / "home/shop"))
    assert [each.history for each in through("given-folders").folders] == [True]  # also one given long ago
    monkeypatch.setattr(Commands, "able", lambda *_: False)  # without commands nobody makes a copy
    assert through("folders", path=str(tmp_path / "home/shop")).history is False
    assert [each.history for each in through("given-folders").folders] == [False]


def test_a_folder_is_chosen_from_folders_alone(monkeypatch, tmp_path, through):
    home = tmp_path / "home"
    for each in ("Documents/House", "Documents/.secret", "Library/Mail"):
        (home / each).mkdir(parents=True)
    (home / "Documents" / "will.md").write_text("Everything to the cat.")
    (home / "Documents" / "House" / "boiler.md").write_text(NOTES)
    (home / "Documents" / "Way out").symlink_to(tmp_path)
    monkeypatch.setattr(_thing_folder, "_home", lambda: home)
    seen = through("folders", path=str(home / "Documents"))
    assert [each.name for each in seen.folders] == ["House"]
    assert "will" not in seen.model_dump_json()
    one = through("folder-add", path=str(home / "Documents"))
    assert (one.kind, one.name, one.files, one.sent) == ("folder", "Documents", 2, False)
    for path in (
        str(home),
        str(home / "Library"),
        str(home / "library"),
        str(home / "LIBRARY"),
        str(tmp_path),
        str(home / "Documents" / "Way out"),
        "/etc",
    ):
        with pytest.raises(HeinzelError):
            through("folder-add", path=path)


@on_a_mac
def test_a_photo_shows_small_at_once_and_large_when_pressed(add, through):
    one = add("garden.png", png(1200, 900))
    assert (one.kind, one.width, one.height) == ("picture", 1200, 900)
    small, large = (through("file-view", file=one.id, large=large) for large in (False, True))
    assert base64.b64decode(one.preview).startswith(b"\xff\xd8\xff")
    assert ((small.width, small.height), (large.width, large.height)) == ((480, 360), (1200, 900))

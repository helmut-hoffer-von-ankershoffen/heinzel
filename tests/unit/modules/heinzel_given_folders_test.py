"""The folders a person gave to one Heinzel: to look, or to look and change, until they take them back (ADR 0214)."""

import base64
import shutil
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from heinzel import CallIdentity, CurrentUser, HeinzelError
from heinzel.kernel._lets import OperationLet
from heinzel.kernel.ai._agent_writes import Caller, calling
from heinzel.modules.heinzel import _given_folders, _thing_folder, _thing_models
from heinzel.modules.heinzel._given_folders import folders_of
from heinzel.modules.heinzel._session_crud import SessionCrud
from heinzel.modules.heinzel._thing_journal import ThingJournal

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits", "switched_on")]

ALL = frozenset({"private:read", "private:write"})


@pytest.fixture
def switched_on(monkeypatch):
    monkeypatch.setattr(_thing_models, "users_feature_enabled", lambda _name: True)


@pytest.fixture
def home(monkeypatch, tmp_path) -> Path:
    home = (tmp_path / "home").resolve()
    for folder in ("Garden/Beds", "Letters", "Library/Mail", ".ssh"):
        (home / folder).mkdir(parents=True)
    (home / "Garden" / "plan.md").write_text("Roses by the wall.", encoding="utf-8")
    (home / "Letters" / "june.md").write_text("Dear all", encoding="utf-8")
    monkeypatch.setattr(_thing_folder, "_home", lambda: home)
    return home


@pytest.fixture
def kernel(make_kernel):
    return make_kernel(builtins=True)


@pytest.fixture
def user(kernel) -> CurrentUser:
    return kernel.resolve(CurrentUser)


@pytest.fixture
def heinzels(kernel, user) -> tuple[str, str]:
    with user.local("cli"):
        crud = kernel.resolve(SessionCrud)
        return crud.new_chat("one", "Pip").session_id, crud.new_chat("two", "Emma").session_id


@pytest.fixture
def files(kernel, user, heinzels):
    """What the file tools of the first Heinzel have."""
    with user.local("cli"):
        yield ThingJournal(kernel.resolve(SessionCrud), heinzels[0])


@pytest.fixture
def through(kernel, user, heinzels):
    """Call an operation as the person at the page, or as somebody else."""

    def call(name, /, session=heinzels[0], way="web-session", caller="person", **arguments):
        [let] = [let for record, let in kernel.lets(OperationLet) if (record.qualname, let.name) == ("heinzel", name)]
        identity = CallIdentity(user.owner(), way, "someone", "hz", ALL)
        with user.using(identity), calling(Caller(caller, way, attended=True)):
            return kernel.invoke(let, session_id=session, **arguments)

    return call


@pytest.fixture
def given(kernel, user, heinzels):
    """What a command of a Heinzel hears: each folder by its name, whether it may change it, and whether it is open."""

    def ask(session=heinzels[0]):
        with user.local("cli"):
            found = folders_of(kernel.resolve(SessionCrud), session)
        return [(each.name, each.change, not each.why) for each in found]

    return ask


def test_the_press_gives_a_folder_to_this_heinzel_alone(home, through, given, heinzels):
    one = through("folder-add", path=str(home / "Garden"))
    assert (one.kind, one.name, one.change, one.sent) == ("folder", "Garden", False, False)
    assert one.goes_at is None  # it is given: nobody has to send something within a day
    through("folder-add", path=str(home / "Letters"), change=True)
    assert given() == [("Garden", False, True), ("Letters", True, True)]
    assert given(heinzels[1]) == []
    shown = through("given-folders")
    assert [(each.name, each.path, each.change, each.why) for each in shown.folders] == [
        ("Garden", str(home / "Garden"), False, ""),
        ("Letters", str(home / "Letters"), True, ""),
    ]
    assert shown.machine


def test_what_it_may_do_there_is_changed_and_changed_back(home, through, given):
    through("folder-add", path=str(home / "Garden"))
    assert [each.change for each in through("give-folder", path=str(home / "Garden"), change=True).folders] == [True]
    assert given() == [("Garden", True, True)]
    # Added to another message with the other choice, that choice counts.
    assert through("folder-add", path=str(home / "Garden"), change=False).change is False
    assert given() == [("Garden", False, True)]
    with pytest.raises(HeinzelError, match="not given"):
        through("give-folder", path=str(home / "Letters"), change=True)


def test_taken_back_it_is_closed_at_once_also_for_its_file_tools(home, files, through, given):
    one = through("folder-add", path=str(home / "Garden"), change=True)
    through("chat", request_id="first", message="Look at the plan", things=[one.id])
    assert given() == [("Garden", True, True)]
    assert through("take-folder", path=str(home / "Garden")).folders == []
    assert given() == []
    with pytest.raises(HeinzelError):
        files.get(one.id)
    [message] = through("session").messages
    assert [(each.name, each.here) for each in message.things] == [("Garden", False)]
    assert through("take-folder", path=str(home / "Garden")).folders == []  # twice is once
    # And given again it only looks: what it once might do is forgotten.
    through("folder-add", path=str(home / "Garden"))
    assert given() == [("Garden", False, True)]


def test_a_folder_that_was_sent_before_there_were_two_choices_is_one_to_look_at(home, kernel, user, through, heinzels):
    one = through("folder-add", path=str(home / "Garden"))
    with user.local("cli"):
        crud = kernel.resolve(SessionCrud)
        files = ThingJournal(crud, heinzels[0])
        thing = files.get(one.id)
        with crud.repository.control_writer(heinzels[0]) as writer:
            old = thing.model_dump(mode="json", exclude={"came_at", "given", "change", "sent"})
            files._write(writer, "thing.came", old, {"file": thing.file}, turn=None)
        assert folders_of(crud, heinzels[0]) == ()  # added and never sent
    through("chat", request_id="first", message="", things=[one.id])
    with user.local("cli"):
        assert [(each.name, each.change) for each in folders_of(crud, heinzels[0])] == [("Garden", False)]


def test_a_given_folder_stays_and_a_file_that_nobody_sent_goes(home, files, through):
    through("folder-add", path=str(home / "Garden"))
    through("file-add", name="notes.md", content=base64.b64encode(b"Water the roses.").decode())
    assert [each.name for each in files.all(datetime.now(UTC) + timedelta(days=400))] == ["Garden"]


@pytest.mark.parametrize("what", ["moved", "a link", "closed"])
def test_one_that_cannot_be_used_says_why_and_is_not_open(home, tmp_path, through, given, what):
    through("folder-add", path=str(home / "Garden" / "Beds"), change=True)
    garden = home / "Garden"
    if what == "closed":
        (garden / "Beds").chmod(0)
    else:
        shutil.move(garden, tmp_path / "elsewhere")
    if what == "a link":
        garden.symlink_to(tmp_path / "elsewhere", target_is_directory=True)
    assert given() == [("Beds", True, False)]
    [shown] = through("given-folders").folders
    assert shown.why.endswith((".", "again"))
    assert through("take-folder", path=str(garden / "Beds")).folders == []  # and it can be taken back all the same
    (garden / "Beds").chmod(0o700) if what == "closed" else None


@pytest.mark.parametrize("path", ["", "Library/Mail", ".ssh", "Garden/../.ssh"])
def test_some_folders_are_never_given(home, through, given, path):
    with pytest.raises(HeinzelError):
        through("folder-add", path=str(home) + "/" + path, change=True)
    assert given() == []


@pytest.mark.parametrize("name", ["given-folders", "give-folder", "take-folder"])
def test_nobody_but_the_person_gives_or_takes(home, through, given, name):
    through("folder-add", path=str(home / "Garden"))
    more = {} if name == "given-folders" else {"path": str(home / "Garden")}
    more |= {"change": True} if name == "give-folder" else {}
    with pytest.raises(HeinzelError):
        through(name, way="mcp", caller="agent", **more)
    assert given() == [("Garden", False, True)]


def test_switched_off_nothing_is_open_and_all_can_be_taken_back(monkeypatch, home, files, through, given):
    through("folder-add", path=str(home / "Garden"), change=True)
    monkeypatch.setattr(_given_folders, "switched_on", lambda: False)
    assert given() == []
    monkeypatch.setattr(_thing_models, "users_feature_enabled", lambda _name: False)
    assert through("given-folders").folders == []
    through("take-folder", path=str(home / "Garden"))
    assert files.folders() == []

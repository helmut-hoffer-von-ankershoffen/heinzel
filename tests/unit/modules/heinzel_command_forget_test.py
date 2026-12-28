"""A chat that is deleted takes its commands along, and nobody else's (ADR 0224)."""

import os
import signal
import sqlite3
import time

import pytest

from heinzel import HeinzelError
from heinzel.modules.heinzel import _command_forget, _commands
from heinzel.modules.heinzel._command_forget import forget
from heinzel.modules.heinzel._command_mark import inside
from heinzel.modules.heinzel._command_models import Asked, Ended
from heinzel.modules.heinzel._commands import Turn
from heinzel.modules.heinzel._given_folders import GivenTo
from heinzel.testing import scaled
from tests.unit.modules.heinzel_command_test import (
    hands_on,  # noqa: F401 - a fixture
    ids,
    one,
    pip,  # noqa: F401 - a fixture
)
from tests.unit.modules.heinzel_thing_operations_test import on_a_mac

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits", "hands_on"), on_a_mac]


def left_of(state, session: str) -> list[str]:
    """Every file of the commands that still names this chat."""
    places = [*(state / "heinzel-commands").rglob("*"), *(state / "heinzel-space").rglob("*")]
    return [
        str(each)
        for each in places
        if session in str(each) or (each.is_file() and session.encode() in each.read_bytes())
    ]


def begin(pip, name: str, command: str, **more) -> str:  # noqa: F811
    """Start it as the tool does, without a whole answer around it, and wait for it if it is in the foreground."""
    with pip.user.local("web-session"):
        [started] = pip.commands.start([Asked(name=name, command=command, **more)], Turn("turn", watched=True))
        pip.commands.wait([started], lambda: False)
    assert started.about is not None, started.problem
    return started.about.id


def test_a_deleted_chat_takes_its_commands_along(pip, monkeypatch, tmp_path):  # noqa: F811
    given = tmp_path.resolve() / "garden"
    given.mkdir()
    monkeypatch.setattr(_commands, "folders_of", lambda *_: (GivenTo(given, "garden", change=True),))
    begin(pip, "Secret plan", "echo tulip > new.txt; echo x > ~/x; chflags uchg ~/x", folder=str(given))
    monkeypatch.setattr(_commands, "folders_of", lambda *_: ())  # taken back before
    runs = begin(pip, "Secret wait", "echo x > hers.txt; sleep 300", background=True)
    until = time.monotonic() + scaled(10)
    while not ((hers := pip.files / "hers.txt").exists() and hers.stat().st_size) and time.monotonic() < until:
        time.sleep(scaled(0.02))  # it began in the background, and is ended below
    state, gone = pip.kernel.settings.state_dir.resolve(), pip.session
    assert (given / "new.txt").read_text() == "tulip\n"
    assert left_of(state, gone)
    with pip.user.local("web-session"):
        forget(pip.crud, gone)
        assert inside(runs) == []
        assert left_of(state, gone) == []
        assert not [each for each in (state / "heinzel-space").rglob("*.sqlite") if b"Secret" in each.read_bytes()]
        forget(pip.crud, gone)
    assert (pip.files / "hers.txt").read_text() == "x\n"


def test_another_chat_keeps_its_commands_and_its_names(pip):  # noqa: F811
    pip.run(one("echo x > hers.txt", "Hers"))
    gone = pip.session
    with pip.user.local("cli"):
        pip.session = pip.crud.new_chat("another", "Tom").session_id
    [stays] = ids(pip.run(one("echo y > his.txt", "His")))
    with pip.user.local("web-session"):
        forget(pip.crud, gone)
        assert pip.commands.get(stays).ended.how == "ended"
        whose = {each.path: each.whose for each in pip.commands.record().changes()}
    assert whose == {"hers.txt": (("", "", ""),), "his.txt": ((pip.session, stays, "His"),)}


def test_what_cannot_be_ended_keeps_all_and_can_be_asked_again(pip, monkeypatch):  # noqa: F811
    [command] = ids(pip.run(one("sleep 300", background=True)))
    place = pip.commands._mine / command
    with pip.user.local("web-session"):
        monkeypatch.setattr(_command_forget, "end", lambda *_: Ended(how="retired", gone=False))
        monkeypatch.setattr(_command_forget, "end_inside", lambda _command: False)
        with pytest.raises(HeinzelError, match="can't be ended"):
            forget(pip.crud, pip.session)
        assert place.exists()
        monkeypatch.undo()
        forget(pip.crud, pip.session)
        assert not place.parent.exists()


def test_a_keeper_that_was_killed_leaves_nothing_to_a_deleted_chat(pip):  # noqa: F811
    from heinzel.modules.heinzel._command_ending import keeper_of

    [command] = ids(pip.run(one("sleep 300", background=True)))
    os.kill(keeper_of(pip.commands._mine / command), signal.SIGKILL)
    time.sleep(scaled(0.2))
    with pip.user.local("web-session"):
        forget(pip.crud, pip.session)
    assert inside(command) == []
    assert not pip.commands._mine.exists()


def test_a_chat_that_is_gone_starts_nothing(pip):  # noqa: F811
    with pip.user.local("web-session"):
        pip.crud.retire(pip.session, "retire", origin="web-session")
        with pytest.raises(HeinzelError, match="runs no commands"):
            pip.commands.start([], Turn("turn", watched=True))
        assert not pip.commands._mine.exists()


def test_only_a_chat_can_be_named_and_a_list_in_use_is_told(pip, monkeypatch):  # noqa: F811
    pip.run(one("echo x > a.txt"))
    with pip.user.local("web-session"):
        with pytest.raises(ValueError, match="pattern"):
            forget(pip.crud, "../heinzel-sessions")
        monkeypatch.setattr(_command_forget.sqlite3, "connect", lambda *_, **__: broken())
        with pytest.raises(HeinzelError, match="still names this chat"):
            forget(pip.crud, pip.session)


def broken():
    raise sqlite3.OperationalError

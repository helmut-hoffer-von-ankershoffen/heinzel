"""Once commands are switched off none goes on, and what ran stays in the list (ADR 0224)."""

import pytest

from heinzel import CurrentUser, HeinzelError
from heinzel.modules.heinzel import _command_kept as kept
from heinzel.modules.heinzel import _command_known
from heinzel.modules.heinzel._command_ended import tell
from heinzel.modules.heinzel._command_forget import forget
from heinzel.modules.heinzel._command_mark import inside
from heinzel.modules.heinzel._command_models import Asked
from heinzel.modules.heinzel._command_operations import command_jobs
from heinzel.modules.heinzel._command_tools import HandTools
from heinzel.modules.heinzel._commands import Turn
from heinzel.services.core import _heinzel_news
from tests.unit.modules.heinzel_command_beside_test import another, wait_for
from tests.unit.modules.heinzel_command_test import (
    ids,
    one,
    woken,  # noqa: F401 - a fixture
)
from tests.unit.modules.heinzel_made_files_test import Work
from tests.unit.modules.heinzel_on_by_default_test import person_says
from tests.unit.modules.heinzel_thing_operations_test import on_a_mac

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits"), on_a_mac]


@pytest.fixture
def pip(make_kernel) -> Work:
    kernel = make_kernel(builtins=True)
    return Work(kernel, kernel.resolve(CurrentUser))


@pytest.mark.parametrize("by", ["the list", "the service", "its person"])
def test_what_runs_ends_when_commands_are_switched_off(pip, woken, by):  # noqa: F811
    [command] = ids(pip.run(one("echo x > new.txt; sleep 60", network=True, background=True)))
    wait_for(pip.files / "new.txt")
    person_says("heinzel_hands = false")
    if by == "the list":
        listed = pip.through("commands")
        assert (listed.able, listed.running) == (False, [])
    elif by == "the service":
        with pip.user.local("daemon"):
            [job] = command_jobs(pip.kernel, pip.crud)
            job.func()
    else:
        pip.through("command-stop", command=command)
    assert inside(command) == []
    listed = pip.through("commands")
    assert [(each.id, each.state) for each in listed.ended] == [(command, "stopped")]
    if by != "its person":
        assert "commands were switched off" in listed.ended[0].words
    with pip.user.local("web-session"):
        tell(pip.kernel, pip.session, command)
        assert pip.commands.record().mark_of("new.txt") == 2  # noted all the same
        assert command_jobs(pip.kernel, pip.crud) == []
    assert woken == []  # its person knows, so no Heinzel answers for it
    with pytest.raises(HeinzelError, match="you switch them on in Settings, Heinzels"):
        pip.through("run-command", name="Try", command="true")


@pytest.mark.parametrize("background", [False, True])
def test_an_answer_at_work_starts_none_once_they_are_switched_off(pip, background):
    with pip.user.local("web-session"):
        tools = HandTools(pip.crud, pip.session, pip.kernel)
        assert "run" in tools.names
        person_says("heinzel_hands = false")
        with pytest.raises(HeinzelError, match="Commands were switched off on this Mac"):  # what the Heinzel hears
            tools.dispatch("run", {"commands": [one("echo x > new.txt", background=background)]})
    assert pip.commands.everybodys() == []
    assert not (pip.files / "new.txt").exists()


def test_only_what_has_the_network_ends_when_that_is_switched_off(pip, woken):  # noqa: F811
    with pip.user.local("web-session"):
        pip.run(one("echo x > a.txt; sleep 60", "Online", network=True, background=True))
        pip.run(one("echo x > b.txt; sleep 60", "At home", background=True))
    wait_for(pip.files / "a.txt")
    wait_for(pip.files / "b.txt")
    person_says("heinzel_hands_network = false")
    with pip.user.local("daemon"):
        [job] = command_jobs(pip.kernel, pip.crud)
        job.func()
    listed = pip.through("commands")
    assert [each.name for each in listed.running] == ["At home"]
    [online] = listed.ended
    assert (online.name, online.state) == ("Online", "stopped")
    assert "web access for commands was switched off" in online.words
    assert inside(online.id) == []
    with pip.user.local("web-session"):
        tell(pip.kernel, pip.session, online.id)
    assert woken == []
    pip.through("command-stop")


@pytest.mark.parametrize("wrong", ["heinzel_hands = fal", 'ui_port = "larch"'])
def test_settings_hz_cannot_read_end_nothing_and_start_nothing(pip, wrong):
    pip.run(one("echo x > a.txt; sleep 60", network=True, background=True))
    wait_for(pip.files / "a.txt")
    person_says(wrong)
    with pytest.raises(HeinzelError, match="can't read its settings"):
        pip.through("run-command", name="Try", command="true")
    listed = pip.through("commands")
    assert (listed.able, len(listed.running)) == (False, 1)
    assert "can't read its settings" in listed.why
    with pip.user.local("web-session"), pytest.raises(HeinzelError, match="can't read its settings"):
        pip.commands.start([Asked(name="Try", command="true")], Turn("turn", watched=True))
    person_says(f"heinzel-hands = false\n{wrong}")  # said plainly beside what is wrong
    assert len(pip.through("commands").running) == (1 if wrong.startswith("heinzel_hands") else 0)
    pip.through("command-stop")


def test_what_a_command_changed_comes_back_with_everything_switched_off(pip):
    (pip.files / "list.txt").write_text("one\n")
    pip.run(one("echo two >> list.txt", "Add two"))
    person_says("heinzel_hands = false\nheinzel_things = false")
    [change] = pip.through("done-files").files
    assert (change.path, change.who[0].name) == ("list.txt", "Add two")
    root = pip.user.directory.parent
    before = _heinzel_news.number(root)
    pip.through("space-restore", number=change.number)
    assert (pip.files / "list.txt").read_text() == "one\n"
    assert "notes" in {part for word in _heinzel_news.since(root, before) or () for part in word.parts}


def test_nothing_of_a_deleted_chat_stays_in_memory(pip, monkeypatch):
    monkeypatch.setattr(kept, "_READ", {})
    monkeypatch.setattr(_command_known, "KEPT", -10.0)  # long ago
    pip.run(one("echo x", "Keep this"))
    with pip.user.local("web-session"):
        assert pip.commands.pack() == 1
        folder = pip.commands._mine
        assert [each.about.name for each in kept.every(folder)] == ["Keep this"]
        kept_chat = dict(kept._READ)
    another(pip, "Ada")
    pip.run(one("echo x", "Secret plan"))
    gone = pip.session
    with pip.user.local("web-session"):
        assert pip.commands.pack() == 1
        folder = pip.commands._mine
        assert [each.about.name for each in kept.every(folder)] == ["Secret plan"]
        known = dict(kept._READ)
        forget(pip.crud, gone)
        assert kept_chat == kept._READ
        kept._READ.update(known)  # another process of hz, which read them too
    another(pip, "Tom")
    with pip.user.local("web-session"):
        assert kept.every(pip.commands._mine) == []
    assert kept_chat == kept._READ

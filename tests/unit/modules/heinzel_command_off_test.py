"""Once commands are switched off none goes on, and what ran stays in the list (ADR 0224)."""

import pytest

from heinzel import CurrentUser, HeinzelError
from heinzel.modules.heinzel import _command_kept as kept
from heinzel.modules.heinzel import _commands
from heinzel.modules.heinzel._command_ended import tell
from heinzel.modules.heinzel._command_forget import forget
from heinzel.modules.heinzel._command_mark import inside
from heinzel.modules.heinzel._command_operations import command_jobs
from tests.unit.modules.heinzel_command_beside_test import another, wait_for
from tests.unit.modules.heinzel_command_test import (
    ids,
    one,
    woken,  # noqa: F401 - a fixture
)
from tests.unit.modules.heinzel_made_files_test import (
    Work,
    all_on,  # noqa: F401 - a fixture
)
from tests.unit.modules.heinzel_thing_operations_test import on_a_mac

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits", "all_on"), on_a_mac]


@pytest.fixture
def pip(make_kernel) -> Work:
    kernel = make_kernel(builtins=True)
    return Work(kernel, kernel.resolve(CurrentUser))


@pytest.mark.parametrize("by", ["the list", "the service", "its person"])
def test_what_runs_ends_when_commands_are_switched_off(pip, monkeypatch, woken, by):  # noqa: F811
    [command] = ids(pip.run(one("echo x > new.txt; sleep 60", network=True, background=True)))
    wait_for(pip.files / "new.txt")
    monkeypatch.setattr(_commands, "users_feature_enabled", lambda _name: False)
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
    with pytest.raises(HeinzelError):
        pip.through("run-command", name="Try", command="true")


def test_nothing_of_a_deleted_chat_stays_in_memory(pip, monkeypatch):
    pip.run(one("echo x", "Secret plan"))
    monkeypatch.setattr(_commands, "KEPT", -10.0)  # long ago
    gone = pip.session
    with pip.user.local("web-session"):
        assert pip.commands.pack() == 1
        folder = pip.commands._mine
        assert [each.about.name for each in kept.every(folder)] == ["Secret plan"]
        known = dict(kept._READ)
        forget(pip.crud, gone)
        assert kept._READ == {}
        kept._READ.update(known)  # another process of hz, which read them too
    another(pip, "Tom")
    with pip.user.local("web-session"):
        assert kept.every(pip.commands._mine) == []
    assert kept._READ == {}

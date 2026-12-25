"""How a program in a folder starts, what it gets, how it ends, and which folder is refused (ADR 0194)."""

import os
import signal
import subprocess
import time

import pytest

from heinzel.modules.heinzel import _job_commands as runner
from heinzel.testing import process_hang, scaled

pytestmark = [pytest.mark.unit, pytest.mark.timeout(scaled(60))]


@pytest.fixture
def home(tmp_path, monkeypatch):
    home = tmp_path.resolve() / "home"
    home.mkdir(mode=0o700)
    monkeypatch.setenv("HOME", str(home))
    return home


@pytest.fixture
def folder(home):
    folder = home / "garden"
    folder.mkdir(mode=0o755)
    return folder


def ran(folder, line, *, limit=30.0, **watch):
    """A line for `sh`, started the way the caller has to and followed to its end."""
    process = subprocess.Popen(
        ["sh", "-c", line],
        cwd=folder,
        env=runner.environment(),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        start_new_session=True,
    )
    return runner.until_it_ends(process, time.monotonic(), scaled(limit), runner.Watch(**watch), "Look")


def gone(pid):
    deadline = time.monotonic() + process_hang()
    while time.monotonic() < deadline:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return True
        time.sleep(scaled(0.02))
    return False


# How it starts and what it gets --------------------------------------------------------------------------------------


def test_it_gets_five_variables_and_nothing_of_hz(folder, home, monkeypatch):
    monkeypatch.setenv("ACME_SECRET", "private-input")
    monkeypatch.setenv("SSH_AUTH_SOCK", "/private-input")
    told = ran(folder, "env").printed.text()
    names = {line.partition("=")[0] for line in told.splitlines()}
    assert names - {"PWD", "SHLVL", "_", "OLDPWD"} == {"PATH", "HOME", "USER", "LANG", "TMPDIR"}
    assert f"PATH={home}/.local/bin:/opt/homebrew/bin:/usr/bin:/bin\n" in told


def test_who_watches_hears_the_number_of_the_group(folder):
    heard = []
    ended = ran(folder, "echo $$", began=lambda says, group: heard.append((says, group)))
    assert (ended.how, ended.code, heard) == ("itself", 0, [("Look", int(ended.printed.text()))])


# The folder ----------------------------------------------------------------------------------------------------------


def _other(folder, home):
    del home
    folder.rename(folder.with_name("moved"))
    folder.symlink_to(folder.with_name("moved"))


def _file(folder, home):
    del home
    folder.rmdir()
    folder.touch()


@pytest.mark.parametrize(
    ("change", "says"),
    [
        (lambda folder, _: folder.rmdir(), "is not there"),
        (_other, "leads to another place"),
        (_file, "leads to another place"),
        (lambda folder, _: folder.chmod(0o775), "Other people can write"),
        (lambda folder, _: folder.chmod(0o757), "Other people can write"),
        (lambda _, home: home.chmod(0o770), "can replace the folder"),
    ],
    ids=["gone", "a-link", "a-file", "group", "others", "above"],
)
def test_a_folder_that_changed_is_refused(folder, home, change, says):
    assert runner.folder_problem(str(folder)) == ""
    change(folder, home)
    assert says in runner.folder_problem(str(folder))


def test_nothing_runs_in_the_home_folder_above_it_or_in_somebody_else_s(home, monkeypatch, folder):
    for place in (home, home.parent, "/"):
        assert "home folder" in runner.folder_problem(str(place))
    assert runner.folder_problem("/usr/bin") == "The folder /usr/bin belongs to somebody else."
    monkeypatch.setattr(runner.os, "getuid", lambda: os.geteuid() + 1)
    assert "belongs to somebody else" in runner.folder_problem(str(folder))


# How it ends ---------------------------------------------------------------------------------------------------------


def test_a_command_that_hangs_is_ended_with_everything_it_started(folder):
    line = "trap '' TERM; (trap '' TERM; echo $$; exec sleep 600) & echo $! $$; wait; sleep 600"
    ended = ran(folder, line, limit=1)
    assert (ended.how, ended.code) == ("time", -signal.SIGKILL)
    pids = {int(word) for word in ended.printed.text().split()}
    assert len(pids) == 2
    assert all(gone(pid) for pid in pids)


def test_what_a_command_leaves_running_ends_with_it(folder):
    ended = ran(folder, "sleep 600 >/dev/null 2>&1 & echo $!")
    assert (ended.how, ended.code) == ("itself", 0)
    assert gone(int(ended.printed.text()))


LEAVES = """
import os, time
if os.fork() == 0:
    os.setsid()
    print(os.getpid(), flush=True)
    time.sleep(600)
time.sleep(0.5)
"""


def test_a_program_that_left_the_group_is_left_alone_and_its_output_is_not_whole(folder):
    (folder / "leaves.py").write_text(LEAVES)
    ended = ran(folder, "exec python3 leaves.py")
    left = int(ended.printed.text())
    try:
        assert (ended.how, ended.code, ended.printed.whole) == ("itself", 0, False)
        os.kill(left, 0)  # still there
    finally:
        os.kill(left, signal.SIGKILL)


def test_when_hz_stops_the_running_command_ends(folder):
    began = time.monotonic()
    ended = ran(folder, "echo $$; sleep 600", stop=lambda: time.monotonic() - began > 1)
    assert ended.how == "stop"
    assert gone(int(ended.printed.text()))


def test_a_failure_of_hz_itself_ends_the_command_too(folder):
    calls = []

    def fails():
        calls.append(None)
        if len(calls) > 5:
            raise KeyboardInterrupt
        return False

    with pytest.raises(KeyboardInterrupt):
        ran(folder, "echo $$ > pid; exec sleep 600", stop=fails)
    pid = int((folder / "pid").read_text())
    with pytest.raises(ChildProcessError):  # nobody is left, not even to be taken away
        os.waitpid(pid, 0)


def test_nothing_is_signalled_once_the_leader_is_not_ours_any_more(folder, monkeypatch):
    signalled = []
    monkeypatch.setattr(runner.os, "killpg", lambda *said: signalled.append(said))
    monkeypatch.setattr(runner.os, "waitid", lambda *_: os.waitpid(-1, 0) and None)
    with pytest.raises(ChildProcessError):
        ran(folder, "true")
    assert signalled == []


# What it prints ------------------------------------------------------------------------------------------------------


def test_a_flood_is_cut(folder):
    printed = ran(folder, "yes 0123456789abcdef | head -c 3000000; yes error | head -c 3000000 >&2").printed
    assert (printed.cut, printed.whole) == (True, True)
    assert runner.KEPT <= len(printed.text().encode()) <= runner.KEPT + 100


def test_an_endless_flood_ends_at_the_time_limit(folder):
    ended = ran(folder, "exec yes", limit=1)
    assert (ended.how, ended.printed.cut) == ("time", True)


def test_bytes_that_are_no_text_and_both_streams_are_kept(folder):
    ended = ran(folder, r"printf 'a\377b\000c'; printf 'careful' >&2")
    assert ended.printed.text() == "a\ufffdb\0c\n[Written to standard error:]\ncareful"

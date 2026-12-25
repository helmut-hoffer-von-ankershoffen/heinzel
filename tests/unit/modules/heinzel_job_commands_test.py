"""The commands of an approved job: how they start, what they get, how they end, and what counts as an answer."""

import json
import os
import signal
import time
from datetime import date

import pytest

from heinzel.modules.heinzel import _job_commands as runner
from heinzel.modules.heinzel._job_models import JobCommand, MayCommands
from heinzel.testing import process_hang, scaled

pytestmark = [pytest.mark.unit, pytest.mark.timeout(scaled(60))]

DAY = date(2027, 3, 1)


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


def shell(line, **more):
    """A command that is a line for `sh`, which the person would have approved as the three words it is."""
    return JobCommand(says="It says something.", argv=["sh", "-c", line], **more)


def ran(folder, *commands, **more):
    return runner.run_commands([MayCommands(folder=str(folder), commands=list(commands))], DAY, runner.Watch(**more))


def one(folder, command, **more):
    (only,) = ran(folder, command, **more)
    return only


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


def test_a_command_answers_from_its_folder_with_the_words_as_they_are(folder):
    command = JobCommand(says="Its words.", argv=["printf", "%s|", "$HOME", "a b", "*", "; rm -rf x", "{today}x"])
    answer = one(folder, command).answer
    assert (answer.outcome, answer.output, answer.exit_code) == ("answered", "$HOME|a b|*|; rm -rf x|{today}x|", 0)
    assert one(folder, shell("pwd -P")).answer.output == f"{folder}\n"


def test_only_the_whole_words_today_and_yesterday_become_dates(folder):
    command = JobCommand(says="Dates.", argv=["echo", "{today}", "{yesterday}", "--day={today}", "{tomorrow}"])
    answer = one(folder, command).answer
    assert answer.output == "2027-03-01 2027-02-28 --day={today} {tomorrow}\n"
    assert answer.command == "echo 2027-03-01 2027-02-28 '--day={today}' '{tomorrow}'"


def test_it_gets_five_variables_no_input_and_no_open_file(folder, home, monkeypatch):
    monkeypatch.setenv("ACME_SECRET", "private-input")
    monkeypatch.setenv("SSH_AUTH_SOCK", "/private-input")
    told = one(folder, JobCommand(says="All of it.", argv=["env"])).answer.output
    names = {line.partition("=")[0] for line in told.splitlines()}
    assert names == {"PATH", "HOME", "USER", "LANG", "TMPDIR"}
    assert f"PATH={home}/.local/bin:/opt/homebrew/bin:/usr/bin:/bin\n" in told
    kept = os.open(folder / "kept", os.O_RDWR | os.O_CREAT, 0o600)
    os.set_inheritable(kept, True)  # noqa: FBT003 - takes no keyword
    try:
        answer = one(folder, shell(f"cat; if (: <&{kept}) 2>/dev/null; then echo open; else echo closed; fi")).answer
    finally:
        os.close(kept)
    assert answer.output == "closed\n"  # and `cat` came to the end of its input at once


def test_a_program_is_found_in_four_folders_and_nowhere_else(folder, home, tmp_path, monkeypatch):
    own, elsewhere = home / ".local" / "bin", tmp_path / "elsewhere"
    for place in (own, elsewhere, folder):
        place.mkdir(parents=True, exist_ok=True)
    for name, place in (("mine", own), ("other", elsewhere), ("here", folder)):
        (place / name).write_text("#!/bin/sh\necho found\n")
        (place / name).chmod(0o755)
    monkeypatch.setenv("PATH", f"{elsewhere}:{os.environ['PATH']}")
    assert one(folder, JobCommand(says="Mine.", argv=["mine"])).answer.output == "found\n"
    for name in ("other", "here", "./here", str(elsewhere / "other")):
        answer = one(folder, JobCommand(says="Not mine.", argv=[name])).answer
        assert (answer.outcome, answer.output, answer.exit_code) == ("missing", "", None)
        assert name in answer.note


def test_a_program_that_can_not_start_is_not_known(folder, home):
    own = home / ".local" / "bin"
    own.mkdir(parents=True)
    (own / "broken").write_text("#!/no/such/interpreter\n")
    (own / "broken").chmod(0o755)
    answer = one(folder, JobCommand(says="Broken.", argv=["broken"])).answer
    assert (answer.outcome, answer.note[:25]) == ("failed", "It could not be started: ")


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
def test_nothing_runs_in_a_folder_that_changed(folder, home, change, says):
    assert runner.folder_problem(str(folder)) == ""
    change(folder, home)
    answers = [each.answer for each in ran(folder, shell("touch ran"), shell("touch ran"))]
    assert {answer.outcome for answer in answers} == {"not-run"}
    assert all(says in answer.note for answer in answers)
    assert not (folder / "ran").exists()


def test_nothing_runs_in_the_home_folder_above_it_or_in_somebody_else_s(home, monkeypatch, folder):
    for place in (home, home.parent, "/"):
        assert "home folder" in runner.folder_problem(str(place))
    assert runner.folder_problem("/usr/bin") == "The folder /usr/bin belongs to somebody else."
    monkeypatch.setattr(runner.os, "getuid", lambda: os.geteuid() + 1)
    assert "belongs to somebody else" in runner.folder_problem(str(folder))


def test_the_folder_is_looked_at_again_before_every_command(folder):
    first, second = (each.answer for each in ran(folder, shell("chmod 777 ."), shell("touch ran")))
    assert (first.outcome, second.outcome) == ("answered", "not-run")
    assert not (folder / "ran").exists()


# How it ends ---------------------------------------------------------------------------------------------------------


def test_a_command_that_hangs_is_ended_with_everything_it_started(folder):
    line = "trap '' TERM; (trap '' TERM; echo $$; exec sleep 600) & echo $! $$; wait; sleep 600"
    answer = one(folder, shell(line, timeout_seconds=1)).answer
    assert (answer.outcome, answer.exit_code) == ("timed-out", None)
    assert "1 seconds" in answer.note
    pids = {int(word) for word in answer.output.split()}
    assert len(pids) == 2
    assert all(gone(pid) for pid in pids)


def test_what_a_command_leaves_running_ends_with_it(folder):
    answer = one(folder, shell("sleep 600 >/dev/null 2>&1 & echo $!")).answer
    assert answer.outcome == "answered"
    assert gone(int(answer.output))


LEAVES = """
import os, sys, time
if os.fork() == 0:
    os.setsid()
    print(os.getpid(), flush=True)
    time.sleep(600)
time.sleep(0.5)
"""


def test_a_program_that_left_the_group_is_left_alone_and_the_answer_is_not_known(folder):
    (folder / "leaves.py").write_text(LEAVES)
    answer = one(folder, JobCommand(says="Leaves.", argv=["python3", "leaves.py"])).answer
    left = int(answer.output)
    try:
        assert (answer.outcome, answer.exit_code) == ("failed", 0)
        assert "goes on" in answer.note
        os.kill(left, 0)  # still there
    finally:
        os.kill(left, signal.SIGKILL)


def test_when_hz_stops_the_running_command_ends_and_no_other_one_starts(folder):
    began = time.monotonic()
    answers = ran(folder, shell("echo $$; sleep 600"), shell("touch ran"), stop=lambda: time.monotonic() - began > 1)
    first, second = (each.answer for each in answers)
    assert (first.outcome, second.outcome) == ("failed", "not-run")
    assert "hz was stopped" in first.note
    assert "hz was stopped" in second.note
    assert gone(int(first.output))
    assert not (folder / "ran").exists()


def test_a_failure_of_hz_itself_ends_the_command_too(folder):
    calls = []

    def fails():
        calls.append(None)
        if len(calls) > 5:
            raise KeyboardInterrupt
        return False

    with pytest.raises(KeyboardInterrupt):
        ran(folder, shell("echo $$ > pid; exec sleep 600"), stop=fails)
    assert calls
    pid = int((folder / "pid").read_text())
    with pytest.raises(ChildProcessError):  # nobody is left, not even to be taken away
        os.waitpid(pid, 0)


def test_nothing_is_signalled_once_the_leader_is_not_ours_any_more(folder, monkeypatch):
    signalled = []
    monkeypatch.setattr(runner.os, "killpg", lambda *said: signalled.append(said))
    monkeypatch.setattr(runner.os, "waitid", lambda *_: os.waitpid(-1, 0) and None)

    answer = one(folder, shell("true")).answer
    assert (answer.outcome, signalled) == ("failed", [])
    assert "not known" in answer.note


def test_all_commands_together_have_a_limit(folder, monkeypatch):
    monkeypatch.setattr(runner, "TOGETHER", runner.timedelta(seconds=1))
    first, second = (each.answer for each in ran(folder, shell("sleep 600"), shell("touch ran")))
    assert (first.outcome, second.outcome) == ("timed-out", "not-run")
    assert "used up" in second.note


# What counts as an answer --------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("line", "codes", "outcome", "code"),
    [
        ("exit 0", [0], "answered", 0),
        ("exit 1", [0], "failed", 1),
        ("exit 1", [0, 1], "answered", 1),
        ("exit 0", [1], "failed", 0),
        ("kill -9 $$", [0, 9, 137], "failed", None),
    ],
)
def test_only_an_agreed_exit_code_is_an_answer(folder, line, codes, outcome, code):
    answer = one(folder, shell(line, codes=codes)).answer
    assert (answer.outcome, answer.exit_code) == (outcome, code)
    assert bool(answer.note) is (outcome != "answered")


def test_a_flood_is_cut_and_not_known(folder):
    result = one(folder, shell("yes 0123456789abcdef | head -c 3000000; yes error | head -c 3000000 >&2"))
    assert (result.answer.outcome, result.answer.cut, result.answer.exit_code) == ("failed", True, 0)
    assert runner.KEPT <= len(result.answer.output.encode()) <= runner.KEPT + 100
    assert "more than 512 KiB" in result.answer.note
    assert len(result.heard.encode()) <= runner.HEARD


def test_an_endless_flood_ends_at_the_time_limit(folder):
    result = one(folder, JobCommand(says="Floods.", argv=["yes"], timeout_seconds=1))
    assert (result.answer.outcome, result.answer.cut) == ("timed-out", True)


def test_bytes_that_are_no_text_and_both_streams_are_kept(folder):
    result = one(folder, shell(r"printf 'a\377b\000c'; printf 'careful' >&2"))
    assert result.answer.outcome == "answered"
    assert result.answer.output == "a\ufffdb\0c\n[Written to standard error:]\ncareful"
    assert result.heard == result.answer.output


def test_what_the_heinzel_can_not_hear_to_the_end_is_not_known_to_it(folder):
    whole = "head -c {} /dev/zero | tr '\\0' x".format
    result = one(folder, shell(whole(runner.HEARD)))
    assert (result.answer.outcome, result.answer.cut, len(result.heard)) == ("answered", False, runner.HEARD)
    result = one(folder, shell(whole(runner.HEARD + 1)))
    assert (result.answer.outcome, result.answer.cut, len(result.heard)) == ("failed", True, runner.HEARD)
    assert len(result.answer.output) == runner.HEARD + 1  # the run keeps all of it
    assert "only the beginning" in result.answer.note
    results = ran(folder, *(shell(whole(runner.HEARD - 1)) for _ in range(5)), shell("echo last"))
    assert [each.answer.outcome for each in results] == ["answered"] * 4 + ["failed"] * 2
    assert sum(len(each.heard) for each in results) == runner.HEARD_TOGETHER


def test_the_heinzel_hears_only_the_keys_that_were_chosen(folder):
    said = {"stale": ["a"], "due": {"items": 3, "secret": "private-input"}, "text": "private-input \ud800"}
    (folder / "said.json").write_text(json.dumps(said))
    show = {"says": "It.", "argv": ["cat", "said.json"]}
    result = one(folder, JobCommand(**show, keep=["stale", "due.items", "due.none", "text.deeper"]))
    assert json.loads(result.heard) == {"stale": ["a"], "due.items": 3}
    assert (result.answer.outcome, result.answer.note) == ("answered", "Missing in its answer: due.none, text.deeper.")
    assert "private-input" in result.answer.output  # the run keeps all of it
    assert one(folder, JobCommand(**show, keep=["text"])).heard.endswith('private-input ?"\n}')
    result = one(folder, JobCommand(**show, keep=["none", "due.none"]))
    assert result.answer.outcome == "failed"
    assert "none of the keys" in result.answer.note


@pytest.mark.parametrize("said", ["", "all is well", '{"stale": tr', "[" * 200_000, "[1]", "1" * 5000])
def test_an_answer_that_is_no_json_object_is_not_known(folder, said):
    (folder / "said").write_text(said)
    answer = one(folder, JobCommand(says="It.", argv=["cat", "said"], keep=["stale"])).answer
    assert answer.outcome == "failed"
    assert "JSON" in answer.note or "none of the keys" in answer.note


def test_every_command_gets_its_turn_in_order_whatever_became_of_the_one_before(folder):
    lines = ("echo 1 >> order", "echo 2 >> order; exit 3", "echo 3 >> order")
    assert [each.answer.outcome for each in ran(folder, *map(shell, lines))] == ["answered", "failed", "answered"]
    assert (folder / "order").read_text() == "1\n2\n3\n"

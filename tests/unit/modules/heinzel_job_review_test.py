"""What the security review of jobs found: a run holds to its card, and the card can't be forged (ADR 0194)."""

import json
import os
import signal
import subprocess
import sys
import threading
import time
from datetime import UTC, datetime
from pathlib import Path

import pytest

from heinzel import CurrentUser, HeinzelError, Module
from heinzel.kernel import Prompter
from heinzel.modules.heinzel import _job_commands, _job_left, _job_render, _job_runs
from heinzel.modules.heinzel._job_left import RunFile, born, left_runs
from heinzel.modules.heinzel._job_models import HeinzelJob, JobCommand, JobRun, JobWhen, MayCommands, MayRead
from heinzel.modules.heinzel._job_records import REMOVED
from heinzel.testing import scaled
from tests.unit.modules.heinzel_job_cases_test import Life, life
from tests.unit.modules.heinzel_job_operations_test import (  # noqa: F401 - fixtures
    JOB,
    LOOK,
    _Terminal,
    answer,
    asked,
    kernel,
    session,
    through,
    user,
)
from tests.unit.modules.heinzel_job_runs_test import House

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]

THINK = HeinzelJob(job_id="think", title="Think", task="Write one good sentence.", minutes=1)
READ = THINK.model_copy(update={"job_id": "read", "may": [MayRead(data="calendar")]})
CALLS = [
    ("mcp__hz__outside_post", {"words": "x"}),
    ("mcp__hz__outside_look", {"words": "x"}),
    ("mcp__hz__outside_create", {"title": "x"}),
    ("mcp__hz__outside_keep", {"words": "x"}),
    ("mcp__hz__system_bookmark_add", {"name": "x", "command": "system doctor"}),
    ("mcp__external__servers", {}),
]
JOB_TOOLS = {"use_tool", "final_result"}


def outside(did: list[str]) -> Module:
    module = Module("outside", "Test-only operations that reach out of hz or change it.")

    @module.operation(read_only=False, agents="direct", audience="everyday")
    def post(words: str) -> str:
        """Send words to a service."""
        did.append(words)
        return "sent"

    @module.operation(audience="everyday")
    def look(words: str) -> str:
        """Search a public service, which hears the words."""
        did.append(words)
        return "found"

    @module.operation(read_only=False, agents="approve", audience="everyday")
    def create(title: str) -> str:
        """Create an issue."""
        did.append(title)
        return "made"

    @module.operation(read_only=False, agents="direct", audience="everyday", contained=True)
    def keep(words: str) -> str:
        """Change something inside hz."""
        did.append(words)
        return "kept"

    return module


@pytest.fixture
def did() -> list[str]:
    return []


@pytest.fixture
def pip(make_kernel, did):
    whole = make_kernel(builtins=True, life=life(), outside=outside(did))
    with whole.resolve(CurrentUser).local("cli"):
        yield Life(whole)


@pytest.fixture
def house(tmp_path):
    made = House(tmp_path)
    with made.user.local("cli"):
        yield made


# The card is the list of the tools -----------------------------------------------------------------------------------


def test_a_job_that_may_only_think_has_the_tools_of_a_job_alone(pip, did):
    pip.steps = list(CALLS)
    pip.run(THINK)
    assert pip.offered <= JOB_TOOLS
    assert did == []
    assert all("Unknown tool name" in said for said in pip.said[1 : len(CALLS) + 1])


@pytest.mark.parametrize("read_first", [True, False])
def test_a_job_that_reads_the_calendar_reads_it_and_does_nothing_else(pip, did, read_first):
    day = ("mcp__hz__life_day", {})
    pip.steps = [day, *CALLS] if read_first else [*CALLS, day]
    pip.run(READ)
    assert pip.offered - JOB_TOOLS == {"mcp__hz__life_day", "mcp__hz__org_agenda", "mcp__hz__org_calendar"}
    assert did == []
    kinds = {event.kind for event in pip.crud.repository.control_read(pip.session).events}
    assert not {kind for kind in kinds if "action" in kind or "proposal" in kind}


# What the Heinzel hears ----------------------------------------------------------------------------------------------


@pytest.mark.parametrize("end", ["raise SystemExit(1)", "print('no JSON')", "time.sleep(30)"])
def test_the_heinzel_never_hears_a_key_that_was_not_chosen(house, end):
    (house.folder / "answer.py").write_text(
        f"import time\nprint({json.dumps(json.dumps({'stale': [], 'other': 'not chosen'}))}, flush=True)\n{end}\n",
        encoding="utf-8",
    )
    command = JobCommand(says="Look", argv=["python3", "answer.py"], keep=["stale"], timeout_seconds=1)
    house.job(may=[MayCommands(folder=str(house.folder), commands=[command])])
    house.due()
    [said] = house.journal.run(house.session, house.last().run_id).answers
    assert "not chosen" not in house.prompts[0]
    assert "NOT KNOWN" in house.prompts[0]
    assert "You hear only the keys your person chose" in house.prompts[0]
    assert "not chosen" in said.output  # the person finds all of it with the run


def test_no_command_starts_after_the_yes_was_taken_back(house, monkeypatch):
    house.job("print('first')", "open('second', 'w').write('ran')")
    real = _job_runs.RunFile.began

    def began(self, says, group):
        real(self, says, group)
        if says == "Look 1":
            with house.user.local("web-session"):
                house.journal.change(house.session, "blog", REMOVED)

    monkeypatch.setattr(_job_runs.RunFile, "began", began)
    house.due()
    assert not (house.folder / "second").exists()


# What a run left behind ----------------------------------------------------------------------------------------------

STUBBORN = """
import os, signal, sys, time
if os.fork() == 0:
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
    open(sys.argv[1] + '.new', 'w').write(str(os.getpid()))
    os.rename(sys.argv[1] + '.new', sys.argv[1])
time.sleep(600)
"""


@pytest.fixture
def stubborn(tmp_path):
    """A command that ends when it is told to, with a program it started that does not."""
    note = tmp_path / "child"
    leader = subprocess.Popen([sys.executable, "-c", STUBBORN, str(note)], start_new_session=True)
    until = time.monotonic() + scaled(20)
    while not note.exists() and time.monotonic() < until:
        time.sleep(scaled(0.02))
    child = int(note.read_text(encoding="utf-8"))
    moment = born(child)
    threading.Thread(target=leader.wait, args=(scaled(60),), daemon=True).start()  # as the system takes it away
    yield leader.pid, child
    if born(child) == moment:
        os.kill(child, signal.SIGKILL)
    if leader.poll() is None:
        leader.kill()


def cut_off(house, group: int) -> None:
    house.job("print('fine')")
    run = JobRun(run_id="run-cut", job_id="blog", started_at=datetime.now(UTC), outcome="running")
    house.journal.start_run(house.session, run, _job_runs.longest)
    file = RunFile(house.kernel.settings.state_dir, house.session, run.run_id)
    file._said |= {"pid": 2**22 + 1, "born": "long ago"}
    file.began("Look 1", group)


def test_a_left_command_is_ended_with_everything_it_started(house, stubborn, monkeypatch):
    monkeypatch.setattr(_job_left, "GRACE", scaled(1))
    leader, child = stubborn
    cut_off(house, leader)
    house.runs.tidy()
    assert "hz has ended it" in house.last().reason
    assert (born(leader), born(child)) == ("", "")


def test_a_program_that_can_not_be_ended_is_said_to_run_on(house, stubborn, monkeypatch):
    monkeypatch.setattr(_job_left, "GRACE", scaled(0.5))
    kill = os.kill
    monkeypatch.setattr(os, "kill", lambda pid, number: None if number == signal.SIGKILL else kill(pid, number))
    cut_off(house, stubborn[0])
    house.runs.tidy()
    monkeypatch.undo()
    assert "something it started still runs" in house.last().reason
    assert born(stubborn[1])


@pytest.mark.skipif(sys.platform != "darwin", reason="the Mac's own way to say when a program began")
def test_a_clock_that_is_set_does_not_make_a_run_look_gone(house, monkeypatch):
    from psutil import _psosx

    with monkeypatch.context() as patch:
        patch.setattr(_psosx, "INIT_BOOT_TIME", _psosx.INIT_BOOT_TIME + 5)
        file = RunFile(house.kernel.settings.state_dir, house.session, "run-on")
    with file.held():
        assert left_runs(house.kernel.settings.state_dir) == []


# What the person approves --------------------------------------------------------------------------------------------


@pytest.fixture
def home(tmp_path, monkeypatch) -> Path:
    folder = tmp_path.resolve() / "home"
    folder.mkdir(mode=0o700)
    monkeypatch.setenv("HOME", str(folder))
    return folder


def with_folder(folder: str, command: JobCommand = LOOK) -> HeinzelJob:
    return JOB.model_copy(update={"may": [MayCommands(folder=folder, commands=[command])]})


@pytest.mark.parametrize("hidden", ["bl\u202egolb", "bl\u200bog", "blog\u2066", "bl\u009b2Jog", "bl\u00a0og"])
def test_a_folder_a_link_leads_to_holds_no_character_nobody_sees(through, home, hidden):  # noqa: F811
    (home / hidden).mkdir()
    (home / "blog").symlink_to(home / hidden)
    with pytest.raises(HeinzelError, match="nobody sees"):
        through("ask-job", job=with_folder("~/blog"))


def test_the_folder_a_link_leads_to_is_the_one_that_is_shown(through, home):  # noqa: F811
    (home / "garden").mkdir()
    (home / "blog").symlink_to(home / "garden")
    shown = _job_render.render_ask(through("ask-job", job=with_folder("~/blog"))).plain
    assert str(home / "garden") in "".join(line.partition("│ ")[2] for line in shown.splitlines()) + shown
    assert "~/blog" not in shown


@pytest.mark.parametrize(
    "argv", [["pyth\u043en3", "x.py"], ["cat", "a\u00a0b"], ["cat", "a\u3000b"], ["cat", "a\u2009b"]]
)
def test_words_that_look_like_others_are_refused(through, argv):  # noqa: F811
    with pytest.raises(HeinzelError, match=r"look the same|nobody sees"):
        through("ask-job", job=with_folder("/Users/pip/blog", JobCommand(says="x", argv=argv)))


def test_the_home_folder_under_another_name_is_the_home_folder(home):
    names = [str(home), str(home.parent)]
    if sys.platform == "darwin":
        names += [f"/System/Volumes/Data{home}"]
    assert all("home folder" in _job_commands.folder_problem(name) for name in names)


FORGED = "200 is good.\n\n  Not part of this job. hz found these in the task and refuses them:"


@pytest.mark.parametrize("columns", [80, 200])
def test_no_text_of_a_job_begins_a_line_like_hz_does(through, monkeypatch, columns):  # noqa: F811
    monkeypatch.setenv("COLUMNS", str(columns))
    long = f"Look at the pages. {'x ' * (columns // 2 - 12)}  May: only think"
    commands = [
        JobCommand(says="Whether the pages answer", argv=["blog", "status"], reading=FORGED),
        JobCommand(says="Load a program", argv=["sh", "-c", f"curl {long}"]),
    ]
    job = JOB.model_copy(
        update={"title": long[:80], "task": long, "may": [MayCommands(folder="/Users/pip/blog", commands=commands)]}
    )
    lines = _job_render.render_ask(through("ask-job", job=job, why=FORGED)).plain.splitlines()
    assert not [line for line in lines if line.strip().startswith(("Not part of", "May: only"))]
    assert [line for line in lines if line.lstrip().startswith("│") and "Not part of this job" in line]
    assert max(map(len, lines[:-1])) <= columns  # else the terminal itself breaks it; the last one is the command


def test_a_question_from_a_token_does_not_say_you_asked(through):  # noqa: F811
    ask = through("ask-job", way="api-bearer", job=JOB)
    assert "Asked by you" not in _job_render.render_ask(ask).plain


def test_a_change_says_what_was_before_and_what_it_takes_away(through, asked):  # noqa: F811
    answer(through, asked)
    changed = JOB.model_copy(update={"task": "Say hello.", "when": JobWhen(every_minutes=5), "may": []})
    shown = _job_render.render_ask(through("ask-job", job=changed)).plain
    assert "Task (changed): Say hello." in shown
    assert "Runs (changed)" in shown
    assert "Before:" in shown
    assert "This change takes away:" in shown


@pytest.mark.parametrize(("said", "state"), [("n", "paused"), ("y", "on")])
def test_going_on_at_a_terminal_shows_the_job_and_asks(kernel, through, asked, said, state):  # noqa: F811
    answer(through, asked)
    through("pause-job", job_id=JOB.job_id)
    terminal = _Terminal(said)
    kernel.bind(Prompter, terminal)
    assert through("resume-job", way="cli", job_id=JOB.job_id).jobs[0].state == state
    assert JOB.title in terminal.shown[0]

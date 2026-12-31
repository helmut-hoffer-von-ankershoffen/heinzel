"""A Heinzel's job works in a folder: from the time or the press to the report, and whatever ends it early (ADR 0224).

Each test has a throwaway hz, a made-up project and a real fence; the AI does what the test says. The run is carried out
here, in the way its own process does it.
"""

import contextlib
import json
import os
import signal
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest
from pydantic_ai.messages import ModelResponse, ToolCallPart

from heinzel import CallIdentity, HeinzelError
from heinzel.kernel import Progress
from heinzel.modules.heinzel import (
    _command_forget,
    _commands,
    _folder_launch,
    _folder_runs,
    _folder_worker,
    _job_folder,
    _job_left,
    _job_person,
    _job_runs,
)
from heinzel.modules.heinzel._command_beside import about_in
from heinzel.modules.heinzel._command_ending import FOLDER as COMMANDS
from heinzel.modules.heinzel._folder_commands import Works
from heinzel.modules.heinzel._folder_rehearsal import FOLDER as LEFT
from heinzel.modules.heinzel._folder_tools import FolderTools
from heinzel.modules.heinzel._job_left import RunFile, at_work, folder_of, left_runs
from heinzel.modules.heinzel._job_models import Access, HeinzelJob, JobRun, JobWhen, MayFolder
from heinzel.modules.heinzel._job_records import PAUSED
from heinzel.modules.heinzel._own_runs import OwnRuns
from heinzel.modules.heinzel._turn_stop import ask_to_stop
from heinzel.services.core._settings import Settings
from heinzel.testing import process_hang, scaled
from tests.unit.modules.heinzel_job_runs_test import ALL, House
from tests.unit.modules.heinzel_thing_operations_test import on_a_mac

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits"), pytest.mark.timeout(scaled(120)), on_a_mac]

SOON = scaled(20.0)


def one(command: str, name: str = "Try", **more) -> tuple[str, dict]:
    """The call of one command."""
    return "run", {"commands": [{"name": name, "command": command, **more}]}


class Garden(House):
    """One Heinzel whose job works in a folder; `steps` are the calls of its AI, one after the other."""

    def __init__(self, tmp_path: Path) -> None:
        super().__init__(tmp_path)
        self.person, self.folder = tmp_path / "person", tmp_path / "person/garden"
        self.folder.mkdir(parents=True, mode=0o700)
        (self.person / "diary.txt").write_text("a private diary")
        (self.folder / "beds.txt").write_text("beans\n")
        places = {f"{name}_dir": tmp_path / "hz" / name for name in ("state", "data", "cache", "log")}
        for each in places.values():
            each.mkdir(parents=True)
        self.kernel.settings = Settings(**places)
        self.state = places["state_dir"].resolve()
        self.answers: list[str] = []
        self.offered: set[str] = set()
        self.instructions = ""
        self.handed: list[tuple[str, str, datetime]] = []
        self.told: dict[str, tuple[str, str]] = {}
        """What the person heard of a Heinzel in a folder, by the key of the notice."""
        others = self.notices.emit_once

        def emit_once(kind, title, body, *, key="", order=None, **more):
            if key.startswith("heinzel-folder:"):
                return self.told.setdefault(key, (title, body)) == (title, body)
            return others(kind, title, body, key=key, order=order, **more)

        self.notices.emit_once = emit_once

    def model(self, messages, info):
        self.prompts.append(str(messages[0].parts[-1].content))
        self.instructions, self.offered = info.instructions or "", {tool.name for tool in info.function_tools}
        self.answers = [str(p.content) for m in messages for p in m.parts if p.part_kind == "tool-return"]
        if self.steps and self.offered:
            step = self.steps.pop(0)
            return ModelResponse(parts=[ToolCallPart(*(step() if callable(step) else step))])
        return ModelResponse(parts=[ToolCallPart(info.output_tools[0].name, {"report": "The beds are in order."})])

    def garden(self, *, rehearsal: bool = False, folder: Path | None = None, **fields) -> HeinzelJob:
        """Its job, and its person's yes to the folder."""
        said = {"title": "Order the beds", "task": "Put the beds in order.", "when": JobWhen()}
        job = HeinzelJob(job_id="garden", **said | fields)
        access = Access(may=[MayFolder(folder=str(folder or self.folder), rehearsal=rehearsal)])
        with self.user.local("web-session"):
            self.journal.save(self.session, job)
            ask = self.journal.ask(self.session, access, by="person")
            self.journal.answer(self.session, ask.ask_id, ask.digest, yes=True, person="macos")
        return job

    def begin(self):
        """The person presses Try it now: the run is written down and handed over."""
        with self.user.local("web-session"):
            return self.runs.now(self.session, "garden", wait=False)

    def carry_out(self, leaving=lambda: False):
        """What the process of its own does with the run it was handed."""
        run_id = self.handed[-1][1]
        with self.user.using(CallIdentity(self.user.owner(), "daemon", "service", "hz", ALL)):
            self.runs.work(self.session, run_id, leaving, lambda _until: None)
            return self.journal.run(self.session, run_id)

    def go(self, *steps, leaving=lambda: False):
        """A run with these steps."""
        self.steps = list(steps)
        self.begin()
        return self.carry_out(leaving)

    def stop(self) -> None:
        with self.user.local("web-session"):
            ask_to_stop(self.crud.repository, self.session, self.handed[-1][1], "web-session")


@pytest.fixture
def garden(tmp_path, monkeypatch):
    made = Garden(tmp_path.resolve())
    monkeypatch.setenv("HOME", str(made.person))
    for each in (_commands, _job_person):
        monkeypatch.setattr(each, "users_feature_enabled", lambda _name: True)
    monkeypatch.setattr(_folder_runs, "launch", lambda _state, *run: made.handed.append(run))
    with made.user.local("cli"):
        yield made


# The work -------------------------------------------------------------------------------------------------------------


def test_it_works_in_its_folder_and_the_report_stands_in_the_chat(garden):
    garden.garden()
    run = garden.go(one("cat beds.txt; echo peas > new.txt"), one("ls; cat ../diary.txt", folder="."))
    assert (run.outcome, run.report, run.reason) == ("done", "The beds are in order.", "")
    assert (garden.folder / "new.txt").read_text() == "peas\n"
    assert "beans" in garden.answers[0]
    assert "new.txt" in garden.answers[1]
    assert "a private diary" not in garden.answers[1]
    assert garden.messages()[-1] == ("assistant", "The beds are in order.", "completed")
    assert garden.messages()[-2][1].startswith("Order the beds, ")
    assert not list(folder_of(garden.state).glob("*.json"))


def test_what_ran_and_changed_stands_in_the_one_record_of_all_commands(garden):
    garden.garden()
    garden.go(one("echo peas > new.txt; rm beds.txt", "Sow peas"))
    [place] = (garden.state / COMMANDS / garden.session).glob("c-*")
    about = about_in(place)
    assert (about.name, about.given, about.alone, about.network) == ("Sow peas", str(garden.folder), True, True)
    changes = _commands.Commands(garden.kernel, garden.crud, garden.session).record(garden.folder).changes(500)
    assert sorted(each.path for each in changes) == ["beds.txt", "new.txt"]


def test_it_has_two_tools_and_hears_what_it_may_and_what_it_leaves(garden):
    garden.garden()
    garden.go(one("true"))
    assert garden.offered == {"run", "job_tell"}
    assert str(garden.folder) in garden.instructions
    assert "at most 60 minutes and 60 requests" in garden.instructions
    assert "Never spend money" in garden.instructions


def test_a_command_that_fails_and_a_folder_that_is_not_there_are_told_and_it_goes_on(garden):
    garden.garden()
    run = garden.go(one("echo no >&2; exit 3"), one("ls", folder="../"), one("ls", folder="nowhere"), one("echo on"))
    assert "3" in garden.answers[0]
    assert "There is no folder" in garden.answers[1]
    assert "There is no folder" in garden.answers[2]
    assert "on" in garden.answers[3]
    assert run.outcome == "done"


def test_a_second_command_waits_for_nothing_of_another_heinzel(garden):
    """The shared files hold a command with the network off from one that read something private; a folder does not."""
    garden.garden()
    garden.steps = []
    said = garden.go(
        ("run", {"commands": [{"name": n, "command": f"echo {n} > {n}.txt; sleep 0.2"} for n in ("a", "b", "c")]})
    )
    assert said.outcome == "done"
    assert {each.name for each in garden.folder.glob("?.txt")} == {"a.txt", "b.txt", "c.txt"}


def test_its_commands_stand_in_nobodys_way(garden):
    """A command with the network holds back one that may have read something private, but not from a folder."""
    garden.garden()
    started = garden.folder / "command-started"
    checked = garden.folder / "command-checked"

    def look():
        try:
            until = time.monotonic() + SOON
            while not started.exists() and time.monotonic() < until:
                time.sleep(scaled(0.01))
            assert started.exists(), "the folder command did not start"
            with garden.user.local("web-session"):
                its = _commands.Commands(garden.kernel, garden.crud, garden.session)
                return [each.about.alone for each in its.all() if each.ended is None], its._going()
        finally:
            checked.touch()

    with ThreadPoolExecutor(max_workers=1) as observer:
        seen = observer.submit(look)
        run = garden.go(one("touch command-started && while [ ! -e command-checked ]; do sleep 0.05; done"))
    assert seen.result() == ([True], [])
    assert run.outcome == "done"


def test_what_a_heinzel_set_itself_to_do_never_runs_in_the_folder(garden):
    garden.garden()
    own = OwnRuns(garden.kernel, garden.crud, garden.chat)
    access = garden.journal.access(garden.session)
    run = SimpleNamespace(run_id="run-1")
    own._its = {"run-1": None}  # it set itself to this one, and no rule brought it
    with own._place(garden.session, run, access, lambda: False, own_process=False) as at:
        assert at is None


# Its end --------------------------------------------------------------------------------------------------------------


def in_a_moment(does) -> None:
    timer = threading.Timer(0.5, does)
    timer.daemon = True
    timer.start()


def gone(pid: str) -> bool:
    try:
        os.kill(int(pid), 0)
    except ProcessLookupError:
        return True
    return False


def test_stop_ends_the_running_command_and_sends_no_notice(garden):
    garden.garden(tell="every-time")

    def endless():
        in_a_moment(garden.stop)
        return one("echo $$ > pid; sleep 300")

    began = time.monotonic()
    run = garden.go(endless)
    assert time.monotonic() - began < SOON
    assert (run.outcome, run.reason) == ("failed", "The Heinzel did not finish its report: you stopped it.")
    assert gone((garden.folder / "pid").read_text())
    assert garden.notices.sent == []


def test_a_folder_that_is_taken_back_ends_the_running_command(garden):
    garden.garden()

    def take_back():
        with garden.user.local("web-session"):
            garden.journal.take_access(garden.session)

    def endless():
        in_a_moment(take_back)
        return one("echo $$ > pid; sleep 300")

    run = garden.go(endless, one("touch late"))
    assert (run.outcome, run.reason) == ("failed", "You took back what this Heinzel may use while it ran")
    assert gone((garden.folder / "pid").read_text())
    assert not (garden.folder / "late").exists()


def test_the_end_of_its_process_ends_the_command(garden):
    garden.garden()
    over = threading.Event()
    garden.chat._ends = lambda: over.is_set

    def endless():
        in_a_moment(over.set)
        return one("sleep 300")

    began = time.monotonic()
    run = garden.go(endless, leaving=over.is_set)
    assert time.monotonic() - began < SOON
    assert run.outcome == "failed"
    assert "hz was restarted" in run.reason


def test_no_command_outlives_the_time_of_its_run(garden, monkeypatch):
    garden.garden()
    short = replace(_job_folder.PACE, seconds=71.0)  # eleven seconds for the work, and a minute for the closing answer
    monkeypatch.setattr(_job_runs, "IN_A_FOLDER", short)
    run = garden.go(one("echo $$ > pid; sleep 300"), one("touch late"))
    assert run.outcome == "failed"
    assert "it reached its limit of" in run.reason
    until = time.monotonic() + SOON
    while not gone((garden.folder / "pid").read_text()) and time.monotonic() < until:
        time.sleep(scaled(0.1))
    assert gone((garden.folder / "pid").read_text())
    assert not (garden.folder / "late").exists()


# Who begins it, and when ----------------------------------------------------------------------------------------------


def test_a_due_run_is_handed_over_and_the_service_is_free_again(garden):
    garden.garden(when=JobWhen(times=["08:00"]))
    slot = garden.slot()
    with garden.user.using(CallIdentity(garden.user.owner(), "daemon", "service", "hz", ALL)):
        result = garden.runs.due(garden.session, "garden", slot)
    [(session, run_id, until)] = garden.handed
    assert (result, session) == ({"run": run_id, "outcome": "running"}, garden.session)
    assert timedelta(minutes=70) < until - datetime.now(UTC) <= timedelta(minutes=85)
    assert garden.carry_out().meant_for == slot


def test_a_run_is_carried_out_once_whoever_asks_again(garden):
    garden.garden()
    garden.go(one("echo x >> once"))
    garden.steps = [one("echo x >> once")]
    garden.carry_out()
    assert (garden.folder / "once").read_text() == "x\n"


def test_a_job_that_was_paused_before_its_run_began_does_nothing(garden):
    garden.garden()
    garden.begin()
    with garden.user.local("web-session"):
        garden.journal.change(garden.session, "garden", PAUSED)
    garden.steps = [one("touch late")]
    assert garden.carry_out().reason == "This job is paused"
    assert not (garden.folder / "late").exists()


def test_a_folder_that_is_gone_is_not_worked_in(garden):
    garden.garden()
    garden.folder.rename(garden.folder.with_name("elsewhere"))
    run = garden.go(one("touch late"))
    assert run.outcome == "failed"
    assert "is not there" in run.reason
    assert garden.messages()[-1][2] == "failed"


def test_switched_off_means_that_nothing_runs(garden, monkeypatch):
    garden.garden()
    monkeypatch.setattr(_job_person, "users_feature_enabled", lambda _name: False)
    assert "switched off" in garden.go(one("touch late")).reason
    assert not (garden.folder / "late").exists()


def test_without_a_folder_a_run_stays_as_it_is(garden):
    garden.garden()
    with garden.user.local("web-session"):
        garden.journal.take_access(garden.session)
        run = garden.runs.now(garden.session, "garden", wait=True)
    assert (garden.handed, run.outcome) == ([], "done")
    assert str(garden.folder) not in garden.instructions


def test_only_a_few_work_at_the_same_time(garden):
    garden.garden()
    until = datetime.now(UTC) + timedelta(hours=1)
    for number in range(_folder_runs.AT_ONCE):
        RunFile(garden.state, garden.session, f"run-{number}", until=until).write()
    RunFile(garden.state, garden.session, "run-ordinary").write()
    assert len(at_work(garden.state)) == _folder_runs.AT_ONCE
    assert "work in folders already" in garden.begin().reason
    (folder_of(garden.state) / "run-0.json").unlink()
    assert garden.begin().outcome == "running"


def test_of_two_that_begin_together_only_one_takes_the_last_place(garden, monkeypatch):
    """Whoever counts has the lock until its own run counts too."""
    until = datetime.now(UTC) + timedelta(hours=1)
    for number in range(_folder_runs.AT_ONCE - 1):
        RunFile(garden.state, garden.session, f"run-{number}", until=until).write()
    counted, both = _folder_runs.at_work, threading.Barrier(2)

    def slowly(state):
        found = counted(state)
        with contextlib.suppress(threading.BrokenBarrierError):
            both.wait(scaled(0.5))  # without the lock both have counted by now
        return found

    monkeypatch.setattr(_folder_runs, "at_work", slowly)
    answers = []

    def begin(name):
        run = JobRun(run_id=name, job_id="garden", started_at=datetime.now(UTC), outcome="running")
        answers.append(garden.runs.folders.hand_over(garden.session, run, timedelta(hours=1)))

    threads = [threading.Thread(target=begin, args=(name,)) for name in ("run-a", "run-b")]
    for each in threads:
        each.start()
    for each in threads:
        each.join(SOON)
    assert sorted(map(bool, answers)) == [False, True]
    assert len(garden.handed) == 1


def test_a_run_whose_hz_ends_before_its_process_begins_is_noticed(garden, monkeypatch):
    garden.garden()

    def ends(*_run):
        raise KeyboardInterrupt

    monkeypatch.setattr(_folder_runs, "launch", ends)
    with pytest.raises(KeyboardInterrupt):
        garden.begin()
    monkeypatch.setattr(_job_left, "born", lambda _pid: "another moment")  # as after hz has ended
    assert garden.runs.tidy() == 1
    run = garden.journal.runs(garden.session, "garden")[0]
    assert (run.outcome, "closed in the middle" in run.reason) == ("failed", True)


def test_a_run_that_can_not_be_started_says_so(garden, monkeypatch):
    garden.garden()

    def refused(*_run):
        raise PermissionError

    monkeypatch.setattr(_folder_runs, "launch", refused)
    run = garden.begin()
    assert (run.outcome, run.reason) == ("failed", "hz could not start it.")
    assert at_work(garden.state) == []


# Which servers git signs in at ----------------------------------------------------------------------------------------


def test_git_signs_in_only_at_the_servers_its_person_said_yes_to(garden, monkeypatch):
    """A run can write into the folder's git settings; the next one gets no sign-in by that."""
    (garden.folder / ".git").mkdir()
    settings = garden.folder / ".git/config"
    settings.write_text('[remote "origin"]\n\turl = https://example.org/a/b.git\n')
    garden.garden()
    used = []
    begins = Works.begin
    monkeypatch.setattr(Works, "begin", lambda works, left: (used.append(works.servers), begins(works, left))[1])
    more = r"[remote \"%s\"]\n\turl = %s\n"
    garden.go(one(f'printf "{more}" new https://bank.example.net/x more git@example.com:a/b.git >> .git/config'))
    assert "\turl = https://bank.example.net/x" in settings.read_text().splitlines()
    assert "new server" not in garden.messages()[-1][1]
    garden.go()
    assert used == [{"https": ["example.org"]}] * 2
    said = garden.messages()[-1][1]
    assert "git signs in at no new server" in said
    assert "bank.example.net, example.com" in said
    with garden.user.local("web-session"):
        garden.journal.take_access(garden.session)
    garden.garden()  # its person gives the folder again
    garden.go()
    assert used[-1] == {"https": ["example.org", "bank.example.net"], "ssh": ["git@example.com"]}


def test_its_person_hears_once_of_each_yes_and_of_new_orders(garden):
    job = garden.garden()
    garden.go()
    garden.go()
    [(title, body)] = garden.told.values()
    assert "works in a folder by itself" in title
    assert "~/garden" in body
    assert "take the folder back" in body
    with garden.user.local("web-session"):
        garden.journal.save(garden.session, job.model_copy(update={"task": "Dig everything up."}))
    garden.go()
    assert len(garden.told) == 2


def test_no_skill_somebody_else_wrote_gives_the_orders(garden, monkeypatch):
    garden.garden()
    tools = FolderTools.__new__(FolderTools)
    by = SimpleNamespace(heinzel="hz-x")
    known = SimpleNamespace(name="beds", by=by, source="", after_reading=False)
    shelf = SimpleNamespace(now_called=dict, all=lambda: [known])
    monkeypatch.setattr(FolderTools, "_skills", SimpleNamespace(shelf=shelf), raising=False)
    tools._skill = "beds"
    with pytest.raises(HeinzelError, match="whose newest steps are not yours"):
        tools.notes_for("Do it.")


# A rehearsal ----------------------------------------------------------------------------------------------------------


def test_a_rehearsal_works_in_a_copy_without_a_network_and_leaves_the_folder_alone(garden):
    garden.garden(rehearsal=True)
    (garden.folder / "link").symlink_to("beds.txt")
    seen = "echo peas > beds.txt; pwd; readlink link; curl -sS -m 5 https://example.com; echo code $?"
    run = garden.go(one(f"{seen}; cat {garden.folder}/beds.txt"))
    assert run.outcome == "done"
    assert (garden.folder / "beds.txt").read_text() == "beans\n"
    [copy] = (garden.state / LEFT / garden.session / "rehearsal").glob("*/garden")
    assert (copy / "beds.txt").read_text() == "peas\n"
    assert str(copy) in garden.answers[0]
    assert "code 6" in garden.answers[0] or "code 7" in garden.answers[0]
    assert "beans" not in garden.answers[0]
    assert "This was a rehearsal: ~/garden is as it was." in garden.messages()[-1][1]
    [(title, body)] = garden.told.values()
    assert "rehearses in a copy of a folder" in title
    assert "The folder stays as it is" in body
    assert garden.offered == {"run"}
    assert "This is a rehearsal" in garden.instructions


def test_a_rehearsal_can_not_push(garden):
    """The fence says so and not the AI: a push to a folder beside it, and one to a server, both end there."""
    beside = garden.person / "beside.git"
    for line in (["init", "-q", "--bare", str(beside)], ["init", "-q", "-b", "main", str(garden.folder)]):
        subprocess.run(["git", *line], check=True, stdin=subprocess.DEVNULL, timeout=process_hang())
    subprocess.run(
        ["git", "-C", str(garden.folder), "remote", "add", "origin", str(beside)], check=True, timeout=process_hang()
    )
    garden.garden(rehearsal=True)
    who = "-c user.name=a -c user.email=a@example.com"
    line = f"git add -A && git {who} commit -qm one && echo kept; git push origin main && echo sent"
    garden.go(one(line), one("git push https://example.com/a.git main && echo sent"))
    assert "kept" in garden.answers[0]
    assert "sent" not in "".join(garden.answers)
    assert not list((beside / "refs/heads").iterdir())


def test_the_next_run_takes_the_copy_away_and_a_deleted_chat_all_of_it(garden):
    garden.garden(rehearsal=True)
    garden.go(one("true"))
    [first] = (garden.state / LEFT / garden.session / "rehearsal").iterdir()
    garden.go(one("true"))
    [second] = (garden.state / LEFT / garden.session / "rehearsal").iterdir()
    assert first != second
    its_hz = SimpleNamespace(repository=SimpleNamespace(search_storage_id=str(garden.state)))
    _command_forget.forget(its_hz, garden.session)
    assert not second.exists()


# Its process ----------------------------------------------------------------------------------------------------------


def test_a_process_that_dies_while_it_starts_is_noticed(tmp_path, monkeypatch):
    monkeypatch.setattr(_folder_launch, "MODULE", "no.such.module")
    until = datetime.now(UTC) + timedelta(minutes=10)
    process = _folder_launch.launch(tmp_path, "hz-any", "run-1", until)
    process.wait(SOON)
    [left] = left_runs(tmp_path)
    assert (left.run_id, left.session) == ("run-1", "hz-any")
    assert json.loads(left.path.read_text())["until"] == until.timestamp()
    assert (tmp_path / _folder_launch.LOG).stat().st_mode & 0o077 == 0


def test_a_process_that_is_gone_before_its_file_is_written_is_noticed_too(tmp_path):
    process = subprocess.Popen(["true"])
    process.wait(SOON)
    RunFile(tmp_path, "hz-any", "run-1", pid=process.pid, until=datetime.now(UTC)).write()
    assert [left.run_id for left in left_runs(tmp_path)] == ["run-1"]
    assert at_work(tmp_path) == []


def test_the_process_takes_only_a_chat_and_a_run(garden):
    assert _folder_worker.main([]) == 2
    assert _folder_worker.main([garden.session, "run-1; rm"]) == 2
    assert _folder_worker.main(["../x", "run-" + "a" * 40]) == 2


def test_the_process_carries_out_its_run_as_the_service_and_then_ends(garden, monkeypatch):
    garden.garden()
    garden.steps = [one("touch made")]
    garden.begin()
    codes, kernel, bound = [], garden.kernel, {}
    known = {_job_runs.JobRuns: garden.runs}
    booted = type(kernel)(resolve=lambda kind: known.get(kind) or kernel.resolve(kind), bind=bound.__setitem__)
    monkeypatch.setattr(_folder_worker, "boot", lambda cwd: booted)
    monkeypatch.setattr(_folder_worker, "_exit", codes.append)
    before = {number: signal.getsignal(number) for number in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP)}
    try:
        assert _folder_worker.main([garden.session, garden.handed[0][1]]) == 0
        assert bound[Progress].ending()() is False
        signal.raise_signal(signal.SIGTERM)
        assert bound[Progress].ending()() is True
    finally:
        for number, handler in before.items():
            signal.signal(number, handler)
    assert codes == [0]
    assert (garden.folder / "made").exists()
    assert garden.journal.runs(garden.session, "garden")[0].outcome == "done"

"""A job on a trigger that works in a folder: the process of its own knows what the trigger brought (ADR 0224, 0264)."""

import pytest

from heinzel import HeinzelError
from heinzel.modules.heinzel import _command_fence, _commands, _folder_runs, _folder_worker, _job_person, _job_runs
from heinzel.modules.heinzel._job_models import Access, HeinzelJob, JobWhen, MayFolder
from heinzel.modules.heinzel._job_runs import JobRuns
from heinzel.modules.heinzel._rule_memory import Memory
from heinzel.modules.heinzel._rule_trial import try_rule
from heinzel.modules.heinzel._rules import Rules, ruled
from heinzel.modules.heinzel._session_crud import SessionCrud
from heinzel.modules.heinzel._user_chat import UserChatService
from heinzel.services.core._settings import Settings
from tests.unit.modules.heinzel_own_schedule_test import berlin
from tests.unit.modules.heinzel_rule_judge_test import Mac, judged

__all__ = ["berlin"]
pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]

WOKEN = "The trigger of this task woke you."
ASKED = "Your person asked for this run right now"


class Garden(Mac):
    """A Heinzel whose job reads each new text of a file and then works in a folder."""

    def __init__(self, tmp_path, monkeypatch) -> None:
        super().__init__(tmp_path, monkeypatch)
        person = tmp_path / "person"
        monkeypatch.setenv("HOME", str(person))
        for each in (_commands, _job_person):
            monkeypatch.setattr(each, "users_feature_enabled", lambda _name: True)
        places = {f"{name}_dir": tmp_path / "hz" / name for name in ("state", "data", "cache", "log")}
        for each in (person, person / "garden", tmp_path / "hz", *places.values()):
            each.mkdir(mode=0o700)  # whatever this computer leaves open to others by itself
        self.kernel.settings = Settings(**places)
        self.handed: list[str] = []
        monkeypatch.setattr(_folder_runs, "launch", lambda _state, _session, run, _until: self.handed.append(run))
        self.services |= {SessionCrud: self.crud, UserChatService: self.chat}
        self.kernel.bind = lambda *_: None
        monkeypatch.setattr(_folder_worker, "boot", lambda cwd: self.kernel)
        monkeypatch.setattr(_folder_worker, "_ends_on_signals", lambda: lambda: False)
        monkeypatch.setattr(_folder_worker, "_exit", lambda code: None)
        with self.user.local("web-session"):
            self.garden(judged(**{"is": "angry"}))
            ask = self.journal.ask(
                self.session, Access(may=[MayFolder(folder=str(person / "garden"), rehearsal=False)]), by="person"
            )
            self.journal.answer(self.session, ask.ask_id, ask.digest, yes=True, person="macos")
        self.look()

    def garden(self, when: dict) -> None:
        rule = try_rule(self.kernel, self.crud, self.session, {"when": when}, self.now).rule
        said = {"title": "Answer them", "task": "Write the answers.", "when": JobWhen(rule=rule)}
        self.journal.save(self.session, HeinzelJob(job_id="garden", **said))

    @property
    def memory(self):
        return Rules(self.kernel, self.crud, self.session).memory

    def carry_out(self) -> int:
        """What the process of its own does with the run it was handed."""
        self.wait(minutes=1)
        self.services[JobRuns] = JobRuns(self.kernel, self.crud, self.chat)
        return _folder_worker.main([self.session, self.handed[-1]])

    def ran(self) -> list[str]:
        return [each.outcome for each in self.journal.runs(self.session, "garden", 9)]


@pytest.fixture
def garden(tmp_path, monkeypatch):
    """No run here starts a command, so what stands around commands is all that needs a Mac: elsewhere it is there."""
    if _command_fence.missing():
        monkeypatch.setattr(_command_fence, "missing", lambda: "")
    made = Garden(tmp_path.resolve(), monkeypatch)
    with made.user.local("web-session"):
        yield made


def test_a_later_text_wakes_it_right_after_a_run_in_a_folder(garden):
    garden.rows.append("I am angry")
    assert garden.look() == 1
    assert garden.carry_out() == 0
    assert garden.ran() == ["done"]
    garden.rows.append("I am angry, too")
    assert garden.looks(3) == 1
    assert garden.carry_out() == 0
    assert garden.ran() == ["done", "done"]
    assert garden.looks(90) == 0


def test_it_hears_that_a_trigger_woke_it_and_no_value_of_it(garden):
    garden.rows.append("I am angry")
    garden.look()
    garden.carry_out()
    assert WOKEN in garden.prompts[-1]
    assert "I am angry" not in garden.prompts[-1]
    assert ASKED not in garden.prompts[-1]


def gone_once(monkeypatch) -> list[str]:
    """Its model is gone at the first try; which runs tried."""
    turn, tried = JobRuns._turn, []

    async def first_gone(self, session, job, run, *more):
        tried.append(run.run_id)
        if len(tried) == 1:
            msg = "There is no such model"
            raise HeinzelError(msg)
        return await turn(self, session, job, run, *more)

    monkeypatch.setattr(JobRuns, "_turn", first_gone)
    monkeypatch.setattr(_job_runs, "gone_in", lambda *_: "claude-haiku-4-5" if len(tried) == 1 else "")
    return tried


def test_the_work_is_done_once_when_its_model_is_gone(garden, monkeypatch):
    tried = gone_once(monkeypatch)
    garden.rows.append("I am angry")
    assert garden.look() == 1
    garden.carry_out()
    assert garden.ran() == ["done", "skipped"]
    assert WOKEN in garden.prompts[-1]
    assert garden.looks(90) == 0
    assert (len(tried), len(garden.handed)) == (2, 1)


def test_with_a_memory_nobody_can_read_it_works_once_and_claims_no_press(garden, monkeypatch):
    garden.rows.append("I am angry")
    garden.look()
    kept, path = garden.memory._path.read_text(), garden.memory._path
    path.unlink()
    path.mkdir()  # it is there and can't be read
    tried = gone_once(monkeypatch)
    assert garden.carry_out() == 0
    assert len(tried) == 1, "it can't tell the rule of a second run, so there is none"
    path.rmdir()
    path.write_text(kept)
    assert garden.looks(20) == 1, "the change is given back and brings the one run that does the work"
    garden.carry_out()
    assert garden.ran() == ["done", "skipped"]


def test_unreadable_all_along_it_still_hears_that_a_trigger_woke_it(garden):
    garden.rows.append("I am angry")
    garden.look()
    path = garden.memory._path
    path.unlink()
    path.mkdir()
    assert garden.carry_out() == 0
    assert garden.ran() == ["done"]
    assert WOKEN in garden.prompts[-1]


def test_a_memory_that_breaks_while_it_works_ends_no_run_and_brings_no_second_one(garden, monkeypatch):
    garden.rows.append("I am angry")
    garden.look()
    kept, path, turn = garden.memory._path.read_text(), garden.memory._path, JobRuns._turn

    async def breaks(self, *what):
        path.unlink()
        path.mkdir()
        return await turn(self, *what)

    monkeypatch.setattr(JobRuns, "_turn", breaks)
    assert garden.carry_out() == 0
    assert garden.ran() == ["done"]
    path.rmdir()
    path.write_text(kept)
    assert garden.looks(30) == 0
    assert len(garden.handed) == 1


def test_a_rule_that_changed_while_it_worked_keeps_what_it_has_seen_itself(garden):
    garden.rows.append("I am angry")
    garden.look()
    [each] = ruled(garden.crud, garden.session, garden.now)
    garden.garden(judged("Is it rude?", ("rude", "polite"), **{"is": "rude"}))
    garden.look()
    with garden.memory.held() as seen:
        seen.tasks["garden"].parts[0].keep["tells"] = [{"word": "rude", "text": "so rude", "at": "x"}]
    Rules(garden.kernel, garden.crud, garden.session).taken(each)
    assert garden.memory.read().tasks["garden"].parts[0].keep["tells"]


def test_a_run_its_person_pressed_is_none_of_the_trigger(garden):
    with garden.user.local("web-session"):
        JobRuns(garden.kernel, garden.crud, garden.chat).now(garden.session, "garden", wait=False)
    garden.carry_out()
    assert garden.ran() == ["done"]
    assert WOKEN not in garden.prompts[-1]


def test_a_look_that_waited_while_the_run_began_does_not_take_it_for_failed(garden, monkeypatch):
    """Two processes look: this one is about to take the memory when the other one begins the run."""
    garden.rows.append("I am angry")
    began, locked = [], Memory._locked

    def begins_first(lock):
        if not began:
            began.append(True)
            assert garden.look() == 1
        locked(lock)

    monkeypatch.setattr(Memory, "_locked", staticmethod(begins_first))
    Rules(garden.kernel, garden.crud, garden.session).look(garden.now)
    assert garden.memory.read().tasks["garden"].run == garden.handed[-1]
    garden.carry_out()
    garden.looks(30)
    assert (garden.ran(), len(garden.handed)) == (["done"], 1)

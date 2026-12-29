"""A Heinzel takes over a scheduled task of Claude, beside the old one first (ADR 0250).

The folder of Claude in here is made up, with made-up tasks.
"""

import io
import json
import threading
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest
from pydantic_ai.messages import ModelResponse, ToolCallPart, ToolReturnPart
from pydantic_ai.models.function import FunctionModel
from rich.console import Console

from heinzel import CallIdentity, CurrentUser, HeinzelError, JobInactive
from heinzel.modules.heinzel import _claude_tasks, _commands, _job_runs, _takeover_needs, _takeovers
from heinzel.modules.heinzel import _takeover_render as render
from heinzel.modules.heinzel._job_journal import JobJournal
from heinzel.modules.heinzel._job_models import MAX_TASK
from heinzel.modules.heinzel._job_runs import JobRuns
from heinzel.modules.heinzel._job_times import next_time
from heinzel.modules.heinzel._session_crud import SessionCrud
from heinzel.modules.heinzel._shared_space import FILES, shared_folder
from heinzel.modules.heinzel._takeover_models import ClaudeTask
from heinzel.modules.heinzel._takeovers import Takeovers
from heinzel.testing import scaled
from tests.unit.modules.heinzel_job_runs_test import ALL, Notices
from tests.unit.modules.user_chat_plugin_test import Plugin, Settings, service

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]

LARCH = "Look at https://larch.org/status. If it does not say OK, send me a notification."


def told(**more) -> ClaudeTask:
    """One that an agent describes."""
    return ClaudeTask(key="0" * 16, source="told", title="Far away", prompt="Say hello.", cron="0 8 * * *", **more)


class Claude:
    """A made-up folder of Claude Desktop."""

    def __init__(self, home: Path) -> None:
        self.home = home
        self.account = home / "Library/Application Support/Claude/claude-code-sessions/account/org"
        self.account.mkdir(parents=True)
        self.rows: list[dict] = []
        self.write()

    def write(self) -> None:
        (self.account / "scheduled-tasks.json").write_text(json.dumps({"scheduledTasks": self.rows}))

    def add(self, name="larch-watchdog", prompt=LARCH, *, tools=(), **more) -> dict:
        place = self.home / ".claude/scheduled-tasks" / name / "SKILL.md"
        place.parent.mkdir(parents=True)
        place.write_text(f"---\nname: {name}\ndescription: Looks after the larch\n---\n\n{prompt}\n")
        row = {"id": name, "cronExpression": "0 * * * *", "enabled": True, "filePath": str(place)}
        row["approvedPermissions"] = [
            {"toolName": tool.partition(":")[0], "ruleContent": tool.partition(":")[2]} for tool in tools
        ]
        self.rows.append(row | more)
        self.write()
        return self.rows[-1]

    def ran(self, name: str, text: str, at: datetime, seconds=60) -> None:
        """A run of a task, as Claude keeps it: a session, and the file of its talk."""
        talk = f"talk-{int(at.timestamp())}"
        said = {
            "scheduledTaskId": name,
            "cliSessionId": talk,
            "createdAt": at.timestamp() * 1000,
            "lastActivityAt": (at.timestamp() + seconds) * 1000,
        }
        (self.account / f"local_{talk}.json").write_text(json.dumps(said))
        lines = [
            {"type": "user", "message": {"content": "go"}},
            {"type": "assistant", "message": {"content": [{"type": "text", "text": text}]}},
            {"type": "assistant", "isSidechain": True, "message": {"content": [{"type": "text", "text": "a helper"}]}},
        ]
        place = self.home / ".claude/projects/-somewhere" / f"{talk}.jsonl"
        place.parent.mkdir(parents=True, exist_ok=True)
        place.write_text("\n".join(json.dumps(line) for line in lines))

    def all_bytes(self) -> dict[str, tuple[bytes, int]]:
        """Every file of Claude, with when it was changed."""
        tops = (self.home / "Library/Application Support/Claude", self.home / ".claude")
        files = [each for top in tops for each in sorted(top.rglob("*")) if each.is_file()]
        return {str(each): (each.read_bytes(), each.stat().st_mtime_ns) for each in files}


class Mac:
    """A throwaway hz beside a made-up Claude, whose AI does what the test says."""

    def __init__(self, kernel, claude: Claude, patch: pytest.MonkeyPatch) -> None:
        self.kernel, self.claude, self.patch = kernel, claude, patch
        self.user, self.crud = kernel.resolve(CurrentUser), kernel.resolve(SessionCrud)
        chat = service(
            self.crud, self.user, Plugin(lambda name: FunctionModel(self.model, model_name=name)), Settings(), []
        )
        chat._playbook_kernel = kernel
        self.runs, self.journal = JobRuns(kernel, self.crud, chat), JobJournal(self.crud)
        self.notices = Notices()
        self.runs._notice = self._notice(self.runs._notice)
        self.steps: list[tuple[str, dict]] = []
        self.report = "The larch is well."
        self.prompts: list[str] = []
        self.answers: list[str] = []
        self.offered: set[str] = set()

    def _notice(self, make):
        def made(*args):
            notice = make(*args)
            notice._notifications = lambda: self.notices
            return notice

        return made

    def model(self, messages, info):
        self.prompts.append(str(messages[0].parts[-1].content))
        self.offered = {tool.name for tool in info.function_tools}
        self.answers += [str(each.content) for each in messages[-1].parts if isinstance(each, ToolReturnPart)]
        if self.steps:
            name, arguments = self.steps.pop(0)
            if name not in self.offered and "use_tool" in self.offered:
                name, arguments = "use_tool", {"name": name, "arguments": arguments}
            return ModelResponse(parts=[ToolCallPart(name, arguments)])
        return ModelResponse(parts=[ToolCallPart(info.output_tools[0].name, {"report": self.report})])

    @property
    def them(self) -> Takeovers:
        return Takeovers(self.kernel, self.crud)

    def key(self, title="Larch watchdog") -> str:
        return next(each.key for each in self.them.all().tasks if each.title == title)

    def row(self, title="Larch watchdog"):
        return next(each for each in self.them.all().tasks if each.title == title)

    def needs(self, title="Larch watchdog") -> dict[tuple[str, str], bool]:
        return {(each.kind, each.what): each.has for each in self.them.plan(self.key(title)).needs}

    def says(self, kind: str, title="Larch watchdog") -> str:
        return next(each.says for each in self.them.plan(self.key(title)).needs if each.kind == kind)

    def take(self, title="Larch watchdog"):
        """Read the plan, press, and wait for the first run."""
        plan = self.them.plan(self.key(title))
        with self.user.local("web-session"):
            taken = self.them.take(plan.task.key, plan.digest, self.runs)
        self.settle()
        return taken

    def settle(self) -> None:
        for thread in threading.enumerate():
            if thread.name == "hz-job-now":
                thread.join(scaled(30))

    def due(self, taken, late=timedelta(seconds=2)):
        """What the background service does at the next time of the job; `late`: so long after it."""
        [job] = self.journal.jobs(taken.session_id)
        slot = next_time(job.job.when, _job_runs.datetime.now(UTC))

        class Then(datetime):
            @classmethod
            def now(cls, tz=None):
                return (slot + late).astimezone(tz)

        self.patch.setattr(_job_runs, "datetime", Then)
        with self.user.using(CallIdentity(self.user.owner(), "daemon", "service", "hz", ALL)):
            done = self.runs.due(taken.session_id, taken.job_id, slot)
        assert not isinstance(done, JobInactive), done
        return self.last(taken)

    def last(self, taken):
        return self.journal.runs(taken.session_id, taken.job_id)[0]


@pytest.fixture
def mac(make_kernel, tmp_path, monkeypatch):
    home = tmp_path.resolve() / "person"
    home.mkdir()
    claude = Claude(home)
    monkeypatch.setattr(_claude_tasks, "claude_folder", lambda: home / "Library/Application Support/Claude")
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(home / ".claude"))
    monkeypatch.setattr(_commands, "users_feature_enabled", lambda _name: True)
    monkeypatch.setattr(_commands.fence, "missing", lambda: "")
    kernel = make_kernel(builtins=True)
    made = Mac(kernel, claude, monkeypatch)
    with made.user.local("cli"):
        yield made
        made.settle()


# What stands in Claude's lists ----------------------------------------------------------------------------------------


def test_the_list_says_what_there_is_when_it_runs_and_that_nobody_took_it_over(mac):
    mac.claude.add()
    mac.claude.add("tidy", "Tidy up.", displayName="Tidy the shed", enabled=False, cronExpression="30 7 * * 1-5")
    found = mac.them.all()
    assert found.problems == []
    assert [(each.title, each.state, each.on, each.when) for each in found.tasks] == [
        ("Larch watchdog", "found", True, "every hour, on the hour, day and night"),
        ("Tidy the shed", "found", False, "Mon, Tue, Wed, Thu, Fri at 07:30"),
    ]
    assert found.tasks[0].about == "Looks after the larch"
    assert "account" not in found.model_dump_json()


def test_without_claude_there_is_nothing_and_no_problem(mac):
    (mac.claude.account / "scheduled-tasks.json").unlink()
    assert mac.them.all().tasks == []
    assert "no scheduled tasks" in render.render_tasks(mac.them.all()).plain


def test_a_list_and_a_row_hz_cannot_read_are_named(mac):
    mac.claude.add()
    mac.claude.rows.append({"name": "no id"})
    mac.claude.write()
    found = mac.them.all()
    assert [each.title for each in found.tasks] == ["Larch watchdog"]
    assert "written in a way hz can't read" in found.problems[0]
    (mac.claude.account / "scheduled-tasks.json").write_text("{")
    assert "can't be read" in mac.them.all().problems[0]


def test_only_the_tasks_own_prompt_is_opened_and_no_link_is_followed(mac, tmp_path):
    secret = tmp_path / "secret" / "SKILL.md"
    secret.parent.mkdir()
    secret.write_text("a secret")
    mac.claude.add("elsewhere", filePath=str(secret))
    mac.claude.add("linked")
    linked = Path(mac.claude.rows[-1]["filePath"])
    linked.unlink()
    linked.symlink_to(secret)
    for title in ("Elsewhere", "Linked"):
        plan = mac.them.plan(mac.key(title))
        assert plan.problem == "hz can't read the prompt of this task."
        assert plan.job is None
        assert "secret" not in plan.task.prompt


# What a Heinzel would need --------------------------------------------------------------------------------------------


def test_the_plan_names_what_a_heinzel_has_and_first_what_is_missing(mac):
    inside = shared_folder(mac.kernel.settings) / FILES / "logs"
    inside.mkdir(parents=True)
    outside = Path.home() / "project"
    outside.mkdir()
    mac.claude.add(
        prompt=f"{LARCH} Then read the logs in ~/project. Look at http://localhost:3000 as well. Alert me.",
        userSelectedFolders=[str(inside)],
        tools=(
            "Bash:ls:*",
            "Bash:curl:*",
            "Bash:nowhere-to-be-found:*",
            "Read",
            "WebSearch",
            "Odd",
            "mcp__garden__water",
        ),
    )
    needs = mac.needs()
    assert needs == {
        ("command", "ls"): True,
        ("command", "curl"): False,
        ("command", "nowhere-to-be-found"): False,
        ("folder", str(inside)): True,
        ("folder", str(outside)): False,
        ("web", "larch.org"): True,
        ("web", "localhost"): False,
        ("search", "searching the web"): False,
        ("connector", "garden"): False,
        ("notice", "a notice"): True,
        ("alert", "an alert"): False,
        ("other", "Odd"): False,
    }
    plan = mac.them.plan(mac.key())
    assert [each.has for each in plan.needs] == sorted(each.has for each in plan.needs)
    said = render.render_plan(plan).plain
    assert "missing" in said
    does = said.partition("What it does:")[2].partition("What it needs:")[0]
    assert " ".join(line.partition("│ ")[2] for line in does.strip().splitlines()) == plan.task.prompt
    assert "press in the app" in said


def test_a_ninth_thing_is_said_to_be_too_much_also_when_it_is_the_persons_data(mac, monkeypatch):
    names = [f"birch{number}" for number in range(8)]
    here = [SimpleNamespace(place=f"mcp:{name}", name=name) for name in names]
    monkeypatch.setattr(_takeover_needs, "places", lambda _kernel: here)
    monkeypatch.setattr(_takeover_needs, "looked_up", lambda _kernel, access, _had: access)
    monkeypatch.setattr(_takeover_needs, "readable", lambda _kernel: frozenset({"mail"}))
    mac.claude.add(tools=[*(f"mcp__{name}__look" for name in names), "mcp__gmail__read"])
    needs, plan = mac.needs(), mac.them.plan(mac.key())
    assert len(plan.access.may) == 8
    assert [what for (kind, what), has in needs.items() if kind in {"data", "connector"} and not has] == ["your mail"]
    assert "eight things at most" in mac.says("data")


@pytest.mark.parametrize("folder", ["~nobody-is-called-so/x", "/larches/a\0b"])
def test_a_folder_that_can_not_be_one_is_missing_and_breaks_nothing(mac, folder):
    mac.them.offer(told(folders=[folder]), "Birch")
    assert mac.needs("Far away") == {("folder", folder): False}


def test_who_reads_mail_as_well_is_told_that_the_rest_is_closed_after_it(mac, monkeypatch):
    monkeypatch.setattr(_takeover_needs, "readable", lambda _kernel: frozenset({"mail", "calendar"}))
    mac.claude.add("pages", f"{LARCH} Say what is new since the last run.")
    mac.claude.add("mail", "Look at my mail.", tools=("mcp__gmail__read",))
    both = ("mcp__gmail__read", "mcp__calendar__list")
    mac.claude.add("both", f"{LARCH} Say what is new since the last run.", tools=both)
    line = "Once a run has read your calendar or your mail, it opens no page and asks no other place."
    assert [line in mac.them.plan(mac.key(title)).limits for title in ("Pages", "Mail", "Both")] == [False, False, True]
    memory = "memory", "a memory from run to run"
    assert (mac.needs("Pages")[memory], mac.needs("Both")[memory]) == (True, False)


def test_without_commands_the_plan_says_so_for_commands_and_files(mac, monkeypatch):
    monkeypatch.setattr(_commands, "users_feature_enabled", lambda _name: False)
    mac.claude.add("garden", "Remember the last run.", tools=("Bash", "Read"))
    assert set(mac.needs("Garden").values()) == {False}
    assert "Switch commands on in Settings" in mac.says("command", "Garden")


def test_a_run_that_takes_longer_than_a_heinzels_is_said_beforehand(mac):
    mac.claude.add()
    mac.claude.ran("larch-watchdog", "Fine.", datetime.now(UTC) - timedelta(hours=1), seconds=900)
    assert mac.needs()["length", "about 15 minutes for a run"] is False


def test_a_task_every_minute_comes_every_five_and_a_day_of_the_month_not_at_all(mac):
    mac.claude.add("often", cronExpression="* * * * *")
    mac.claude.add("monthly", cronExpression="0 9 1 * *")
    often, monthly = mac.them.plan(mac.key("Often")), mac.them.plan(mac.key("Monthly"))
    assert (often.same_times, often.job.when.every_minutes) == (False, 5)
    assert mac.needs("Often")["times", "the same times"] is False
    assert monthly.job is None
    assert "days of the month" in monthly.problem


# An agent suggests, the person presses --------------------------------------------------------------------------------


def test_an_agent_suggests_and_only_the_person_puts_it_away(mac, monkeypatch):
    told = []
    monkeypatch.setattr(Takeovers, "_tell", lambda _self, key: told.append(key))
    mac.claude.add()
    row = mac.them.propose(mac.key(), "Birch")
    assert (row.state, row.proposed_by) == ("proposed", "Birch")
    assert told == [row.key]
    assert mac.crud.repository.heads() == []
    mac.them.put_away(row.key)
    assert mac.row().state == "found"


def test_an_agent_describes_a_task_hz_cannot_see(mac):
    task = told()
    row = mac.them.offer(task, "Birch")
    assert mac.them.offer(task, "Birch").key == row.key
    assert [each.title for each in mac.them.all().tasks] == ["Far away"]
    with pytest.raises(HeinzelError, match="leave the old one on"):
        mac.them.is_off(row.key)
    taken = mac.take("Far away")
    assert taken.task.state == "trial"
    assert mac.them.is_off(row.key).state == "moved"
    with pytest.raises(HeinzelError, match="does this one already"):
        mac.them.offer(task, "Birch")


def test_a_described_task_put_away_after_its_heinzel_retired_gets_a_new_one(mac):
    row = mac.them.offer(told(), "Birch")
    first = mac.take("Far away")
    mac.crud.retire(first.session_id, "enough")
    mac.them.put_away(row.key)
    assert mac.them.all().tasks == []
    mac.them.offer(told(), "Birch")
    second = mac.take("Far away")
    assert (second.task.state, second.session_id == first.session_id) == ("trial", False)


def test_a_described_task_comes_back_with_its_heinzel(mac):
    row = mac.them.offer(told(), "Birch")
    first = mac.take("Far away")
    mac.crud.retire(first.session_id, "enough")
    mac.them.put_away(row.key)
    mac.crud.retire(first.session_id, "again", retired=False)
    assert (mac.row("Far away").state, mac.row("Far away").session_id) == ("trial", first.session_id)
    with pytest.raises(HeinzelError, match="does this one already"):
        mac.them.offer(told(), "Birch")


def test_twenty_described_tasks_wait_at_most(mac, monkeypatch):
    monkeypatch.setattr(_takeovers, "_MOST_TOLD", 1)
    mac.them.offer(ClaudeTask(key="0" * 16, source="told", title="One", prompt="One."), "Birch")
    with pytest.raises(HeinzelError, match="puts some away first"):
        mac.them.offer(ClaudeTask(key="0" * 16, source="told", title="Two", prompt="Two."), "Birch")


# The trial ------------------------------------------------------------------------------------------------------------


def test_from_the_list_over_the_press_to_the_day_the_old_one_is_off(mac):
    row = mac.claude.add()
    mac.claude.ran("larch-watchdog", "Claude: all is well.", datetime.now(UTC) - timedelta(minutes=9))
    before = mac.claude.all_bytes()
    taken = mac.take()
    assert (taken.task.state, taken.task.on, taken.task.heinzel) == ("trial", True, "Larch watchdog")
    [standing] = mac.journal.jobs(taken.session_id)
    assert (standing.job.task, standing.job.when.every_minutes) == (LARCH, 60)
    assert LARCH in mac.prompts[0]
    compared = mac.them.compared(taken.task.key)
    assert compared.heinzel[0].text.endswith("The larch is well.")
    assert [each.text for each in compared.claude] == ["Claude: all is well."]
    said = render.render_compared(compared).plain
    assert "The larch is well." in said
    assert "Claude: all is well." in said
    assert mac.claude.all_bytes() == before  # nothing at Claude is different
    with pytest.raises(HeinzelError, match="hz sees it there"):
        mac.them.is_off(taken.task.key)
    row["enabled"] = False  # the person switched it off there
    mac.claude.write()
    assert mac.row().state == "moved"
    assert "The old one is off." in render.render_tasks(mac.them.all()).plain


def test_a_press_takes_the_plan_that_was_read_and_once(mac):
    mac.claude.add()
    plan = mac.them.plan(mac.key())
    with pytest.raises(HeinzelError, match="read it again"):
        mac.them.take(plan.task.key, "0" * 64, mac.runs)
    Path(mac.claude.rows[0]["filePath"]).write_text("Something else.")
    with pytest.raises(HeinzelError, match="read it again"):
        mac.them.take(plan.task.key, plan.digest, mac.runs)
    assert mac.crud.repository.heads() == []
    mac.take()
    with pytest.raises(HeinzelError, match="does this one already"):
        mac.take()


def test_a_task_that_changed_or_went_at_claude_is_said(mac):
    mac.claude.add()
    mac.take()
    assert not mac.row().changed
    Path(mac.claude.rows[0]["filePath"]).write_text("Something else.")
    assert mac.row().changed
    mac.claude.rows.clear()
    mac.claude.write()
    assert mac.row().state == "moved"
    (mac.claude.account / "scheduled-tasks.json").write_text("{")
    gone = mac.row()
    assert (gone.state, "whether it is on" in gone.problem) == ("trial", True)


def test_a_task_is_free_again_once_its_heinzel_is_retired(mac):
    mac.claude.add()
    taken = mac.take()
    mac.crud.retire(taken.session_id, "enough")
    assert mac.row().state == "found"
    assert mac.take().session_id != taken.session_id


@pytest.mark.parametrize("error", [HeinzelError("it needs repair"), PermissionError("no")])
def test_a_heinzel_that_can_not_be_read_now_still_counts_and_gets_no_second(mac, monkeypatch, error):
    mac.claude.add()
    first, plan = mac.take(), mac.them.plan(mac.key())

    def broken(_self, _session):
        raise error

    with monkeypatch.context() as patch:
        patch.setattr(_takeovers.JobJournal, "_events", broken)
        row = mac.row()
        assert (row.state, row.session_id, "can't read the Heinzel" in row.problem) == ("trial", first.session_id, True)
        said = render.render_task(row).plain
        assert "On trial with Larch watchdog." in said
        assert "Both run now" not in said
        assert mac.them.compared(row.key).heinzel == []
        with pytest.raises(HeinzelError, match="makes no second one"):
            mac.them.take(row.key, plan.digest, mac.runs)
        with pytest.raises(HeinzelError, match="makes no second one"):
            mac.them.propose(row.key, "Birch")
    assert (mac.row().state, mac.row().problem) == ("trial", "")
    assert "Both run now" in render.render_task(mac.row()).plain
    assert len(mac.crud.repository.heads()) == 1


def test_while_the_heinzel_can_not_be_read_nothing_says_that_it_does_a_task_whose_old_one_is_off(mac, monkeypatch):
    mac.claude.add()
    mac.take()
    mac.claude.rows.clear()
    mac.claude.write()
    assert "Larch watchdog does it. The old one is off." in render.render_task(mac.row()).plain

    def broken(_self, _session):
        msg = "it needs repair"
        raise HeinzelError(msg)

    monkeypatch.setattr(_takeovers.JobJournal, "_events", broken)
    said = render.render_task(mac.row()).plain
    assert "Larch watchdog took it over. The old one is off." in said
    assert "Larch watchdog does it" not in said


def test_a_task_is_free_again_once_its_heinzel_is_deleted(mac, monkeypatch):
    mac.claude.add()
    mac.take()
    monkeypatch.setattr(type(mac.crud.repository), "reserved_session_ids", lambda _self: ())
    assert (mac.row().state, mac.row().problem) == ("found", "")


def test_a_long_prompt_becomes_a_skill_the_job_goes_by(mac):
    prompt = "Look after the larch.\n" + "Say what is new there.\n" * (MAX_TASK // 20)
    mac.claude.add(prompt=prompt)
    plan = mac.them.plan(mac.key())
    assert plan.skill.startswith("larch-watchdog-")
    taken = mac.take()
    assert mac.last(taken).outcome == "done", mac.last(taken).reason
    assert prompt.strip()[-200:] in "\n".join([*mac.prompts, *mac.answers])


def test_what_a_terminal_shows_fits_every_state(mac):
    mac.claude.add()
    mac.them.propose(mac.key(), "Birch")
    console = Console(width=80, record=True, file=io.StringIO())
    console.print(render.render_tasks(mac.them.all()))
    assert "Birch suggests that a Heinzel takes it over." in console.export_text()
    taken = mac.take()
    assert taken.session_id in render.render_taken(taken).plain

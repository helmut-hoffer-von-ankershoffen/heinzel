"""What a job really runs on: by name, held to a version, and on the next higher one when that is gone (ADR 0256)."""

import json
import sys
from pathlib import Path

import pytest

from heinzel.modules.heinzel._crew import Crew as Everybody
from heinzel.modules.heinzel._job_choice import JobChoices
from heinzel.modules.heinzel._job_journal import JobJournal
from heinzel.modules.heinzel._job_model import JobModel
from heinzel.modules.heinzel._job_models import Access, HeinzelJob, JobRun, JobView
from heinzel.modules.heinzel._job_render import render_jobs, render_run
from heinzel.modules.heinzel._job_runs_on import RunsOn, named_fully
from heinzel.modules.heinzel._model_names import ran_on, remember
from heinzel.modules.heinzel._model_versions import gone, note_gone
from heinzel.modules.heinzel._user_chat import UserChatService
from tests.unit.modules.heinzel_change_test import BRIEF, helga  # noqa: F401
from tests.unit.modules.heinzel_job_runs_test import House
from tests.unit.modules.heinzel_talk_model_test import nele  # noqa: F401
from tests.unit.modules.user_chat_test import CLAUDE_PRELUDE, FixtureConfig

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]

SONNET = JobModel(model="claude-sonnet-5-5", effort="medium", access="claude-code", title="Sonnet 5.5", why="It writes")


class Claude:
    """A Claude Code whose models come and go, and which writes down each model it was asked for."""

    def __init__(self, folder: Path) -> None:
        self.folder, self.path = folder, folder / "fake-claude"
        self.has(sonnet="claude-sonnet-5-5", haiku="claude-haiku-5-5", opus="claude-opus-5-5")
        self.path.write_text(
            f"""#!{sys.executable}
import json,sys
{CLAUDE_PRELUDE}
payload=request_of(sys.argv[1:], sys.stdin.read())
model=sys.argv[sys.argv.index('--model')+1] if '--model' in sys.argv else 'sonnet'
effort=sys.argv[sys.argv.index('--effort')+1] if '--effort' in sys.argv else None
open({str(folder / "asked")!r},'a').write(f'{{model}} {{effort}}\\n')
has=json.load(open({str(folder / "has.json")!r}))
if has.get('down') or not (model in has['names'] or model in has['names'].values()):
 print(json.dumps({{'type':'result','subtype':'error','is_error':True,'result':'no',
  'api_error_status':has.get('down') or 404}}))
 sys.exit(1)
wire={{'kind':'tool','name':payload['outputs'][-1],'arguments':{{'report':'All is well.'}},'text':None}}
used={{has['names'].get(model,model):{{'inputTokens':10,'outputTokens':5}}}}
print(json.dumps({{'type':'result','subtype':'success','is_error':False,'permission_denials':[],
 'structured_output':wire,'modelUsage':used,'usage':{{'input_tokens':10,'output_tokens':5}}}}))
""",
            encoding="utf-8",
        )
        self.path.chmod(0o700)

    def has(self, *, down: int | None = None, **names: str) -> None:
        (self.folder / "has.json").write_text(json.dumps({"names": names, "down": down}), encoding="utf-8")

    @property
    def asked(self) -> list[str]:
        there = self.folder / "asked"
        return there.read_text(encoding="utf-8").splitlines() if there.exists() else []


class Home(House):
    """One Heinzel with one job on Claude Code."""

    def __init__(self, folder: Path) -> None:
        self.claude = Claude(folder)
        super().__init__(folder, config=FixtureConfig(self.claude.path))
        self.kernel.settings.state_dir.mkdir(exist_ok=True)
        self.state = folder / "state"

    def run(self) -> JobRun:
        self.due()
        with self.user.local("cli"):
            return self.last()

    def on(self, job: HeinzelJob):
        with self.user.local("cli"):
            return RunsOn(self.chat, self.crud, self.session, Access()).of(job)


@pytest.fixture
def home(tmp_path, monkeypatch) -> Home:
    monkeypatch.setattr(UserChatService, "names_kept", property(lambda _: tmp_path / "state"))
    return Home(tmp_path)


# A run and its record -------------------------------------------------------------------------------------------------


def test_a_job_is_held_to_the_version_that_answered_first(home):
    job = home.job(runs_on=JobModel(model="sonnet", effort="medium", access="claude-code", title="Sonnet"))
    assert home.on(job).words == "Sonnet (its version is not known yet), medium"
    first = home.run()
    assert (first.ran_on.title, first.ran_on.effort) == ("Sonnet 5.5", "medium")
    home.claude.has(sonnet="claude-sonnet-5-6", older="claude-sonnet-5-5")
    remember(home.state, "claude-sonnet-5-6")
    assert home.on(job).words == "Sonnet 5.5, medium"  # a newer one alone changes nothing
    home.run()
    assert home.claude.asked == ["sonnet medium", "claude-sonnet-5-5 medium"]


def test_a_version_that_is_gone_goes_on_the_next_higher_one_in_the_same_run(home):
    job = home.job(runs_on=SONNET)
    remember(home.state, "claude-sonnet-5-10")
    home.claude.has(sonnet="claude-sonnet-5-10", opus="claude-opus-5-6")
    run = home.run()
    line = "Sonnet 5.5 is not offered any more, so it runs on Sonnet 5.10, medium."
    assert home.claude.asked == ["claude-sonnet-5-5 medium", "claude-sonnet-5-10 medium"]
    assert (run.outcome, run.ran_on.title) == ("done", "Sonnet 5.10")
    assert run.report.startswith(line)
    with home.user.local("cli"):
        [latest, first] = home.journal.runs(home.session, "blog", 2)
        kept = home.journal.jobs(home.session)[0].job
    assert latest.run_id == run.run_id
    assert (first.outcome, "began again on the next model" in first.reason) == ("skipped", True)
    assert kept.runs_on == job.runs_on  # the person's own choice stays
    shown = home.on(kept)
    assert (shown.words, shown.chosen, shown.instead) == ("Sonnet 5.10, medium", "Sonnet 5.5, medium", line)
    assert "Sonnet 5.5" not in home.run().report  # said once
    assert not [each for each in home.notices.sent if "did not get done" in each[0] + each[1]]


def test_the_next_family_does_it_where_no_version_is_higher(home):
    home.job(runs_on=JobModel(model="claude-opus-5-6", effort="high", access="claude-code", title="Opus 5.6"))
    for each in ("claude-opus-5-5", "claude-fable-5-1"):
        remember(home.state, each)
    note_gone(home.state, "claude-code", "claude-opus-5-6")
    home.claude.has(opus="claude-opus-5-5", fable="claude-fable-5-1")
    run = home.run()
    assert run.ran_on.title == "Fable 5.1"
    assert run.report.startswith("Opus 5.6 is not offered any more, so it runs on Fable 5.1, high.")
    assert "That costs clearly more." in run.report


def test_where_nothing_is_higher_a_lower_one_is_never_taken_in_silence(home):
    job = home.job(runs_on=JobModel(model="claude-fable-5-1", effort="high", access="claude-code", title="Fable 5.1"))
    note_gone(home.state, "claude-code", "claude-fable-5-1")
    note_gone(home.state, "claude-code", "fable")
    remember(home.state, "claude-opus-5-6")
    assert home.on(job).instead.endswith("There is nothing higher here.")


@pytest.mark.parametrize("status", [429, 500, 529, 401])
def test_an_outage_is_not_gone(home, status):
    job = home.job(runs_on=SONNET)
    home.claude.has(sonnet="claude-sonnet-5-6", down=status)
    run = home.run()
    assert (run.outcome, set(home.claude.asked)) == ("failed", {"claude-sonnet-5-5 medium"})
    assert gone(home.state, "claude-code") == frozenset()
    assert home.on(job).words == "Sonnet 5.5, medium"


def test_an_old_job_says_what_it_runs_on_and_when_that_changes(home):
    job = home.job()
    assert home.on(job).words == "Haiku (its version is not known yet), the effort Claude Code sets itself"
    assert home.run().report == "All is well."
    home.claude.has(haiku="claude-haiku-5-6")
    run = home.run()
    assert (run.ran_on.title, home.claude.asked) == ("Haiku 5.6", ["haiku None", "haiku None"])
    assert run.report.startswith("This job ran on Haiku 5.5 until now. From now on it runs on Haiku 5.6.")
    assert home.run().report == "All is well."


def test_german_is_answered_in_german(home):
    home.job(runs_on=SONNET)
    with home.user.local("web-session"):
        from heinzel.modules.heinzel._session_models import MessageRequest

        home.crud.accept(
            home.session, MessageRequest(request_id="de", text="Sag mir bitte jeden Morgen, wie es dem Blog geht")
        )
        choices = JobChoices(home.chat, home.crud, home.session, Access())
        remember(home.state, "claude-sonnet-5-6")
        note_gone(home.state, "claude-code", "claude-sonnet-5-5")
        said = choices.instead(home.journal.jobs(home.session)[0].job, "German")
    assert said == "Sonnet 5.5 gibt es nicht mehr, darum läuft dieser Job jetzt mit Sonnet 5.6, medium."


# Two Macs -------------------------------------------------------------------------------------------------------------


def test_each_mac_goes_by_its_own_list(tmp_path, monkeypatch):
    """The job carries the choice alone; which version stands in for it, each hz finds for itself."""
    lists = {"one": tmp_path / "one", "other": tmp_path / "other"}
    remember(lists["one"], "claude-sonnet-5-5")
    remember(lists["other"], "claude-sonnet-5-6")
    note_gone(lists["other"], "claude-code", "claude-sonnet-5-5")
    here = Home(tmp_path)
    job, said = here.job(runs_on=SONNET), {}
    for name, folder in lists.items():
        monkeypatch.setattr(UserChatService, "names_kept", property(lambda _, folder=folder: folder))
        said[name] = here.on(job).words
    assert said == {"one": "Sonnet 5.5, medium", "other": "Sonnet 5.6, medium"}
    assert here.on(job).chosen == "Sonnet 5.5, medium"


# What tells of it -----------------------------------------------------------------------------------------------------


def text(shown) -> str:
    from rich.console import Console

    console = Console(width=200)
    with console.capture() as said:
        console.print(shown)
    return said.get()


def test_the_page_the_terminal_and_the_heinzel_name_it(nele, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setattr(UserChatService, "names_kept", property(lambda _: tmp_path))
    remember(tmp_path, "claude-haiku-4-5-20251001")
    jobs = nele("jobs")
    view: JobView = jobs.jobs[0]
    named = "Haiku 4.5, the effort Claude Code sets itself"
    assert (view.runs_on.words, view.runs_on.now.model) == (named, "claude-haiku-4-5-20251001")
    assert f"Runs on: {named}" in text(render_jobs(jobs))
    with nele.user.local("cli"):
        crew = Everybody(JobJournal(nele.crud), nele.session, kernel=nele.kernel)
        said = crew.whole(crew.others.one(nele.session)).said
    assert [each["runs_on"] for each in said["jobs"]] == [named]


def test_a_run_says_what_it_really_ran_on():
    run = JobRun(run_id="run-1", job_id=BRIEF.job_id, started_at="2026-12-28T08:00:00Z", outcome="done")
    assert "on Sonnet 5.6, medium" in text(
        render_run(run.model_copy(update={"ran_on": ran_on("claude-sonnet-5-6", "Sonnet 5.6", "medium")}))
    )
    assert named_fully(None, "acme") == "a model its AI doesn't name"
    assert named_fully(ran_on("gpt-5.6-mini", "GPT 5.6 mini", None), "acme") == "GPT 5.6 mini, no effort to choose"

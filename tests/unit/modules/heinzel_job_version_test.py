"""What a job really runs on: by name, held to a version, and on the next higher one when that is gone (ADR 0256)."""

import json
import sys
from dataclasses import replace
from pathlib import Path

import pytest

from heinzel import HeinzelError
from heinzel.kernel import ModelOffer
from heinzel.modules.heinzel._changes import Changes
from heinzel.modules.heinzel._crew import Crew as Everybody
from heinzel.modules.heinzel._crew_words import lines
from heinzel.modules.heinzel._job_choice import JobChoices
from heinzel.modules.heinzel._job_journal import JobJournal
from heinzel.modules.heinzel._job_model import JobModel
from heinzel.modules.heinzel._job_models import Access, HeinzelJob, JobRun, JobView
from heinzel.modules.heinzel._job_render import render_jobs, render_run
from heinzel.modules.heinzel._job_runs import JobRuns
from heinzel.modules.heinzel._job_runs_on import RunsOn, named_fully, titles_heard
from heinzel.modules.heinzel._levels import HeinzelIntelligence
from heinzel.modules.heinzel._model_names import ran_on, remember
from heinzel.modules.heinzel._model_versions import gone, note_answer, note_gone
from heinzel.modules.heinzel._user_chat import UserChatService
from tests.unit.modules.heinzel_change_test import BRIEF, helga  # noqa: F401
from tests.unit.modules.heinzel_job_model_test import chosen, said, saves
from tests.unit.modules.heinzel_job_runs_test import House
from tests.unit.modules.heinzel_talk_model_test import nele  # noqa: F401
from tests.unit.modules.user_chat_plugin_test import Plugin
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

    @property
    def said(self) -> list[str]:
        """What stands in the chat as an answer, oldest first."""
        with self.user.local("cli"):
            events = self.crud.repository.control_read(self.session).events
            return [self.crud.read_message(self.session, e).text for e in events if e.kind == "message.replied"]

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
    assert home.on(job).words == "Sonnet (version not known yet), medium"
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
    assert (first.outcome, "this run did nothing" in first.reason) == ("skipped", True)
    assert kept.runs_on == job.runs_on  # the person's own choice stays
    shown = home.on(kept)
    assert (shown.words, shown.chosen, shown.instead) == ("Sonnet 5.10, medium", "Sonnet 5.5, medium", line)
    assert "Sonnet 5.5" not in home.run().report  # said once
    assert not [each for each in home.notices.sent if "did not get done" in each[0] + each[1]]
    again = "Sonnet 5.5 is not there any more, so this run did nothing; the next model takes over."
    assert (home.said[0], len(home.said)) == (again, 3)  # and the two reports
    assert not [each for each in home.said if "Go on" in each or "Nothing was done" in each]
    assert first.ran_on is None  # nothing answered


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
    assert run.ran_on is None  # nothing answered


def test_an_outage_is_not_said_to_be_another_jobs_model_that_went(home):
    home.job(runs_on=SONNET)
    home.claude.has(down=529)
    execute = home.chat._execute

    def meanwhile(*args, **kwargs):
        note_gone(home.state, "claude-code", "claude-opus-5-1")
        return execute(*args, **kwargs)

    home.chat._execute = meanwhile
    assert home.run().outcome == "failed"
    with home.user.local("cli"):
        assert len(home.journal.runs(home.session, "blog", 5)) == 1


def test_a_whole_family_that_is_gone_leaves_only_short_words_and_one_report(home):
    home.job(runs_on=JobModel(model="claude-haiku-5-5", effort="low", access="claude-code", title="Haiku 5.5"))
    home.claude.has(sonnet="claude-sonnet-5-6")
    run = home.run()
    assert (run.outcome, run.ran_on.title) == ("done", "Sonnet 5.6")
    assert [each.partition(" is not there")[0] for each in home.said[:-1]] == ["Haiku 5.5", "Haiku"]
    assert "All is well." in home.said[-1]


def test_a_german_job_says_all_of_it_in_german(home):
    """Nobody has written in its chat, and its role tells no language: its own words do."""
    home.job(runs_on=SONNET, title="Wetter", task="Sag mir, wie das Wetter heute wird.")
    home.claude.has(sonnet="claude-sonnet-5-6")
    home.run()
    assert home.said[0] == ("Sonnet 5.5 gibt es nicht mehr, darum hat dieser Lauf nichts getan; das nächste übernimmt.")
    assert "darum läuft dieser Job jetzt mit Sonnet 5.6, medium." in home.said[1]


@pytest.mark.parametrize(
    ("answers", "line"),
    [
        (
            "claude-sonnet-5-6",
            "This job asks for Sonnet 5.5, but Sonnet 5.6 answers, so it runs on Sonnet 5.6, medium.",
        ),
        (
            "claude-opus-5-6",
            (
                "This job asks for Sonnet 5.5, but Opus 5.6 answers, so it runs on Opus 5.6, medium. "
                "That costs clearly more."
            ),
        ),
    ],
)
def test_another_model_that_answers_is_named_and_said_once(home, answers, line):
    job = home.job(runs_on=SONNET)
    remember(home.state, "claude-sonnet-5-5")
    home.claude.has(**{"claude-sonnet-5-5": answers})
    run = home.run()
    on = home.on(job)
    assert run.report.startswith(line)
    assert (on.words, on.instead) == (f"{run.ran_on.title}, medium", line)
    assert home.run().report == "All is well."
    home.claude.has(sonnet="claude-sonnet-5-5")
    home.run()
    assert (home.on(job).words, home.on(job).instead) == ("Sonnet 5.5, medium", "")  # it answers itself again


@pytest.mark.parametrize(
    ("language", "line"),
    [
        (
            "",
            (
                "Sonnet 5.5 is not offered any more. This job asks for Sonnet 5.6 now, but Opus 5.5 answers, so it "
                "runs on Opus 5.5, medium. That costs clearly more."
            ),
        ),
        (
            "German",
            (
                "Sonnet 5.5 gibt es nicht mehr, darum fragt dieser Job jetzt nach Sonnet 5.6, aber es antwortet Opus "
                "5.5. Darum läuft er mit Opus 5.5, medium. Das kostet deutlich mehr."
            ),
        ),
    ],
)
def test_a_version_that_is_gone_and_another_model_for_the_next_one_are_both_said(home, language, line):
    job = home.job(runs_on=SONNET)
    remember(home.state, "claude-sonnet-5-6")
    home.claude.has(**{"claude-sonnet-5-6": "claude-opus-5-5"})
    run = home.run()
    assert run.ran_on.title == "Opus 5.5"
    with home.user.local("cli"):
        choices = JobChoices(home.chat, home.crud, home.session, Access(), job)
        assert choices.instead(job, language) == line
    assert language or run.report.startswith(line)


def test_a_card_names_the_model_that_answers_for_the_one_it_asks_for(nele, tmp_path, monkeypatch):  # noqa: F811
    """Else it says “Opus 5.5” above and warns of what Opus 5.7 costs below."""
    monkeypatch.setattr(UserChatService, "names_kept", property(lambda _: tmp_path))
    for each in ("claude-sonnet-5-6", "claude-opus-5-5"):
        remember(tmp_path, each)
    saves(nele, model="sonnet", effort="medium")
    note_answer(tmp_path, "claude-code", "claude-opus-5-5", "claude-opus-5-7")
    view = nele("job-model", job_id=nele.job().job_id, model="claude-opus-5-5", effort="max")
    assert (view.would.title, view.costs_more) == ("Opus 5.7", True)
    assert view.warning.startswith("Opus 5.7 answers when hz asks for Opus 5.5. This job will cost clearly more")
    heard, _ = said(nele, "This one is too shallow.", model="claude-opus-5-5", effort="high")
    assert "Opus 5.7 answers when hz asks for Opus 5.5." in heard
    assert nele("job-model", job_id=nele.job().job_id).warning == ""


@pytest.mark.parametrize("how", ["a word", "its page"])
def test_an_effort_alone_keeps_the_version_a_job_is_held_to_when_a_newer_one_was_seen(
    nele,  # noqa: F811
    tmp_path,
    monkeypatch,
    how,
):
    monkeypatch.setattr(UserChatService, "names_kept", property(lambda _: tmp_path))
    remember(tmp_path, "claude-sonnet-5-5")
    saves(nele, model="sonnet", effort="low")
    remember(tmp_path, "claude-sonnet-5-6")
    assert "claude-sonnet-5-5" in [each.model for each in nele("job-model", job_id=nele.job().job_id).models]
    if how == "a word":
        said(nele, "Think harder in this one, high effort.", effort="high")
    else:
        saves(nele, effort="high")
    assert chosen(nele) == ("claude-sonnet-5-5", "high")


@pytest.mark.parametrize(
    ("message", "line"),
    [
        ("Haiku with low effort is enough for this one.", "“{title}” runs on Haiku 5.5, low now."),
        ("Mach den Job bitte nur noch mit Haiku und wenig Aufwand.", "„{title}“ läuft ab jetzt mit Haiku 5.5, low."),
    ],
)
def test_the_only_job_is_named_and_not_its_heinzel(nele, tmp_path, monkeypatch, message, line):  # noqa: F811
    monkeypatch.setattr(UserChatService, "names_kept", property(lambda _: tmp_path))
    remember(tmp_path, "claude-haiku-5-5")
    assert len(nele("jobs").jobs) == 1
    assert said(nele, message, model="haiku", effort="low")[1] == line.format(title=nele.job().title)


@pytest.mark.parametrize(
    ("message", "line"),
    [
        ("Do this one with Opus, high effort.", "“{title}” runs on Opus (version not known yet), high now."),
        (
            "Mach den Job bitte mit Opus und hohem Aufwand.",
            "„{title}“ läuft ab jetzt mit Opus (Version noch nicht bekannt), high.",
        ),
    ],
)
def test_the_line_about_a_change_says_that_the_version_is_not_known(nele, tmp_path, monkeypatch, message, line):  # noqa: F811
    monkeypatch.setattr(UserChatService, "names_kept", property(lambda _: tmp_path))
    assert said(nele, message, model="opus", effort="high")[1] == line.format(title=nele.job().title)


def test_what_was_saved_says_it_until_the_version_is_known(home):
    """The Saved card reads its words from the list of changes."""

    def newest() -> str:
        with home.user.local("cli"):
            return Changes(home.crud, home.session).seen(limit=5).changes[0].line

    job = home.job()
    opus = JobModel(model="opus", effort="max", access="claude-code", title="Opus")
    with home.user.local("web-session"):
        home.journal.save(home.session, job.model_copy(update={"runs_on": opus}))
    assert newest() == f"“{job.title}”: runs on Opus (version not known yet), max"
    home.run()
    assert newest() == f"“{job.title}”: runs on Opus 5.5, max"


@pytest.mark.parametrize(
    ("message", "line"),
    [
        (
            "Do this one with Sonnet, high effort.",
            "“{title}” runs on Opus 5.5 (it answers for Sonnet 5.5), high now.",
        ),
        (
            "Mach den Job bitte mit Sonnet und hohem Aufwand.",
            "„{title}“ läuft ab jetzt mit Opus 5.5 (antwortet für Sonnet 5.5), high.",
        ),
    ],
)
def test_the_line_names_the_model_that_answers(nele, tmp_path, monkeypatch, message, line):  # noqa: F811
    monkeypatch.setattr(UserChatService, "names_kept", property(lambda _: tmp_path))
    remember(tmp_path, "claude-sonnet-5-5")
    note_answer(tmp_path, "claude-code", "claude-sonnet-5-5", "claude-opus-5-5")
    saves(nele, model="opus", effort="max")
    assert said(nele, message, model="sonnet", effort="high")[1] == line.format(title=nele.job().title)
    assert chosen(nele) == ("claude-sonnet-5-5", "high")  # what was asked for stays the choice


@pytest.mark.parametrize(
    "told",
    [
        ("Use Sonnet for this one.", "“{title}” runs on Sonnet 5.5, high now."),
        ("Mach den Job bitte mit Sonnet.", "„{title}“ läuft ab jetzt mit Sonnet 5.5, high."),
    ],
)
@pytest.mark.parametrize("before", [{"effort": "high"}, {"thinking": "thorough"}])
def test_a_model_alone_keeps_the_effort_and_the_line_names_all(nele, tmp_path, monkeypatch, before, told):  # noqa: F811
    message, line = told
    monkeypatch.setattr(UserChatService, "names_kept", property(lambda _: tmp_path))
    remember(tmp_path, "claude-sonnet-5-5")
    saves(nele, **before) if "effort" in before else nele.says("turn-page", **before)
    assert said(nele, message, model="sonnet")[1] == line.format(title=nele.job().title)
    assert chosen(nele) == ("claude-sonnet-5-5", "high")


@pytest.mark.parametrize(
    ("message", "line"),
    [
        ("Think harder in this one, high effort.", "“{title}” runs on Haiku 5.5, high now."),
        ("Mach den Job bitte mit hohem Aufwand.", "„{title}“ läuft ab jetzt mit Haiku 5.5, high."),
    ],
)
def test_an_effort_alone_names_the_model_too(nele, tmp_path, monkeypatch, message, line):  # noqa: F811
    monkeypatch.setattr(UserChatService, "names_kept", property(lambda _: tmp_path))
    remember(tmp_path, "claude-haiku-5-5")
    assert said(nele, message, effort="high")[1] == line.format(title=nele.job().title)


def test_an_effort_the_new_model_lacks_gives_way_and_the_line_says_what_it_is(nele, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setattr(UserChatService, "names_kept", property(lambda _: tmp_path))
    remember(tmp_path, "claude-haiku-5-5")
    offers = [
        ModelOffer(id=each, title=each.title(), efforts=efforts, thinking="adaptive")
        for each, efforts in (("haiku", ["low"]), ("sonnet", ["low", "medium", "high"]))
    ]
    monkeypatch.setattr("heinzel.modules.heinzel._job_choice.claude_job_offers", lambda *_: offers)
    saves(nele, model="sonnet", effort="high")
    line = said(nele, "Haiku is enough for this one.", model="haiku")[1]
    assert line == f"“{nele.job().title}” runs on Haiku 5.5, low now."


@pytest.mark.parametrize(
    ("language", "why"), [("", "Sonnet 5.5 is not offered any more"), ("German", "Sonnet 5.5 gibt es nicht mehr")]
)
def test_the_line_names_what_stands_in_for_a_choice_that_came_back(home, language, why):
    job = home.job(runs_on=SONNET)
    remember(home.state, "claude-sonnet-5-6")
    note_gone(home.state, "claude-code", "claude-sonnet-5-5")
    with home.user.local("cli"):
        on = RunsOn(home.chat, home.crud, home.session, Access()).as_it_runs(job, language).runs_on
    assert (on.title, on.effort) == (f"Sonnet 5.6 ({why})", "medium")


@pytest.mark.parametrize(("name", "whose"), [("Helga", "The job of Helga runs"), ("de", "Der Job von Helga läuft")])
def test_a_title_this_chat_may_not_hear_is_not_said(nele, monkeypatch, name, whose):  # noqa: F811
    saves(nele, model="opus")
    with nele.user.local("cli"):
        crew = Everybody(JobJournal(nele.crud), nele.session, kernel=nele.kernel)
        now = crew.stand(nele.session)
        hidden = frozenset({(nele.job().job_id, "title"), (nele.job().job_id, "task")})
        monkeypatch.setattr("heinzel.modules.heinzel._job_runs_on.withheld", lambda *_: hidden)
        [before] = now.jobs.values()
        before = replace(before, job=before.job.model_copy(update={"runs_on": None}))
        both = titles_heard(nele.crud, nele.session, replace(now, jobs={before.job.job_id: before}), now)
    [line] = lines(*both, "German" if name == "de" else "")
    assert line.startswith(whose)
    assert before.job.title not in line


def test_a_job_that_is_paused_before_it_can_begin_again_is_not_said_to_have(home, monkeypatch):
    home.job(runs_on=SONNET)
    home.claude.has(sonnet="claude-sonnet-5-6")

    def paused(*_):
        msg = "paused"
        raise HeinzelError(msg)

    monkeypatch.setattr(JobRuns, "_begin_again", paused)
    assert home.run().outcome == "skipped"
    assert home.said == ["Sonnet 5.5 is not there any more, so this run did nothing; the next model takes over."]


def test_an_effort_alone_keeps_the_version_that_is_asked_for(home):
    job = home.job(runs_on=SONNET)
    home.claude.has(**{"claude-sonnet-5-5": "claude-opus-5-6"})
    home.run()
    with home.user.local("cli"):
        chosen = JobChoices(home.chat, home.crud, home.session, Access(), job).with_effort(job, "high")
    assert (chosen.model, chosen.effort) == ("claude-sonnet-5-5", "high")


def test_a_job_nobody_chose_for_shows_what_answers_to_the_name(home):
    job = home.job()
    remember(home.state, "claude-haiku-5-6")
    first = home.run()
    assert (home.on(job).words.partition(",")[0], first.ran_on.title) == ("Haiku 5.5", "Haiku 5.5")
    assert "5.6" not in first.report + home.run().report


def test_a_job_comes_back_to_its_family_and_is_held_there(home):
    home.job(runs_on=JobModel(model="sonnet", effort="medium", access="claude-code", title="Sonnet"))
    home.claude.has(opus="claude-opus-5-5")
    assert home.run().ran_on.title == "Opus 5.5"
    (home.state / "models-gone.json").unlink()
    for each in ("claude-sonnet-5-5", "claude-sonnet-5-6"):
        home.claude.has(sonnet=each, older="claude-sonnet-5-5")
        assert home.run().ran_on.title == "Sonnet 5.5"


@pytest.mark.parametrize("access", ["acme", "claude-code"])
def test_the_exact_model_of_the_heinzel_goes_up_too(tmp_path, monkeypatch, access):
    monkeypatch.setattr(UserChatService, "names_kept", property(lambda _: tmp_path / "state"))
    there = [ModelOffer(id="claude-sonnet-5-6", level="medium"), ModelOffer(id="claude-haiku-5-6", level="low")]
    monkeypatch.setattr(Plugin, "models", lambda _: there)
    house = House(tmp_path) if access == "acme" else Home(tmp_path)
    if access == "claude-code":
        house.claude.has(sonnet="claude-sonnet-5-6")
    own = HeinzelIntelligence(provider=access, model="claude-sonnet-5-5")
    monkeypatch.setattr(type(house.crud), "intelligence", lambda *_: (own, 1))
    job = house.job()
    house.due()
    with house.user.local("cli"):
        run = house.last()
        on = RunsOn(house.chat, house.crud, house.session, Access()).of(job)
    line = f"Sonnet 5.5 is not offered any more, so it runs on {on.words.removesuffix(', no effort to choose')}."
    assert (run.outcome, run.ran_on.model, on.problem) == ("done", "claude-sonnet-5-6", None)
    assert on.words.startswith("claude-sonnet-5-6" if access == "acme" else "Sonnet 5.6")
    assert on.instead == line
    assert run.report.startswith(line)


def test_an_old_job_says_what_it_runs_on_and_when_that_changes(home):
    job = home.job()
    assert home.on(job).words == "Haiku (version not known yet), low"
    assert home.run().report == "All is well."
    home.claude.has(haiku="claude-haiku-5-6")
    run = home.run()
    assert (run.ran_on.title, home.claude.asked) == ("Haiku 5.6", ["haiku low", "haiku low"])
    assert run.report.startswith("This job ran on Haiku 5.5, low until now. From now on it runs on Haiku 5.6, low.")
    assert home.run().report == "All is well."


@pytest.mark.parametrize(
    ("thinking", "asked", "words"),
    [
        (None, "haiku low", "Haiku 5.5, low"),
        ("quick", "haiku low", "Haiku 5.5, low"),
        ("normal", "sonnet medium", "Sonnet 5.5, medium"),
        ("thorough", "opus high", "Opus 5.5, high"),
    ],
)
def test_a_job_nobody_chose_an_effort_for_has_the_one_of_its_level(home, thinking, asked, words):
    job = home.job(thinking=thinking)
    run = home.run()
    assert home.claude.asked == [asked]
    assert f"{run.ran_on.title}, {run.ran_on.effort}" == home.on(job).words == words


def test_a_talk_asks_for_the_effort_of_the_level(home):
    home.job()
    with home.user.local("cli"):
        _, level = home.chat.for_a_turn(home.session, None, talk=True)
    assert level.effort == "medium"


@pytest.fixture
def of_before(home, monkeypatch):
    """A run as an hz of before made it: without an effort, and without a record of what the job ran on."""

    def run() -> JobRun:
        with monkeypatch.context() as before:
            before.setattr(
                "heinzel.modules.heinzel._turn_access.LEVEL_EFFORT", dict.fromkeys(("low", "medium", "high"))
            )
            before.setattr("heinzel.modules.heinzel._job_choice.keep", lambda *_: None)
            return home.run()

    return run


@pytest.mark.parametrize(
    ("words", "line"),
    [
        ({}, "Until now no effort was set for this job. From now on it runs on Haiku 5.5, low."),
        (
            {"title": "Wetter", "task": "Sag mir, wie das Wetter heute wird."},
            "Bisher war für diesen Job kein Aufwand festgelegt. Ab jetzt läuft er mit Haiku 5.5, low.",
        ),
    ],
)
def test_an_older_job_says_once_that_it_has_an_effort_now(home, of_before, words, line):
    job = home.job(**words)
    assert of_before().report == "All is well."
    assert home.claude.asked == ["haiku None"]
    assert home.on(job).instead == "Until now no effort was set for this job. From now on it runs on Haiku 5.5, low."
    assert home.run().report.startswith(line)
    assert home.run().report == "All is well."
    assert home.on(job).instead == ""


def test_an_older_job_whose_last_runs_all_failed_still_says_it(home, of_before):
    home.job()
    of_before()
    home.claude.has(down=500)
    assert [home.run().outcome for _ in range(5)] == ["failed"] * 5
    home.claude.has(haiku="claude-haiku-5-5")
    assert home.run().report.startswith("Until now no effort was set for this job.")


def test_an_older_job_says_a_newer_version_and_the_effort_together(home, of_before):
    home.job()
    of_before()
    home.claude.has(haiku="claude-haiku-5-6")
    line = "This job ran on Haiku 5.5 until now. From now on it runs on Haiku 5.6, low."
    assert home.run().report.startswith(line)


def test_an_older_job_somebody_has_chosen_for_since_says_nothing(home, of_before):
    job = home.job()
    of_before()
    with home.user.local("web-session"):
        home.journal.save(home.session, job.model_copy(update={"thinking": "thorough"}))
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
    named = "Haiku 4.5, low"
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
    assert named_fully(None) == "a model its AI doesn't name"
    assert named_fully(ran_on("gpt-5.6-mini", "GPT 5.6 mini", None)) == "GPT 5.6 mini, no effort to choose"

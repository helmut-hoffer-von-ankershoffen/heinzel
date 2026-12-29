"""A Heinzel that makes a job judges what it runs on, and says so (ADR 0256)."""

import json

import pytest

from heinzel import HeinzelError
from heinzel.modules.heinzel._model_names import remember
from heinzel.modules.heinzel._model_versions import note_answer
from heinzel.modules.heinzel._user_chat import UserChatService
from tests.unit.modules.heinzel_change_test import helga  # noqa: F401
from tests.unit.modules.heinzel_crew_test import Crew
from tests.unit.modules.heinzel_talk_model_test import nele  # noqa: F401

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]

ANTON = {"name": "Anton", "role": "Says the time.", "title": "Time", "task": "Say the time.", "at": ["08:00"]}
SMALL = {"model": "Haiku", "version": "4.5", "effort": "low", "why_model": "It only says the time."}
WAKE = {"do": "add", "what": "greets you", "prompt": "Say good morning.", "at": ["08:00"], "tell": "every-time"}
MORE = {"job_is": "new", "title": "Diary", "task": "Sum up my day.", "at": ["21:00"]}


@pytest.fixture
def crew(nele, tmp_path, monkeypatch) -> Crew:  # noqa: F811
    monkeypatch.setattr(UserChatService, "names_kept", property(lambda _: tmp_path))
    monkeypatch.setattr("heinzel.modules.heinzel._job_runs.JobRuns.first", lambda *_: None)
    remember(tmp_path, "claude-haiku-4-5-20251001")
    remember(tmp_path, "claude-sonnet-5-6")
    made = Crew.__new__(Crew)
    made.helga, made.turn = nele, 0
    return made


def call(crew: Crew, tool: str, message: str = "Please make this.", **arguments):
    """The tool as the model calls it, with nothing filled in for the test."""
    chat = crew.tools(message)
    with crew.helga.user.local("cli"):
        return chat.raw(tool, arguments)


@pytest.mark.parametrize("missing", ["model", "version", "effort", "why_model"])
def test_none_of_the_three_can_be_forgotten(crew, missing):
    three = {name: value for name, value in SMALL.items() if name != missing}
    for tool, arguments in (
        ("heinzel_make", {"heinzels": [ANTON | three]}),
        ("heinzel_change", MORE | three),
        ("wake_me", WAKE | three),
    ):
        with pytest.raises(HeinzelError, match=rf"{missing} is missing\. There are: .*Haiku, version 4\.5"):
            call(crew, tool, **arguments)


def test_the_tools_ask_for_them_and_name_what_there_is(crew):
    tools = {each["name"]: each for each in crew.tools().schemas}
    one = tools["heinzel_make"]["schema"]["properties"]["heinzels"]["items"]
    assert {"model", "version", "effort", "why_model"} <= set(one["required"])
    assert "thinking" not in one["properties"]
    assert "Sonnet, version 5.6, effort low/medium" in one["properties"]["model"]["description"]
    assert "Opus, version newest" in one["properties"]["model"]["description"]
    for name in ("heinzel_change", "wake_me"):
        assert {"model", "version", "effort", "why_model"} <= set(tools[name]["schema"]["properties"])


def test_a_new_heinzel_runs_on_what_was_judged_and_the_answer_says_it(crew):
    said = call(crew, "heinzel_make", heinzels=[ANTON | SMALL])
    assert "It runs on Haiku 4.5, low: It only says the time." in said
    on = crew.named("Anton").job().runs_on
    assert (on.model, on.effort, on.title, on.why) == (
        "claude-haiku-4-5-20251001",
        "low",
        "Haiku 4.5",
        "It only says the time.",
    )


@pytest.mark.parametrize(
    ("wish", "line", "told"),
    [
        (
            "Please make this.",
            "It runs on Haiku 4.5, low: It only says the time.",
            "“greets you” runs on Haiku 4.5, low",
        ),
        (
            "Mach das bitte für mich.",
            "Der Job läuft mit Haiku 4.5, low: It only says the time.",
            "„greets you“ läuft mit Haiku 4.5, low",
        ),
    ],
)
def test_the_chat_itself_says_what_a_new_job_runs_on(crew, wish, line, told):
    for tool, arguments in (("heinzel_make", {"heinzels": [ANTON | SMALL]}), ("heinzel_change", MORE | SMALL)):
        chat = crew.tools(wish)
        with crew.helga.user.local("cli"):
            heard = chat.raw(tool, arguments)
        assert line in chat.answers()
        assert "Tell your person" not in heard
        assert "whole answer is the word" in heard
    chat = crew.tools(wish)
    with crew.helga.user.local("cli"):
        heard = chat.raw("wake_me", WAKE | SMALL)
    assert told in chat.answers("I greet you at 8.")
    assert "from hz, right above your answer: leave it out" in heard


NEWEST = {"model": "Opus", "version": "newest", "effort": "high", "why_model": "A mistake is dear."}


@pytest.mark.parametrize(
    ("wish", "it", "wakes"),
    [
        (
            "Please make this.",
            "It runs on Opus (version not known yet), high: A mistake is dear.",
            "“greets you” runs on Opus (version not known yet), high: A mistake is dear.",
        ),
        (
            "Mach das bitte für mich.",
            "Der Job läuft mit Opus (Version noch nicht bekannt), high: A mistake is dear.",
            "„greets you“ läuft mit Opus (Version noch nicht bekannt), high: A mistake is dear.",
        ),
    ],
)
@pytest.mark.parametrize("tool", ["heinzel_make", "heinzel_change", "wake_me"])
def test_the_chat_says_that_the_version_is_not_known_yet(crew, tool, wish, it, wakes):
    arguments = {
        "heinzel_make": {"heinzels": [ANTON | NEWEST]},
        "heinzel_change": MORE | NEWEST,
        "wake_me": WAKE | NEWEST,
    }
    chat = crew.tools(wish)
    with crew.helga.user.local("cli"):
        chat.raw(tool, arguments[tool])
    assert (wakes if tool == "wake_me" else it) in chat.answers("I greet you at 8.")


@pytest.mark.parametrize("tool", ["heinzel_make", "heinzel_change", "wake_me"])
def test_the_chat_names_the_model_that_answers_for_a_new_job(crew, tmp_path, tool):
    note_answer(tmp_path, "claude-code", "claude-sonnet-5-6", "claude-opus-5-5")
    sonnet = SMALL | {"model": "Sonnet", "version": "5.6", "effort": "medium"}
    arguments = {
        "heinzel_make": {"heinzels": [ANTON | sonnet]},
        "heinzel_change": MORE | sonnet,
        "wake_me": WAKE | sonnet,
    }
    chat = crew.tools("Please make this.")
    with crew.helga.user.local("cli"):
        heard = chat.raw(tool, arguments[tool])
    assert "runs on Opus 5.5 (it answers for Sonnet 5.6), medium" in chat.answers("I greet you at 8.")
    assert tool != "wake_me" or "It runs on Opus 5.5 (it answers for Sonnet 5.6), medium:" in heard


def test_a_new_job_of_its_own_too(crew):
    said = call(crew, "heinzel_change", **MORE, **SMALL | {"model": "sonnet", "version": "5.6", "effort": "medium"})
    assert "It runs on Sonnet 5.6, medium" in said
    [new] = [each.job for each in crew.helga("jobs").jobs if each.job.title == "Diary"]
    assert (new.runs_on.title, new.runs_on.effort) == ("Sonnet 5.6", "medium")


def test_its_own_schedule_too_and_an_older_hz_still_reads_it(crew):
    said = call(crew, "wake_me", **WAKE, **SMALL)
    assert "It runs on Haiku 4.5, low" in said
    [entry] = [each for each in crew.helga("own-schedule").entries if not each.standing]
    assert entry.runs_on.words == "Haiku 4.5, low"
    crud = crew.helga.crud
    with crew.helga.user.local("cli"):
        [saved] = [e for e in crud.repository.control_read(crew.helga.session).events if e.kind == "own.saved"]
        assert "runs_on" not in crud.read_body(crew.helga.session, saved)  # it stands beside the text
    other = SMALL | {"model": "Sonnet", "version": "5.6", "effort": "medium"}
    call(crew, "wake_me", do="change", entry=entry.entry_id, **other)
    [entry] = [each for each in crew.helga("own-schedule").entries if not each.standing]
    assert entry.runs_on.words == "Sonnet 5.6, medium"


@pytest.mark.parametrize(
    ("wrong", "why"),
    [
        ({"version": "9.9"}, r"is there, but not in version 9\.9.*Haiku, version 4\.5"),
        ({"model": "Osprey"}, "no model Osprey.*Sonnet, version 5.6"),
        ({"effort": "none"}, "doesn't think at"),
    ],
)
def test_what_is_not_there_is_refused_with_what_is(crew, wrong, why):
    with pytest.raises(HeinzelError, match=why):
        call(crew, "heinzel_make", heinzels=[ANTON | SMALL | wrong])


def test_the_persons_own_word_wins(crew):
    chat = crew.tools("Make Anton, who says the time at 8. Use Opus for it.")
    with crew.helga.user.local("cli"):
        with pytest.raises(HeinzelError, match="Your person named Opus, and that wins"):
            chat.raw("heinzel_make", {"heinzels": [ANTON | SMALL]})
        chat.raw("heinzel_make", {"heinzels": [ANTON | SMALL | {"model": "Opus", "version": "newest"}]})
    assert crew.named("Anton").job().runs_on.model == "opus"


def test_the_dearest_takes_the_persons_word_and_a_press(crew):
    dear = {"model": "Fable", "version": "newest", "effort": "high", "why_model": "A mistake is dear."}
    for arguments in (dear, SMALL | {"effort": "max"}):
        with pytest.raises(HeinzelError, match="Only your person chooses"):
            call(crew, "heinzel_make", heinzels=[ANTON | arguments])
    call(crew, "heinzel_make", "Make Anton, with Fable.", heinzels=[ANTON | dear])
    [ask] = crew.helga("jobs").asks
    assert ask.heinzel.jobs[0].runs_on.title == "Fable"
    call(crew, "wake_me", "Greet me at 8, with Fable.", **WAKE | dear)
    assert [each.wake.runs_on for each in crew.helga("jobs").asks if each.wake] == [
        "Fable (version not known yet), high"
    ]
    assert not [each for each in crew.helga("own-schedule").entries if not each.standing]


def test_a_job_that_is_there_has_a_tool_of_its_own_for_it(crew):
    with pytest.raises(HeinzelError, match="job_model"):
        call(crew, "heinzel_change", task="Say it louder.", **SMALL)


def test_the_heinzel_reads_what_its_jobs_run_on(crew):
    call(crew, "heinzel_make", heinzels=[ANTON | SMALL])
    said = json.loads(call(crew, "heinzel_read", name="Anton"))
    assert said["jobs"][0]["runs_on"] == "Haiku 4.5, low"

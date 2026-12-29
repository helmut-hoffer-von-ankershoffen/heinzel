"""How hard a Heinzel thinks in a run: what the person said for the job or the Heinzel, else what the job needs."""

import json

import pytest

from heinzel import HeinzelError
from heinzel.modules.heinzel._job_models import HeinzelJob, JobWhen
from heinzel.modules.heinzel._job_render import _job_lines
from heinzel.modules.heinzel._job_tools import JobTools
from heinzel.modules.heinzel._job_turn import JobTurn
from tests.unit.modules.heinzel_job_runs_test import CLOCK, House, chat
from tests.unit.modules.user_chat_test import FixtureConfig, fake_claude

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]

READS = frozenset({"calendar"})


@pytest.mark.parametrize(
    ("said", "own", "reads", "level"),
    [
        (None, "auto", frozenset(), "low"),  # the time
        (None, "auto", READS, "medium"),  # a morning brief
        (None, "high", frozenset(), "high"),  # the person set the Heinzel itself
        ("quick", "high", READS, "low"),  # and what they said for the job counts more
        ("normal", "low", READS, "medium"),
        ("thorough", "auto", frozenset(), "high"),
    ],
)
def test_the_job_counts_then_the_heinzel_then_what_the_job_needs(said, own, reads, level):
    assert JobTurn("Do it.", None, reads, thinking=said).level(own) == level


def asked_model(directory) -> str:
    return json.loads((directory / "prompt-input").read_text())["model"]


@pytest.mark.parametrize(("said", "model"), [(None, "haiku"), ("thorough", "opus")])
def test_claude_code_runs_the_job_on_that_model_and_the_chat_on_its_own(tmp_path, said, model):
    house = House(tmp_path, config=FixtureConfig(fake_claude(tmp_path, tool="job_list", arguments={})))
    house.job(thinking=said)
    house.due()
    with house.user.local("cli"):
        assert house.last().outcome == "done"
    assert asked_model(tmp_path) == model
    with house.user.local("cli"):
        chat(house)
    assert asked_model(tmp_path) == "sonnet"


def test_a_person_says_it_in_a_sentence(tmp_path):
    house = House(tmp_path)
    with house.user.local("cli"):
        house.job()
        tools = JobTools(house.crud, house.session, None)
        tools.dispatch("job_change", {"thinking": "thorough"})
        assert house.journal.standing(house.session).jobs[0].job.thinking == "thorough"
        assert tools.with_changes("Done.") == "“Look after my blog” thinks thoroughly now."
        tools.dispatch("job_change", {"task": "Say hello."})  # another change leaves it
        assert house.journal.standing(house.session).jobs[0].job.thinking == "thorough"
        tools.dispatch("job_change", {"thinking": "auto"})  # "decide yourself again"
        assert house.journal.standing(house.session).jobs[0].job.thinking is None
        tools.dispatch("heinzel_propose", CLOCK | {"thinking": "quick"})
        [ask] = house.journal.standing(house.session).asks
        assert ask.heinzel.jobs[0].thinking == "quick"
        with pytest.raises(HeinzelError, match="thinking"):
            tools.dispatch("job_change", {"thinking": "opus"})


def test_the_terminal_names_it_only_when_somebody_chose_it():
    job = HeinzelJob(job_id="blog", title="Blog", task="Look.", when=JobWhen(times=["08:00"]))
    assert not [line for line in _job_lines(job) if "Thinks" in line]
    assert "  Thinks: thoroughly" in _job_lines(job.model_copy(update={"thinking": "thorough"}))

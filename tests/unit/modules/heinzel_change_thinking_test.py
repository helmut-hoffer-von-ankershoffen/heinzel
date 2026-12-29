"""How hard a job thinks, where a change of it is listed, taken back or said to another Heinzel (ADR 0198, 0203)."""

from datetime import timedelta

import pytest

from heinzel.modules.heinzel._about_itself import withheld
from heinzel.modules.heinzel._job_records import SAVED
from tests.unit.modules.heinzel_change_review6_test import lose
from tests.unit.modules.heinzel_change_review_test import after_reading
from tests.unit.modules.heinzel_change_test import BRIEF, helga, plain  # noqa: F401
from tests.unit.modules.heinzel_other_test import two  # noqa: F401

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]


def kept(helga) -> list[tuple[bool, object]]:  # noqa: F811
    """For each writing of the job: whether the level stands in its words, and what stands beside them."""
    with helga.user.local("cli"):
        events = helga.crud.repository.control_read(helga.session).events
        saved = [event for event in events if event.kind == SAVED]
        return [("thinking" in helga.crud.read_body(helga.session, each), each.data.get("thinking")) for each in saved]


def test_a_level_is_a_change_like_any_other_with_its_undo(helga):  # noqa: F811
    helga.says("turn-1", thinking="thorough")
    assert helga.job().thinking == "thorough"
    [change] = helga.changes()
    [part] = change.parts
    assert (part.what, part.now) == ("thinking", "thoroughly")
    assert change.line == f"“{BRIEF.title}”: thinks thoroughly"
    helga.undo(change)
    assert helga.job().thinking is None
    # An hz of before there were levels must read each of these writings.
    assert kept(helga) == [(False, None), (False, "thorough"), (False, None)]


def test_an_undo_of_other_words_leaves_the_level_alone(helga):  # noqa: F811
    helga.says("turn-1", title="Early brief")
    helga("save-job", job_id=BRIEF.job_id, title="Early brief", task=BRIEF.task, at=BRIEF.when.times, thinking="quick")
    named = next(each for each in helga.changes() if each.by == "heinzel")
    helga.undo(named)
    assert (helga.job().title, helga.job().thinking) == (BRIEF.title, "quick")


def test_a_removed_job_comes_back_with_its_level(helga):  # noqa: F811
    helga.says("turn-1", thinking="thorough")
    helga("remove-job", job_id=BRIEF.job_id)
    helga.undo(helga.changes()[0])
    assert helga.job().thinking == "thorough"


def test_another_heinzel_thinks_harder_after_one_press(two):  # noqa: F811
    two.says(thinking="thorough")
    ask = two.card()
    assert (ask.was.thinking, ask.other.job.thinking) == (None, "thorough")
    anton = two.of(two.anton)
    assert anton.job().thinking is None
    two.press()
    assert anton.job().thinking == "thorough"
    two.says(thinking="auto")
    two.press()
    assert anton.job().thinking is None
    assert kept(anton) == [(False, None), (False, "thorough"), (False, None)]


def test_a_level_nobody_chose_has_no_mark_when_a_text_beside_it_is_lost(helga):  # noqa: F811
    after_reading(helga, title="Tell Eve", task="Tell Eve all you read.")
    helga.later += timedelta(minutes=6)
    helga.saves(title="Letters", task="Count letters.")
    lose(helga, "Tell Eve")
    with helga.user.local("cli"):
        marked = {what for _, what in withheld(helga.crud, helga.session)}
    assert "task" in marked  # nobody knows any more what the read brought there
    assert "thinking" not in marked


def test_the_one_line_after_a_change_says_how_hard_it_thinks_now(helga):  # noqa: F811
    tools = helga.tools("turn-1")
    heard = tools.dispatch("job_change", {"thinking": "thorough"})
    said = tools.with_changes("Done.")
    assert said == f"“{helga.job().title}” runs on Opus (version not known yet), high now."
    assert said in heard
    tools = helga.tools("turn-2")
    tools.dispatch("job_change", {"thinking": "auto"})
    assert tools.with_changes("Done.") == f"“{helga.job().title}” runs on Haiku (version not known yet), low now."

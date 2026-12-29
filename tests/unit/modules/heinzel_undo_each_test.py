"""Each Undo takes back its own change and no other, for every kind of thing (ADR 0194, 0220). Everything is made up."""

from collections.abc import Callable
from typing import Any, get_args
from uuid import uuid4

import pytest

from heinzel.modules.heinzel._artifact_journal import ArtifactJournal
from heinzel.modules.heinzel._change_models import Author, What
from heinzel.modules.heinzel._job_journal import JobJournal
from heinzel.modules.heinzel._job_model import JobModel
from heinzel.modules.heinzel._job_render import render_changes
from heinzel.modules.heinzel._native_models import Native
from heinzel.modules.heinzel._note_profile import Profiles
from heinzel.modules.heinzel._older_in_memory import profile_of
from heinzel.modules.heinzel._talk_model import CHOSEN, Wanted, choose_for_talk
from tests.unit.modules.heinzel_change_test import helga, plain  # noqa: F401
from tests.unit.modules.heinzel_crew_test import WATER, Crew, crew  # noqa: F401

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]

type Does = Callable[[Crew], object]


def wish(**said) -> Does:
    """What the person asks for in her chat."""
    return lambda crew: crew.tools("Please.")("heinzel_change", **said)  # noqa: F811


def widget(**said) -> Does:
    return lambda crew: crew.tools("Please.")("widget", **{"do": "change", **said})  # noqa: F811


def talk(**chosen) -> Does:
    def choose(crew: Crew) -> None:  # noqa: F811
        with crew.helga.user.local("cli"):
            choose_for_talk(crew.helga.crud, crew.helga.session, Wanted(**chosen), uuid4().hex)

    return choose


def beside(**said) -> Does:
    """What of a widget the tool of a chat has no word for."""

    def change(crew: Crew) -> None:  # noqa: F811
        with crew.helga.user.local("cli"):
            journal = ArtifactJournal(crew.helga.crud)
            [kept] = journal.kept(crew.helga.session)
            journal.change(crew.helga.session, kept.artifact.artifact_id, lambda now: now.model_copy(update=said))

    return change


def job(**said) -> Does:
    """What of a job stands in no wish of this chat; each in a turn of its own, for those of one turn are one change."""

    def change(crew: Crew) -> None:  # noqa: F811
        with crew.helga.user.local("cli"):
            journal = JobJournal(crew.helga.crud)
            [its] = journal.standing(crew.helga.session).jobs
            journal.save(crew.helga.session, its.job.model_copy(update=said), Author("heinzel", turn=uuid4().hex))

    return change


EACH: dict[What, Does] = {
    "role": wish(role="Looks after the garden."),
    "look": wish(look={"hat": "blue"}),
    "tags": wish(tags=["garden", "tea"]),
    "title": wish(title="First look"),
    "name": wish(new_name="Hedda"),
    "when": wish(at=["06:15"]),
    "called": widget(title="Dice"),
    "thinking": wish(thinking="thorough"),
    "tell": wish(tell="never"),
    "native": beside(native=Native(ticks=True)),
    "skill": wish(skill="water-the-plants"),
    "size": widget(size="medium"),
    "task": wish(task="Say what grows."),
    "model": talk(model="haiku"),
    "today": wish(today=False),
    "shows": widget(**{"from": 1, "to": 6}),
    "state": wish(state="pause"),
    "order": beside(order=3.0),
    "effort": talk(effort="high"),
    "every": beside(every=600),
    "place": widget(place="both"),
    "with_sound": job(with_sound=True),
    "runs_on": job(runs_on=JobModel(effort="high")),
}
ELSEWHERE = {"reach", "where", "setup"}
"""What of a named place can be another one, which is no Heinzel's, and what counts only by a yes on a card."""


def stands(crew: Crew) -> dict[str, Any]:  # noqa: F811
    """Everything of Helga that a change can be about, as it is kept."""
    helga = crew.helga  # noqa: F811
    with helga.user.local("cli"):
        page, profile = Profiles(helga.kernel).of(helga.session), profile_of(helga.crud, helga.session)
        [kept] = ArtifactJournal(helga.crud).kept(helga.session)
        events = helga.crud.repository.control_read(helga.session).events
    chose = next((each.data for each in reversed(events) if each.kind == CHOSEN), {})
    jobs = helga("jobs")
    return {
        "role": jobs.role,
        "name": profile.name,
        "look": profile.appearance,
        "tags": page.tags if page is not None else [],
        "job": jobs.jobs[0].job,
        "state": jobs.jobs[0].state,
        "talk": (chose.get("model"), chose.get("effort")),
        "widget": kept.artifact,
    }


def newest(crew: Crew) -> Any:  # noqa: F811
    return crew.helga.changes()[0]


def test_every_kind_of_thing_is_in_the_table_and_has_its_word_in_a_terminal(crew):  # noqa: F811
    assert set(EACH) | ELSEWHERE == set(get_args(What))
    crew.tools("Please.")("widget", do="make", title="Number", shows="random-number")
    for does in EACH.values():
        does(crew)
    said = plain(render_changes(crew.helga("changes")))
    assert "Tags: garden, tea" in said
    assert "Goes by the skill: water-the-plants" in said


OTHERS = [*EACH]


@pytest.mark.parametrize("what", OTHERS)
def test_undo_under_one_change_leaves_the_next_one_as_it_is(crew, what):  # noqa: F811
    """Change A, change B, press Undo under A: A is as it was before, and B still counts."""
    crew.tools("Please.")("widget", do="make", title="Number", shows="random-number")
    other = OTHERS[(OTHERS.index(what) + 1) % len(OTHERS)]
    EACH[other](crew)
    b_alone = stands(crew)
    crew.helga.undo(newest(crew))
    before = stands(crew)

    EACH[what](crew)
    a = newest(crew)
    assert [part.what for part in a.parts] == [what]
    EACH[other](crew)
    b = newest(crew)
    assert (a.change_id != b.change_id, b.parts[0].what) == (True, other)
    [under_a] = [each for each in crew.helga.changes() if each.change_id == a.change_id]
    crew.helga.undo(under_a)
    assert stands(crew) == b_alone
    [still] = [each for each in crew.helga.changes() if each.change_id == b.change_id]
    assert (still.undone, still.undo is not None) == (False, True)
    crew.helga.undo(still)
    assert stands(crew) == before


@pytest.mark.parametrize("born", [True, False])
@pytest.mark.parametrize("way", ["button", "words"])
@pytest.mark.parametrize(("what", "value"), [("skill", "water-the-plants"), ("thinking", "thorough")])
def test_a_first_skill_or_level_of_a_job_is_taken_back_and_comes_back(crew, what, value, way, born):  # noqa: F811
    """`born`: the job came with the Heinzel; else it was given one later, and that is a change, too."""
    title = "Morning brief"
    if not born:
        crew.tools("And water.")(
            "heinzel_change", job_is="new", **{k: v for k, v in WATER.items() if k not in {"name", "role"}}
        )
        title = "Water"

    def has() -> Any:
        [job] = [each.job for each in crew.helga("jobs").jobs if each.job.title == title]
        return getattr(job, what)

    crew.tools("Do it so.")("heinzel_change", job=title, **{what: value})
    assert has() == value
    if way == "button":
        change = newest(crew)
        assert change.undo is not None, change.no_undo
        crew.helga.undo(change)
    else:
        assert crew.tools("No, take that back.")("heinzel_change", undo="last").startswith("Done")
    assert has() is None
    crew.helga.undo(newest(crew))  # and there again
    assert has() == value

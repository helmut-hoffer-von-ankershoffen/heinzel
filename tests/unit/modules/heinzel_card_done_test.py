"""What came of a card stands in hz's records, so every window says the same of it, and never what is over by now.

Everything in here is made up.
"""

import pytest

from heinzel.modules.heinzel import _card_done
from heinzel.modules.heinzel._access_words import access_words
from heinzel.modules.heinzel._heinzel_delete import HeinzelDeletion
from heinzel.modules.heinzel._job_day import DayAsk
from heinzel.modules.heinzel._job_limit import ask_day
from heinzel.modules.heinzel._job_models import Access, MayFolder, MayRead
from heinzel.modules.heinzel._job_place_models import MayTools
from heinzel.modules.heinzel._model_names import RanOn
from heinzel.modules.heinzel._own_ask import ask_for_wake
from heinzel.modules.heinzel._own_models import OwnEntry, OwnWhen
from heinzel.modules.heinzel._talk_ask import ask_for_talk
from heinzel.modules.heinzel._talk_model import Wanted
from tests.unit.modules.heinzel_change_test import CALENDAR, helga  # noqa: F401
from tests.unit.modules.heinzel_crew_card_test import press
from tests.unit.modules.heinzel_crew_test import WATER, crew  # noqa: F401
from tests.unit.modules.heinzel_undo_button_test import pressed, says

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]


def done(crew):  # noqa: F811
    """The newest result in Helga's chat, as every window reads it."""
    return crew.helga("jobs").done[-1]


def told(crew):  # noqa: F811
    one = done(crew)
    return one.did, one.says, one.stands


def wears(crew, name="", **look):  # noqa: F811
    crew.tools("", stranger=True)("heinzel_change", name=name, look=look)
    return press(crew)


def another(crew, **look):  # noqa: F811
    crew.tools()("heinzel_change", look=look)


# A look on a card -----------------------------------------------------------------------------------------------------


def test_the_answer_that_takes_the_card_away_brings_its_result(crew):  # noqa: F811
    crew.tools("", stranger=True)("heinzel_change", look={"hat": "blue"})
    [ask] = crew.helga("jobs").asks
    assert crew.helga("jobs").done == []
    after = crew.helga("answer-ask", ask_id=ask.ask_id, digest=ask.digest, yes=True)
    [one] = after.done
    assert (one.ask_id, one.kind, one.about, one.yes) == (ask.ask_id, "card", "other", True)
    assert (one.did, one.says, one.stands) == ("changed", "a blue hat", "so")
    assert (one.name, one.look.hat) == ("Helga", "blue")
    [change] = one.changes
    assert change.undo is not None
    assert crew.helga("jobs").done == after.done


def test_after_its_undo_it_says_what_is_so_again(crew):  # noqa: F811
    another(crew, hat="purple")
    wears(crew, hat="blue")
    crew.helga.undo(done(crew).changes[0])
    assert told(crew) == ("changed", "a purple hat", "undone")
    assert done(crew).look.hat == "purple"


def test_an_undo_that_was_taken_back_leaves_it_as_it_was_pressed(crew):  # noqa: F811
    wears(crew, hat="blue")
    crew.helga.undo(done(crew).changes[0])
    [undo] = [each for each in crew.helga.changes() if each.undoes]
    crew.helga.undo(undo)
    assert told(crew) == ("changed", "a blue hat", "so")


def test_another_hat_since_is_said_and_another_shirt_is_no_hat(crew):  # noqa: F811
    wears(crew, hat="blue")
    another(crew, shirt="green")
    assert told(crew) == ("changed", "a blue hat", "so")
    another(crew, hat="red")
    assert told(crew) == ("changed", "a blue hat", "changed")


def test_undone_and_then_changed_again_is_neither(crew):  # noqa: F811
    """ "Undone: a purple hat again" would stand beside a green one."""
    another(crew, hat="purple")
    wears(crew, hat="blue")
    crew.helga.undo(done(crew).changes[0])
    another(crew, hat="green")
    assert told(crew) == ("changed", "a blue hat", "changed")


def test_of_two_changes_on_one_card_the_one_that_is_left_is_said(crew):  # noqa: F811
    crew.tools("", stranger=True)("heinzel_change", name="Anton", look={"hat": "teal"}, role="Be short.")
    press(crew)
    assert told(crew) == ("changed", "there for: Be short; a teal hat", "so")
    role = next(each for each in done(crew).changes if each.parts[0].what == "role")
    crew.of(crew.anton).undo(role)
    assert told(crew) == ("changed", "a teal hat", "so")
    assert done(crew).name == "Anton"


def test_a_no_changed_nothing_and_says_whom_it_was_about(crew):  # noqa: F811
    crew.tools("", stranger=True)("heinzel_change", name="Anton", look={"hat": "teal"})
    press(crew, yes=False)
    one = done(crew)
    assert (one.yes, one.did, one.says, one.stands, one.name) == (False, "nothing", "", "so", "Anton")


def test_who_was_renamed_or_retired_since_is_said_as_it_is_today(crew):  # noqa: F811
    wears(crew, name="Anton", hat="teal")
    crew.tools()("heinzel_change", name="Anton", new_name="Bert", look={"shirt": "blue"})
    one = done(crew)
    assert (one.name, one.look.shirt, one.stands) == ("Bert", "blue", "so")
    crew.tools()("heinzel_change", name="Bert", state="retire")
    assert done(crew).stands == "gone"


def deletes(crew, session):  # noqa: F811
    with crew.helga.user.local("web-session"):
        crew.helga.kernel.resolve(HeinzelDeletion).delete(session)


def test_one_that_was_deleted_for_good_is_said_to_be_so(crew):  # noqa: F811
    crew.tools("", stranger=True)("heinzel_change", name="Anton", look={"hat": "teal"})
    press(crew)
    deletes(crew, crew.anton)
    one = done(crew)
    assert (one.name, one.did, one.stands) == ("Anton", "changed", "deleted")


def test_one_that_was_sent_away_and_then_deleted_is_not_back(crew):  # noqa: F811
    crew.tools("", stranger=True)("heinzel_change", name="Anton", state="retire")
    press(crew)
    deletes(crew, crew.anton)
    one = done(crew)
    assert (one.name, one.did, one.stands) == ("Anton", "retired", "deleted")


def test_a_new_one_that_was_deleted_keeps_the_name_it_was_asked_with(crew):  # noqa: F811
    crew.tools(stranger=True)("heinzel_make", heinzels=[WATER])
    press(crew)
    deletes(crew, crew.named("Pia").session)
    one = done(crew)
    assert (one.name, one.did, one.stands) == ("Pia", "made", "deleted")


def test_an_open_question_about_a_deleted_one_says_that_it_was_deleted(crew):  # noqa: F811
    crew.tools("", stranger=True)("heinzel_change", name="Anton", look={"hat": "teal"})
    crew.tools("", stranger=True)("heinzel_change", name="Anton", state="pause")
    deletes(crew, crew.anton)
    problems = {ask.problem for ask in crew.helga("jobs").asks}
    assert problems == {"Anton was deleted, so nothing would change."}


# Every other card -----------------------------------------------------------------------------------------------------


def test_a_new_heinzel_that_was_retired_since_is_gone(crew):  # noqa: F811
    crew.tools(stranger=True)("heinzel_make", heinzels=[WATER])
    press(crew)
    one = done(crew)
    assert (one.about, one.did, one.name, one.stands) == ("heinzel", "made", "Pia", "so")
    crew.named("Pia")("retire", request_id="r1")
    assert done(crew).stands == "gone"


def test_who_was_sent_away_by_a_card_and_came_back_is_undone(crew):  # noqa: F811
    crew.tools("", stranger=True)("heinzel_change", name="Anton", state="retire")
    press(crew)
    assert (done(crew).did, done(crew).stands) == ("retired", "so")
    crew.of(crew.anton)("restore", request_id="back")
    assert (done(crew).did, done(crew).stands) == ("retired", "undone")


def test_its_own_job_role_and_what_it_may_use(crew):  # noqa: F811
    helga = crew.helga  # noqa: F811
    helga.tools("turn-job", stranger=True).dispatch("job_change", {"at": ["09:00"]})
    press(crew)
    assert told(crew) == ("changed", "“Morning brief”: runs every day at 09:00", "so")
    helga.saves(task="Another thing.")
    assert done(crew).stands == "so"
    helga.saves(when={"times": ["10:00"]})
    assert done(crew).stands == "changed"
    helga.asks_role("Be funny.")
    press(crew)
    assert told(crew) == ("changed", "there for: Be funny", "so")
    helga("ask-access", access=CALENDAR)
    press(crew)
    assert (done(crew).about, done(crew).turn_id, done(crew).stands) == ("access", None, "so")
    helga("take-access")
    assert done(crew).stands == "changed"


GIT = MayTools(place="plugin:git", name="Git", looks=["commits"])


@pytest.mark.parametrize(
    ("may", "says"),
    [
        ([MayRead(data="calendar")], "in its jobs it may read your calendars"),
        ([MayRead(data="mail")], "in its jobs it may read your mail"),
        (
            [MayRead(data="mail", answers=True)],
            "in its jobs it may read your mail and write answers that wait for your yes",
        ),
        ([MayRead(data="work-items")], "in its jobs it may read your issues"),
        ([MayRead(data="documents")], "in its jobs it may read your documents"),
        ([MayRead(data="messages")], "in its jobs it may read your chat messages"),
        ([MayFolder(folder="/work/peas")], "in its jobs it may work in /work/peas with your rights"),
        ([GIT], "in its jobs it may look things up in Git"),
        (
            [GIT.model_copy(update={"changes": True})],
            "in its jobs it may look things up in Git and prepare changes there that wait for your yes",
        ),
        (
            [MayRead(data="mail"), MayRead(data="calendar"), GIT],
            "in its jobs it may read your mail, read your calendars and look things up in Git",
        ),
        ([], "in its jobs it uses nothing of yours"),
    ],
)
def test_each_kind_of_access_has_its_words(may, says):
    assert access_words(Access(may=may)) == says


def test_a_yes_to_more_access_says_what_was_allowed(crew):  # noqa: F811
    crew.helga("ask-access", access=CALENDAR)
    press(crew)
    assert told(crew) == ("changed", "in its jobs it may read your calendars", "so")


# Where it stands ------------------------------------------------------------------------------------------------------


def test_it_stands_under_the_answer_in_which_it_was_asked(crew):  # noqa: F811
    crud, session = crew.helga.crud, crew.helga.session
    with crew.helga.user.local("cli"), crud.repository.control_writer(session) as writer:
        writer.append("interactive.started", key="turn-a", turn="turn-a", data={"message_id": "m1"})
    crew.tools("", stranger=True)("heinzel_change", look={"hat": "blue"})
    with crew.helga.user.local("cli"), crud.repository.control_writer(session) as writer:
        writer.append("interactive.abandoned", key="turn-a", turn="turn-a", data={})
    [ask] = crew.helga("jobs").asks
    with crew.helga.user.local("cli"), crud.repository.control_writer(session) as writer:
        writer.append("interactive.started", key="turn-b", turn="turn-b", data={"message_id": "m2"})
    press(crew)
    assert done(crew).turn_id == "turn-a"
    with crew.helga.user.local("cli"), crud.repository.control_writer(session) as writer:
        writer.append("card.under", key="turn-b", turn="turn-b", data={"card": ask.ask_id})
    assert done(crew).turn_id == "turn-b"


# hz's Undo button -----------------------------------------------------------------------------------------------------


def test_the_undo_button_leaves_its_sentence_under_its_answer(crew):  # noqa: F811
    another(crew, hat="blue")
    says(crew)
    [one] = crew.helga("changes").offered
    assert crew.helga("jobs").done == []
    pressed(crew, one)
    [now] = crew.helga("jobs").done
    assert (now.kind, now.turn_id, now.about, now.did) == ("undo", one.turn_id, "undo", "changed")
    assert now.says == one.done
    assert now.says.startswith("Undone. The ")
    another(crew, hat="green")
    assert (done(crew).says, done(crew).stands) == ("", "changed")


def test_a_button_nobody_pressed_has_no_result(crew):  # noqa: F811
    another(crew, hat="blue")
    says(crew)
    another(crew, hat="green")
    says(crew)
    crew.helga.undo(crew.helga.changes()[0])
    [one] = crew.helga("jobs").done
    assert one.turn_id == f"turn-{crew.turn}"


def test_the_undo_button_that_sent_a_new_one_away(crew):  # noqa: F811
    crew.tools()("heinzel_make", heinzels=[WATER])
    pia = crew.named("Pia")
    says(crew)
    pressed(crew, crew.helga("changes").offered[0])
    assert (done(crew).did, done(crew).stands, done(crew).name) == ("retired", "so", "Pia")
    pia("restore", request_id="back")
    assert done(crew).stands == "undone"


# Who reads it, and how much -------------------------------------------------------------------------------------------


def test_an_agent_that_reads_the_jobs_hears_none_of_it(crew):  # noqa: F811
    wears(crew, hat="blue")
    assert crew.helga("jobs", way="mcp", caller="agent").done == []


def test_only_the_latest_are_told(crew, monkeypatch):  # noqa: F811
    monkeypatch.setattr(_card_done, "MOST", 3)
    for at in range(5):
        wears(crew, hat=("blue", "red")[at % 2])
    found = crew.helga("jobs").done
    assert len(found) == 3
    assert [each.at for each in found] == sorted(each.at for each in found)
    assert {each.stands for each in found[:-1]} <= {"so", "changed"}


# The talk, its own schedule and the day of its jobs -------------------------------------------------------------------


def test_the_models_of_its_talk_and_its_day(crew):  # noqa: F811
    helga = crew.helga  # noqa: F811
    with helga.user.local("cli"):
        ask_day(helga.crud, helga.session, DayAsk(usd=2.5, go_on=True), after_reading=True)
    press(crew)
    assert told(crew) == ("changed", "its jobs may use up to $2.50 a day; its jobs went on that day", "so")
    helga("limit-jobs", usd="none")
    assert done(crew).stands == "changed"
    would = RanOn(model="opus", title="Opus", effort="high")
    with helga.user.local("cli"):
        ask_for_talk(helga.crud, helga.session, Wanted("opus", "high", None), would, None, "", after_reading=True)
    press(crew)
    one = done(crew)
    assert (one.about, one.did, one.stands, len(one.changes)) == ("talk", "changed", "so", 1)
    assert one.says.startswith("answers here with")
    helga.undo(one.changes[0])
    assert done(crew).stands == "undone"


def test_a_time_it_wakes_itself_at(crew):  # noqa: F811
    helga = crew.helga  # noqa: F811
    entry = OwnEntry(entry_id="own-1", what="looks at the weather", prompt="Look.", when=OwnWhen(times=["08:00"]))
    with helga.user.local("cli"):
        ask_for_wake(helga.crud, helga.session, entry, None)
    press(crew)
    one = done(crew)
    assert (one.about, one.did, one.stands) == ("wake", "changed", "so")
    assert one.says.startswith("wakes itself: looks at the weather")

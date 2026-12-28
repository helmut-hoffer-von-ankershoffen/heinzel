"""A press names what it changes, so nothing somebody else did meanwhile refuses it, and its answer has all of it.

Everything in here is made up.
"""

import pytest

from heinzel import HeinzelError
from heinzel.modules.heinzel._session_models import HeinzelAppearance
from tests.unit.modules.heinzel_change_test import helga  # noqa: F401
from tests.unit.modules.heinzel_crew_card_test import press
from tests.unit.modules.heinzel_crew_test import WATER, crew  # noqa: F401
from tests.unit.modules.heinzel_undo_button_test import pressed, says

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]


def save(person, request, seen, **more):
    return person("profile", request_id=request, expected_revision=seen, **more)


def look(**worn):
    return HeinzelAppearance(**worn)


# Only the parts it names ----------------------------------------------------------------------------------------------


def test_a_hat_is_put_on_what_somebody_else_changed_meanwhile(helga):  # noqa: F811
    first = helga("session")
    seen, before = first.profile_revision, first.appearance
    save(helga, "elsewhere", seen, name="Hella", appearance=before.model_copy(update={"shirt": "blue"}))
    now = save(helga, "press", seen, appearance=before.model_copy(update={"hat": "teal"}), parts=["hat"])
    assert (now.name, now.appearance.hat, now.appearance.shirt) == ("Hella", "teal", "blue")
    assert now.profile_revision == seen + 2


def test_a_name_leaves_the_look_and_the_look_the_name(helga):  # noqa: F811
    seen = helga("session")
    save(helga, "hat", seen.profile_revision, appearance=look(hat="teal"), parts=["hat"])
    now = save(helga, "name", seen.profile_revision, name="Hella", appearance=seen.appearance, parts=["name"])
    assert (now.name, now.appearance.hat, now.appearance.shirt) == ("Hella", "teal", seen.appearance.shirt)
    now = save(helga, "beard", 1, name="Old", appearance=look(beard="long"), parts=["beard"])
    assert (now.name, now.appearance.beard) == ("Hella", "long")


def test_the_same_press_again_after_a_lost_reply_changes_nothing(helga):  # noqa: F811
    seen = helga("session").profile_revision
    save(helga, "one", seen, appearance=look(hat="teal"), parts=["hat"])
    save(helga, "two", seen, appearance=look(hat="blue"), parts=["hat"])
    now = save(helga, "one", seen, appearance=look(hat="teal"), parts=["hat"])
    assert (now.appearance.hat, now.profile_revision) == ("blue", seen + 2)
    with pytest.raises(HeinzelError, match="already identifies a different profile update"):
        save(helga, "one", seen, appearance=look(hat="teal"), parts=["hat", "shirt"])


@pytest.mark.parametrize(
    ("more", "why"),
    [
        ({"appearance": look(hat="teal"), "parts": ["mood"]}, "Name what you change: name, age"),
        ({"appearance": look(hat="teal"), "parts": []}, "Name what you change"),
        ({"parts": ["hat"]}, "Say what each part you name shall be"),
        ({"appearance": look(hat="teal"), "parts": ["name"]}, "Say what each part you name shall be"),
    ],
)
def test_a_press_that_says_nothing_clear_is_refused(helga, more, why):  # noqa: F811
    with pytest.raises(HeinzelError, match=why):
        save(helga, "one", 1, **more)


def test_who_names_no_parts_still_saves_only_over_what_they_saw(helga):  # noqa: F811
    seen = helga("session").profile_revision
    save(helga, "one", seen, name="Hella")
    with pytest.raises(HeinzelError, match="reload before saving your appearance"):
        save(helga, "two", seen, name="Hetta")


def test_a_level_is_put_on_what_stands_and_over_a_revision_only_if_it_names_one(helga):  # noqa: F811
    seen = helga("session").profile_revision
    save(helga, "one", seen, name="Hella")
    now = helga("set-level", request_id="level", level="high")
    assert (now.level, now.profile_revision) == ("high", seen + 2)
    assert helga("session").name == "Hella"
    with pytest.raises(HeinzelError, match="reload before setting its level"):
        helga("set-level", request_id="late", expected_revision=seen, level="low")


# What the answer brings -----------------------------------------------------------------------------------------------


def told(answer):
    """Every Heinzel in an answer, with the hat it wears now; the number is 0, for it knows of no others."""
    assert (answer.news.number, answer.news.all) == (0, False)
    return {each.now.name: each.now.appearance.hat for each in answer.news.heinzels}


def answer(crew, *, yes=True):  # noqa: F811
    [ask] = crew.helga("jobs").asks
    return crew.helga("answer-ask", ask_id=ask.ask_id, digest=ask.digest, yes=yes)


def test_a_yes_brings_the_one_it_changed_and_the_one_that_asked(crew):  # noqa: F811
    crew.tools("", stranger=True)("heinzel_change", name="Anton", look={"hat": "teal"})
    assert told(answer(crew)) == {"Helga": "ochre", "Anton": "teal"}


def test_a_yes_to_a_new_one_brings_it(crew):  # noqa: F811
    crew.tools("", stranger=True)("heinzel_make", heinzels=[WATER])
    assert set(told(answer(crew))) == {"Helga", "Pia"}


def test_an_undo_brings_whom_it_changed_and_a_look_brings_none(crew):  # noqa: F811
    crew.tools("", stranger=True)("heinzel_change", look={"hat": "teal"})
    press(crew)
    assert crew.helga("changes").news is None
    [change] = crew.helga.changes()
    assert told(crew.helga("undo-change", change_id=change.change_id, also=[])) == {"Helga": "ochre"}


def test_the_undo_button_brings_the_other_one(crew):  # noqa: F811
    crew.tools()("heinzel_change", name="Anton", look={"hat": "teal"})
    says(crew)
    assert told(pressed(crew, crew.helga("changes").offered[0])) == {"Helga": "ochre", "Anton": None}

"""A press on the look while the Heinzel changes its own: both stay, whichever hz writes down first."""

from uuid import uuid4

import pytest

from heinzel.modules.heinzel import _new_self
from heinzel.modules.heinzel._change_models import Author
from heinzel.modules.heinzel._crew import Crew as Hands
from heinzel.modules.heinzel._job_journal import JobJournal
from heinzel.modules.heinzel._session_models import HeinzelAppearance
from tests.unit.modules.heinzel_change_test import Person, helga  # noqa: F401
from tests.unit.modules.heinzel_crew_test import crew  # noqa: F401

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]


def look_of(one: Person) -> HeinzelAppearance:
    with one.user.local("cli"):
        return one.crud.snapshot(one.session).appearance


def presses(one: Person, **parts) -> None:
    """The person presses this in the look editor, over the look that window shows."""
    look = look_of(one).model_copy(update=parts)
    one("profile", request_id=uuid4().hex, expected_revision=1, appearance=look, parts=[*parts])


def between(monkeypatch, one: Person, **parts) -> None:
    """The press comes when the Heinzel has read how it looks, and has not written its own change yet."""
    real = Hands.left_out

    def left_out(today, look):
        monkeypatch.setattr(Hands, "left_out", staticmethod(real))
        presses(one, **parts)
        return real(today, look)

    monkeypatch.setattr(Hands, "left_out", staticmethod(left_out))


@pytest.mark.parametrize("when", ["before", "between", "after"])
def test_a_press_on_another_part_stays_when_the_heinzel_changes_its_look(crew, monkeypatch, when):  # noqa: F811
    presses(crew.helga, hat="green", shirt="rose", beard="long")
    if when == "before":
        presses(crew.helga, shirt="teal")
    if when == "between":
        between(monkeypatch, crew.helga, shirt="teal")
    assert crew.tools()("heinzel_change", look={"hat": "blue"}).startswith("Done")
    if when == "after":
        presses(crew.helga, shirt="teal")
    now = look_of(crew.helga)
    assert (now.hat, now.shirt, now.beard) == ("blue", "teal", "long")
    said = next(each for each in crew.helga.changes() if each.by == "heinzel")
    crew.helga.undo(said)  # takes back only what the Heinzel did
    now = look_of(crew.helga)
    assert (now.hat, now.shirt, now.beard) == ("green", "teal", "long")


def test_a_thing_put_on_meanwhile_stays_on(crew, monkeypatch):  # noqa: F811
    presses(crew.helga, accessories=["glasses"])
    between(monkeypatch, crew.helga, accessories=["glasses", "scarf"])
    crew.tools()("heinzel_change", look={"hat": "blue"})
    assert (look_of(crew.helga).hat, look_of(crew.helga).accessories) == ("blue", ["glasses", "scarf"])


def test_the_press_after_the_heinzels_own_change_of_the_same_part_counts(crew):  # noqa: F811
    crew.tools()("heinzel_change", look={"hat": "blue"})
    presses(crew.helga, hat="ochre")  # over the revision from before that change: it names its part
    assert look_of(crew.helga).hat == "ochre"


def test_a_press_stays_when_a_card_changes_another_part(crew, monkeypatch):  # noqa: F811
    anton = crew.of(crew.anton)
    presses(anton, hat="green", shirt="rose")
    crew.tools(stranger=True)("heinzel_change", name="Anton", look={"hat": "blue"})
    real = _new_self.do

    def do(journal, ask, other):
        presses(anton, shirt="teal")
        return real(journal, ask, other)

    monkeypatch.setattr(_new_self, "do", do)
    crew.press()
    assert (look_of(anton).hat, look_of(anton).shirt) == ("blue", "teal")


def test_a_turn_of_an_older_hz_that_was_updated_meanwhile_still_changes_the_look(crew):  # noqa: F811
    presses(crew.helga, hat="green", shirt="rose")
    whole = look_of(crew.helga).model_copy(update={"hat": "blue"})  # 0.9.99rc93 loads this name late, with a whole look
    journal = JobJournal(crew.helga.crud)
    with crew.helga.user.local("cli"):
        _new_self.restyle(journal, crew.helga.session, None, whole, Author(asked=True))
    assert (look_of(crew.helga).hat, look_of(crew.helga).shirt) == ("blue", "rose")
    with crew.helga.user.local("cli"):
        _new_self.restyle(journal, crew.helga.session, "Hilde", None, Author(asked=True))
        assert crew.helga.crud.snapshot(crew.helga.session).name == "Hilde"
    assert look_of(crew.helga).hat == "blue"

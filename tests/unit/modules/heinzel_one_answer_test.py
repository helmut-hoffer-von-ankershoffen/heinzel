"""A yes and a no at the same moment: one of them counts, and the chat says what really happened. All made up."""

import threading

import pytest

from heinzel import HeinzelError
from heinzel.modules.heinzel import _skill_ask, _talk_ask
from heinzel.modules.heinzel._other_heinzels import Others
from heinzel.testing import scaled
from tests.unit.modules.heinzel_card_done_test import done
from tests.unit.modules.heinzel_change_test import helga  # noqa: F401
from tests.unit.modules.heinzel_crew_test import crew  # noqa: F401

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]


class Other(threading.Thread):
    """Another window, in which somebody presses in this very moment."""

    def __init__(self, crew, ask, *, yes: bool) -> None:  # noqa: F811
        super().__init__(daemon=True)
        self.press = lambda: crew.helga("answer-ask", ask_id=ask.ask_id, digest=ask.digest, yes=yes)
        self.refused = ""

    def run(self) -> None:
        try:
            self.press()
        except HeinzelError as exc:
            self.refused = str(exc)


@pytest.fixture
def card(crew):  # noqa: F811
    crew.tools("", stranger=True)("heinzel_change", look={"hat": "purple"})
    [ask] = crew.helga("jobs").asks
    return ask


@pytest.mark.parametrize("yes", [False, True])
def test_a_press_that_comes_while_a_yes_is_carried_out(crew, card, monkeypatch, yes):  # noqa: F811
    """It comes after the hat was changed and before the yes was written down."""
    carry_out, other = Others.carry_out, Other(crew, card, yes=yes)

    def slow(others, ask):
        changed = carry_out(others, ask)
        if not other.ident:
            other.start()
            other.join(scaled(0.3))
        return changed

    monkeypatch.setattr(Others, "carry_out", slow)
    crew.helga("answer-ask", ask_id=card.ask_id, digest=card.digest, yes=True)
    other.join(scaled(10))
    assert not other.is_alive()
    assert ("not open any more" in other.refused) is not yes
    assert crew.look(crew.helga).hat == "purple"
    [one] = crew.helga("jobs").done
    assert (one.yes, one.did, one.says, one.stands) == (True, "changed", "a purple hat", "so")
    assert len(crew.helga.changes()) == 1


def test_a_yes_after_a_no_changes_nothing(crew, card):  # noqa: F811
    before = crew.look(crew.helga)
    crew.helga("answer-ask", ask_id=card.ask_id, digest=card.digest, yes=False)
    with pytest.raises(HeinzelError, match="not open any more"):
        crew.helga("answer-ask", ask_id=card.ask_id, digest=card.digest, yes=True)
    assert crew.look(crew.helga) == before
    assert done(crew).did == "nothing"


def test_a_yes_that_was_cut_off_holds_nobody_up(crew, card, monkeypatch):  # noqa: F811
    """The question is open still, and says how it is by now."""

    def ends(others, ask):
        raise KeyboardInterrupt

    monkeypatch.setattr(Others, "carry_out", ends)
    with pytest.raises(KeyboardInterrupt):
        crew.helga("answer-ask", ask_id=card.ask_id, digest=card.digest, yes=True)
    monkeypatch.undo()
    [ask] = crew.helga("jobs").asks
    crew.helga("answer-ask", ask_id=ask.ask_id, digest=ask.digest, yes=True)
    assert crew.look(crew.helga).hat == "purple"


def test_an_answer_about_a_skill_or_about_its_ai_waits_its_turn_too(crew, monkeypatch):  # noqa: F811
    held, asked = [], (crew.helga.crud, crew.helga.session, "ask-1", "0" * 64)
    for module in (_skill_ask, _talk_ask):
        monkeypatch.setattr(module, "_answer", lambda *_, **__: bool(held.append(probe(crew))))
    with crew.helga.user.local("cli"):
        _skill_ask.answer_skill(crew.helga.kernel, *asked, yes=True)
        _talk_ask.answer_talk(*asked, yes=True)
    assert held == [True, True]


def probe(crew) -> bool:  # noqa: F811
    """Whether somebody holds the answers now."""
    import fcntl

    from heinzel.modules.heinzel._one_answer import LOCK

    with (crew.helga.crud.repository.current.directory.parent / LOCK).open() as handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return True
    return False

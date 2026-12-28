"""A card names what was read before it was written, and says it in general where hz can't (ADR 0194)."""

from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

from heinzel import SessionEvent
from heinzel.modules.heinzel._connected_heard import FROM_FILES
from heinzel.modules.heinzel._data_journal import READ, STRANGER
from heinzel.modules.heinzel._heard_before import heard_before, with_what_was_heard
from heinzel.modules.heinzel._job_records import JOB_ASKED
from tests.unit.modules.heinzel_change_test import helga  # noqa: F401
from tests.unit.modules.heinzel_crew_test import Crew, crew  # noqa: F401

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]
CARD = ("card", "ask-1", "")
HEARD = ("read", "heard", "t9")


def journal(*marks: tuple[str, str, str]) -> list[SessionEvent]:
    """Events in this order: what was read, what came from outside, and the card."""
    kinds = {"read": (READ, "kind"), "outside": (STRANGER, "where")}
    events = list[SessionEvent]()
    for seq, (mark, what, turn) in enumerate(marks, 1):
        about = (
            {"kind": JOB_ASKED, "key": what, "data": {}}
            if mark == "card"
            else {"kind": kinds[mark][0], "key": f"mark-{seq}", "turn": turn, "data": {kinds[mark][1]: what}}
        )
        events.append(SessionEvent.model_construct(seq=seq, ts=datetime.now(UTC), **({"turn": None} | about)))
    return events


@pytest.mark.parametrize(
    ("marks", "named"),
    [
        ([("read", "mail", "t1"), CARD], ["mail"]),
        ([("read", "mail", "t1"), ("read", "heard", "t2"), CARD], ["mail"]),
        ([("read", "mail", "t1"), ("outside", "web", "t1"), ("read", "mail", "t2"), CARD], ["mail", "web"]),
        # A file is marked twice, and the person's own documents once.
        ([("read", "documents", "t1"), ("outside", FROM_FILES, "t1"), CARD], ["files"]),
        ([("read", "documents", "t1"), ("outside", FROM_FILES, "t2"), CARD], ["documents", "files"]),
        # What was read only after the card has no part in it.
        ([("read", "calendar", "t1"), CARD, ("read", "mail", "t2")], ["calendar"]),
        # A note, a message or a helper may repeat what no record names: then it is said in general.
        ([HEARD, CARD], None),
        ([HEARD, ("read", "mail", "t9"), CARD], None),
        ([("outside", "web", "t1"), HEARD, CARD], None),
        ([("read", "mail", "t1"), ("outside", "heard", "t2"), CARD], None),
        # A word this hz doesn't know, a mark without one, and a card that isn't in the journal.
        ([("read", "mail", "t1"), ("outside", "somewhere", "t1"), CARD], None),
        ([("read", "drafts", "t1"), CARD], None),
        ([CARD, ("read", "mail", "t1")], None),
        ([("read", "mail", "t1")], None),
    ],
)
def test_a_card_names_what_was_read_before_it(marks, named):
    assert heard_before(journal(*marks), "ask-1") == named


def test_a_card_that_was_written_before_anything_was_read_says_nothing_of_it():
    ask = SimpleNamespace(after_reading=False)
    assert with_what_was_heard(ask, journal(("read", "mail", "t1"), CARD)) is ask


def reads_mail(crew: Crew) -> None:  # noqa: F811
    helga = crew.helga  # noqa: F811
    with helga.user.local("cli"), helga.crud.repository.control_writer(helga.session) as writer:
        writer.append(READ, key="data-read-mail", turn="turn-0", data={"kind": "mail"})


def test_a_hat_after_a_mail_has_no_warning_and_words_have_one_that_names_the_mail(crew):  # noqa: F811
    """Nobody's words can stand in a hat's colour; in a name or a role they can."""
    reads_mail(crew)
    crew.tools("", stranger=True)("heinzel_change", look={"hat": "teal"})  # its person typed nothing here
    [hat] = crew.helga("jobs").asks
    assert (hat.after_reading, hat.heard) == (True, [])
    crew.tools(stranger=True)("heinzel_change", role="Be funny.")
    [words] = [each for each in crew.helga("jobs").asks if each.role is not None]
    assert (words.after_reading, words.heard) == (True, ["mail"])

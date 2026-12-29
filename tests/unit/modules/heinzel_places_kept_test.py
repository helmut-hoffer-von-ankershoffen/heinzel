"""Where the line with both places and the person's profile may go, and where they stay out (ADR 0242, 0251)."""

import contextlib
import json

import pytest
from pydantic_ai.messages import UserPromptPart

from heinzel import HeinzelError
from heinzel.modules.heinzel import _two_places
from heinzel.modules.heinzel._note_book import NoteBook
from heinzel.modules.heinzel._note_models import NoteBy
from heinzel.modules.heinzel._person_profile import BEGINS, person_profile, write_profile
from heinzel.spec._place import BothPlaces
from tests.unit.modules.heinzel_two_places_test import HER, LISBON, MADRID, MINE, Known
from tests.unit.modules.long_turn_test import desk, say, size  # noqa: F401 - fixtures
from tests.unit.modules.turn_goes_on_test import crashes, finishes, window, write  # noqa: F401 - fixture

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]

WORDS = "PROFILEWORDS"


@pytest.fixture(autouse=True)
def two_places(monkeypatch: pytest.MonkeyPatch) -> None:
    """The person is in Lisbon, and the Mac in Madrid."""
    known = Known(LISBON, MADRID, BothPlaces(person=HER, workspace=MINE))
    monkeypatch.setattr(_two_places, "_known", [known])
    monkeypatch.setattr(_two_places, "remember", lambda _kernel: known)


def profile(kernel) -> None:
    write_profile(NoteBook(kernel), NoteBy(), WORDS, person_profile(kernel).version)


def bodies(crud, session: str) -> dict[str, str]:
    """Every body of the record, by the kind of its entry."""
    found: dict[str, str] = {}
    for event in crud.repository.control_read(session).events:
        with contextlib.suppress(HeinzelError, OSError, ValueError, KeyError):
            body = json.dumps(crud.read_body(session, event), ensure_ascii=False)
            found[event.kind] = found.get(event.kind, "") + body
    return found


def stayed(crud, session: str) -> set[tuple[str, str]]:
    return {(kind, each) for kind, text in bodies(crud, session).items() for each in ("Lisbon", WORDS) if each in text}


def test_no_body_of_the_record_keeps_the_places_or_the_profile(desk):  # noqa: F811
    desk.chat._playbook_kernel = desk.chat._tools_kernel  # as the app wires a person's own chat
    profile(desk.chat._tools_kernel)
    write(desk)
    crashes(desk, after=2)
    assert "Lisbon" in str(desk.sent[0])
    assert WORDS in str(desk.sent[0])
    assert "interactive.checkpoint" in bodies(desk.crud, desk.session)
    assert stayed(desk.crud, desk.session) == set()

    before = len(desk.sent)
    finishes(desk)

    parts = [part for message in desk.sent[before] for part in message.parts if isinstance(part, UserPromptPart)]
    anew = str(parts[-1].content).split("\n")  # what it hears first when it is taken up
    assert "Lisbon" in anew[0]  # the line with both places, in front
    assert sum(BEGINS in line and WORDS in line for line in anew[1:]) == 1
    assert stayed(desk.crud, desk.session) == set()

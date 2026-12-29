"""What an approval did is kept, also when the countdown's state can't be read for a moment just after it."""

import json
from collections.abc import Callable
from pathlib import Path

import pytest

from heinzel.modules.org import _attention_done, _attention_store
from heinzel.modules.org import _attention_service as service
from heinzel.modules.org._attention_drafts import Draft, Writes
from heinzel.modules.org._reminder_service import Profile
from heinzel.services.core._attention import CalendarEvents
from tests.unit.modules.org_extend_followup_test import ME, NOW, meeting

pytestmark = pytest.mark.unit


class Desk:
    """One running meeting, two next ones at once, and an outbox; `broken` counts the reads that fail after a send."""

    def __init__(self, failing: Callable[..., None]) -> None:
        self.failing, self.broken = failing, 0
        self.mails: list[str] = []
        self.told: list[object] = []
        both = (ME, "accepted")
        self.events = [
            meeting("x1", "Standup", -25, 5, guests=(both, ("bo@example.com", "accepted"))),
            meeting("y1", "Design review", 5, 35, guests=(both, ("cy@example.com", "accepted"))),
            meeting("z1", "Budget", 5, 35, guests=(both, ("dee@example.com", "accepted"))),
        ]

    def source(self) -> CalendarEvents:
        return CalendarEvents(provider="fixturecalendar", events=self.events, at=NOW)

    def look(self):
        found = service.serve_read(self.source, WRITES).object
        assert found is not None
        return found

    def act(self, act: str, **fields: object):
        item = self.look()
        body = json.dumps({"id": item.id, "rev": item.rev, "act": act, **fields})
        return service.serve_act(self.source, body, WRITES, self.deliver, None, "web", self.told.append)

    def approve(self, act: str, minutes: int):
        draft = self.act(act, minutes=minutes).body["draft"]
        return self.act("approve", draft=draft["id"])  # type: ignore[index, call-overload]

    def deliver(self, draft) -> bool:
        if draft.effect == "message" and draft.act != "extend":
            self.mails.append(draft.text)
        if self.broken:
            folder = Path(Profile.selected().environment["HZ_STATE_DIR"]) / "calendar-reminders"
            self.failing(folder / "attention.json", "EMFILE", self.broken)
        return True


WRITES = Writes(mail=True, calendar=True, notify=True)


@pytest.fixture
def desk(monkeypatch, failing) -> Desk:
    monkeypatch.setenv("HZ_ATTENTION_COUNTDOWN", "true")
    monkeypatch.setattr(service, "clock", lambda: NOW)
    monkeypatch.setattr(_attention_done, "SAVE_FOR", 0.05)
    return Desk(failing)


def test_an_approved_mail_is_kept_as_told_when_the_first_read_after_it_fails(desk: Desk) -> None:
    desk.broken = 2
    answer = desk.approve("late", 5)
    assert (answer.status, answer.body["sent"], len(desk.mails)) == (200, True, 1)
    assert desk.look().told  # so the display says it, and nobody sends it a second time


def test_an_approved_stay_longer_goes_out_when_the_first_read_after_it_fails(desk: Desk) -> None:
    before, desk.broken = desk.look().target, 2
    answer = desk.approve("extend", 10)
    assert answer.status == 200
    assert (desk.look().target - before, len(desk.told)) == (600, 1)


def test_a_stay_longer_that_cannot_be_kept_was_not_done_and_says_so(desk: Desk) -> None:
    before, desk.broken = desk.look().target, -1
    answer = desk.approve("extend", 10)
    assert (answer.status, answer.body["sent"], answer.body["unsure"]) == (502, False, False)
    assert str(answer.body["error"]).startswith("Not done")
    assert desk.told == []
    desk.failing(Path("/nowhere"), "EMFILE", 0)
    assert desk.look().target == before


def test_a_mail_that_went_out_is_never_an_error_even_when_nothing_can_be_kept(desk: Desk) -> None:
    desk.broken = -1
    answer = desk.approve("late", 5)
    assert (answer.status, answer.body["sent"], len(desk.mails)) == (200, True, 1)


def test_a_stay_longer_told_by_mail_went_out_even_when_it_cannot_be_kept(desk: Desk, monkeypatch) -> None:
    """Its mail is sent before anything is saved: "Not done" would send it a second time. Nobody else is told more."""

    def full(*_: object) -> None:
        raise OSError(28, "No space left on device")

    draft = Draft(id="d-0123456789ab", act="extend", minutes=10, rev=1, effect="message", event="x1", text="Longer.")
    made: list = []
    item = desk.look()
    monkeypatch.setattr(_attention_store, "_write", full)
    answer = service._carry(desk.source(), item, draft, desk.deliver, WRITES, None, "web", made)
    assert (answer.status, answer.body["sent"], made) == (200, True, [])

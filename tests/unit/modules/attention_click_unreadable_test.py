"""A click that tells someone else is refused when the countdown's file can't be read: never told twice."""

import errno
import json
import os
from pathlib import Path

import pytest

from heinzel import HeinzelError
from heinzel.modules.org import _attention_service as svc
from heinzel.modules.org._attention_drafts import Writes
from heinzel.modules.org._attention_store import opened
from heinzel.modules.org._extend_followup import plan, selves
from heinzel.services.core._attention import CalendarEvents
from tests.unit.modules.org_extend_followup_test import ME, NOW, meeting

pytestmark = pytest.mark.unit


def test_a_click_whose_read_fails_once_is_refused_and_the_next_click_tells_once(monkeypatch):
    monkeypatch.setenv("HZ_ATTENTION_COUNTDOWN", "true")
    monkeypatch.setattr(svc, "clock", lambda: NOW)
    events = [
        meeting("x1", "Standup", -25, 5, guests=((ME, "accepted"), ("bo@example.com", "accepted"))),
        meeting("y1", "Design review", 5, 35, guests=((ME, "accepted"), ("cy@example.com", "accepted"))),
    ]
    source = lambda: CalendarEvents(provider="fixturecalendar", events=events, at=NOW)  # noqa: E731
    writes, sent = Writes(mail=True, calendar=True, notify=True), []

    def click():
        item = svc.serve_read(source, writes).object
        body = json.dumps({"id": item.id, "rev": item.rev, "act": "extend", "minutes": 10})
        return svc.serve_act(
            source,
            body,
            writes,
            None,
            None,
            "web",
            lambda e: sent.append(plan(e, notify=True, move=False, me=selves([], ME)).notice.text),
        )

    with opened(NOW):
        pass
    armed = {"n": 0}
    real = Path.read_bytes

    def read(self):
        if self.name == "attention.json" and armed["n"]:
            armed["n"] -= 1
            raise OSError(errno.EMFILE, "Too many open files", str(self))
        return real(self)

    monkeypatch.setattr(Path, "read_bytes", read)
    act = svc.serve_act

    def failing_act(*args, **kwargs):
        armed["n"] = 1  # the look before the click works; the read inside the click fails once
        return act(*args, **kwargs)

    monkeypatch.setattr(svc, "serve_act", failing_act)
    with pytest.raises(HeinzelError):  # base: "done", the message went out, the display still showed the old end
        click()
    assert sent == []
    monkeypatch.setattr(svc, "serve_act", act)
    click()
    assert len(sent) == 1
    assert os.environ["HZ_STATE_DIR"]

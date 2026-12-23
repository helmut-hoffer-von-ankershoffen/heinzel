"""What a newer build wrote and this one does not know stays in the file, word for word, and is not used."""

import json
import os
from datetime import UTC, datetime
from pathlib import Path

import pytest

from heinzel.modules.org import _attention_store as store
from heinzel.services.core._attention import Given, State

pytestmark = pytest.mark.unit


def _more() -> Path:
    return Path(os.environ["HZ_STATE_DIR"]) / "calendar-reminders" / "attention-more.json"


def _seed(now: datetime) -> None:
    with store.opened(now) as opened:
        stamp = now.timestamp()
        for name in ("meeting-a", "meeting-c"):
            opened.answers[name] = Given(
                answer="declined", was="pending", at=stamp, sending=False, before=None, start=int(stamp) + 9000
            )
        opened.week["w1"] = store.Ran(start=1, end=int(stamp) - 60, over=5)
        opened.reviewed = "2026-12-22"
        opened.invitations = {}


def test_what_a_newer_hz_wrote_is_kept_word_for_word_and_not_used():
    now = datetime.now(UTC)
    _seed(now)
    data = json.loads(_more().read_text(encoding="utf-8"))
    data["answers"]["meeting-b"] = {**data["answers"]["meeting-a"], "answer": "proposed-a-new-time"}
    data["week"]["w1"]["mood"] = "good"  # one more fact about an entry this build knows
    data["later"] = {"x": [1, {"y": None}]}  # a part it does not know
    _more().write_text(json.dumps(data), encoding="utf-8")
    for _ in range(2):  # an older build looks and saves, more than once
        with store.opened(now) as opened:
            assert sorted(opened.answers) == ["meeting-a", "meeting-c"]
            assert opened.reviewed == "2026-12-22"
            assert list(opened.week) == ["w1"]
            opened.answers.pop("meeting-c", None)
            opened.answers["meeting-c"] = opened.answers["meeting-a"]
    assert json.loads(_more().read_text(encoding="utf-8")) == data
    assert list(_more().parent.glob("attention-more.json.damaged-*")) == []  # nothing is lost, so nothing is damaged


def test_what_is_said_here_replaces_what_a_newer_hz_said_of_the_same_meeting():
    now = datetime.now(UTC)
    _seed(now)
    data = json.loads(_more().read_text(encoding="utf-8"))
    data["answers"]["meeting-b"] = {"answer": "proposed-a-new-time"}
    data["week"]["w1"]["mood"] = "good"
    _more().write_text(json.dumps(data), encoding="utf-8")
    with store.opened(now) as opened:
        opened.answers["meeting-b"] = opened.answers["meeting-a"]
        opened.week["w1"] = opened.week["w1"].model_copy(update={"longer": True})
    kept = json.loads(_more().read_text(encoding="utf-8"))
    assert kept["answers"]["meeting-b"]["answer"] == "declined"
    assert kept["week"]["w1"].get("longer") is True
    assert "mood" not in kept["week"]["w1"]  # it was about the entry as it stood


@pytest.mark.parametrize("newer", [{"state": {"glow": "blue"}}, {"state": {}, "draft": {"act": "sing"}}])
def test_a_countdowns_newer_facts_stay_until_it_changes_here(newer: dict):
    now = datetime.now(UTC)
    with store.opened(now) as opened:
        opened.records["o"] = store.Record(state=State(id="o", rev=3), seen="s", touched=now)
        opened.reviewed = "2026-12-22"
    data = json.loads(_more().read_text(encoding="utf-8"))
    data["records"] = {"o": {"rev": 3, **newer}}
    _more().write_text(json.dumps(data), encoding="utf-8")
    with store.opened(now) as opened:
        assert opened.records["o"].state == State(id="o", rev=3)
    assert json.loads(_more().read_text(encoding="utf-8"))["records"] == data["records"]
    with store.opened(now) as opened:
        opened.records["o"] = opened.records["o"].model_copy(update={"state": State(id="o", rev=4)})
    assert "records" not in json.loads(_more().read_text(encoding="utf-8"))


def test_what_is_switched_off_is_forgotten_whoever_wrote_it():
    now = datetime.now(UTC)
    _seed(now)
    data = json.loads(_more().read_text(encoding="utf-8"))
    data["week"]["w2"] = {"mood": "good"}
    data["invitations"]["i"] = {"kind": "never-heard-of"}
    _more().write_text(json.dumps(data), encoding="utf-8")
    store.forget()
    kept = json.loads(_more().read_text(encoding="utf-8"))
    assert not {"week", "invitations"} & set(kept)
    assert sorted(kept["answers"]) == ["meeting-a", "meeting-c"]


def test_a_half_file_keeps_a_copy_and_starts_without_it(tmp_path: Path):
    now = datetime.now(UTC)
    _seed(now)
    _more().write_text('{"answers": {', encoding="utf-8")
    with store.opened(now) as opened:
        assert opened.answers == {}
    assert [c.read_text(encoding="utf-8") for c in _more().parent.glob("attention-more.json.damaged-*")] == [
        '{"answers": {'
    ]


def test_a_whole_file_makes_no_copy():
    now = datetime.now(UTC)
    _seed(now)
    with store.opened(now):
        pass
    assert list(_more().parent.glob("attention-more.json.damaged-*")) == []

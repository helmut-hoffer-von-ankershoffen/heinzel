"""One answer a newer build wrote and this one does not know drops that answer only, and a copy of the file is kept."""

import json
import os
from datetime import UTC, datetime
from pathlib import Path

import pytest

from heinzel.modules.org import _attention_store as store
from heinzel.services.core._attention import Given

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


def test_one_unknown_answer_drops_only_that_answer_and_the_file_is_kept(tmp_path: Path):
    now = datetime.now(UTC)
    _seed(now)
    data = json.loads(_more().read_text(encoding="utf-8"))
    data["answers"]["meeting-b"] = {**data["answers"]["meeting-a"], "answer": "proposed-a-new-time"}
    original = json.dumps(data)
    _more().write_text(original, encoding="utf-8")
    with store.opened(now) as opened:  # an older build looks once and saves
        assert sorted(opened.answers) == ["meeting-a", "meeting-c"]
        assert opened.reviewed == "2026-12-22"
        assert list(opened.week) == ["w1"]
    kept = json.loads(_more().read_text(encoding="utf-8"))
    assert sorted(kept["answers"]) == ["meeting-a", "meeting-c"]
    assert kept["week"]
    assert kept["reviewed"] == "2026-12-22"
    copies = list(_more().parent.glob("attention-more.json.damaged-*"))
    assert [c.read_text(encoding="utf-8") for c in copies] == [original]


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

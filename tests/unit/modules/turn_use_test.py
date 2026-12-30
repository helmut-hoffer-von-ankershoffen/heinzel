"""What a turn used: each request in the ledger with whose it was, and their sum with the answer."""

from datetime import UTC, datetime

import pytest

from heinzel import UsageEntry
from heinzel.modules.heinzel._turn_use import TurnMeter
from heinzel.services.core._claude_wire import ClaudeUse

pytestmark = pytest.mark.unit


def _meter(write=None, **whose):
    return TurnMeter("hz-1", "turn-1", "chat", write, heinzel="Tom", **whose)


def test_each_request_is_written_down_with_whose_it_was():
    written = []
    meter = _meter(written.append, job="clock", job_title="The time")
    meter.claude(ClaudeUse("small", 2, 700, 30, 10, 0.25))
    meter.claude(ClaudeUse("small", 2, 730, 20, 90, 0.5))
    [first, second] = written
    assert (first.session, first.turn, first.heinzel, first.job, first.job_title, first.cause, first.billing) == (
        "hz-1",
        "turn-1",
        "Tom",
        "clock",
        "The time",
        "chat",
        "plan",
    )
    assert (second.cache_read_tokens, second.access, second.model) == (730, "claude-code", "small")
    used = meter.used
    assert used.model_dump() == {
        "requests": 2,
        "model": "small",
        "input_tokens": 4,
        "cache_read_tokens": 1430,
        "cache_write_tokens": 50,
        "output_tokens": 100,
    }
    assert (meter.cost_usd, meter.billing) == (0.75, "plan")


@pytest.mark.parametrize("wrote", [1, 5000])
def test_the_model_of_a_search_is_never_the_one_that_answered(wrote):
    """A search runs on a small model of its own, and its page of results is often longer than the answer."""
    meter = _meter()
    meter.claude(ClaudeUse("small", 2, output_tokens=wrote), beside=True)
    assert (meter.used.model, meter.used.output_tokens) == (None, wrote), "nobody has answered yet"
    meter.claude(ClaudeUse("large", 2, output_tokens=100))
    meter.claude(ClaudeUse("small", 2, output_tokens=wrote), beside=True)
    assert (meter.used.model, meter.used.requests, meter.used.output_tokens) == ("large", 3, 100 + 2 * wrote)


def test_nothing_is_said_of_a_turn_that_used_nothing_known():
    meter = _meter()
    assert (meter.used, meter.cost_usd, meter.billing) == (None, None, None)


def test_a_cost_that_is_only_partly_known_is_not_said():
    meter = _meter()
    meter.claude(ClaudeUse("small", output_tokens=1, cost_usd=0.5))
    meter.record(UsageEntry(at=datetime.now(UTC), cause="chat", output_tokens=5, model="other"))
    assert (meter.cost_usd, meter.used.model) == (None, "other")


def test_a_ledger_that_fails_costs_no_answer(caplog):
    def refuse(_entry):
        raise OSError(13, "private")

    meter = _meter(refuse)
    meter.claude(ClaudeUse("small", output_tokens=1))
    assert meter.used.requests == 1
    assert "private" not in caplog.text


def test_a_process_from_before_an_update_writes_what_its_entry_knows(monkeypatch):
    UsageEntry.model_rebuild()  # that process had it long before; else it is built below, without the field
    monkeypatch.delitem(UsageEntry.model_fields, "job_title")
    meter = _meter(job="clock", job_title="The time")
    meter.claude(ClaudeUse("small", output_tokens=1))
    assert (meter.entries[0].job, meter.entries[0].job_title) == ("clock", None)

"""The AI access and usage declarations keep their published path, identities and patch seams after the move."""

import pickle
from datetime import UTC, datetime

import pytest

import heinzel.kernel
from heinzel.kernel import AgentResult
from heinzel.kernel.ai import _ai as published
from heinzel.services.ai import _usage as usage
from heinzel.spec import _ai_access as access

pytestmark = pytest.mark.unit

MOVED_CLASSES = (
    "AccessStatus",
    "AccessTest",
    "AiAccess",
    "AiAccessWebAttempt",
    "AiAccessWebSignIn",
    "UsageEntry",
    "UsageLog",
)


def test_every_published_name_is_the_moved_object():
    for name in published.__all__:
        for home in (access, usage):
            if name in vars(home):
                assert getattr(published, name) is vars(home)[name], name
    for name in (*MOVED_CLASSES, "record_usage"):
        assert getattr(heinzel.kernel, name) is getattr(published, name)
    assert access.AgentResult is AgentResult


@pytest.mark.parametrize("name", MOVED_CLASSES)
def test_moved_classes_keep_their_published_module_and_pickle_path(name):
    cls = getattr(published, name)
    assert (cls.__module__, cls.__qualname__) == ("heinzel.kernel.ai._ai", name)
    # Protocol 0's GLOBAL names the published type and contains no executable payload.
    reference = f"cheinzel.kernel.ai._ai\n{name}\np0\n.".encode()
    assert pickle.dumps(cls, protocol=0) == reference
    assert pickle.loads(reference) is cls  # noqa: S301 - fixed class reference in test
    assert published.record_usage.__module__ == "heinzel.kernel.ai._ai"


def test_entries_round_trip_through_pickle_and_json():
    entry = published.UsageEntry(at=datetime(2026, 1, 2, tzinfo=UTC), cause="acme.probe", input_tokens=3)
    assert pickle.loads(pickle.dumps(entry)) == entry  # noqa: S301 - own object
    assert published.UsageEntry.model_validate_json(entry.model_dump_json()) == entry
    assert published.UsageEntry(at=entry.at, cause="chat", input_tokens=-1, cost_usd=float("nan")).input_tokens == 0


def test_a_patched_clock_reaches_the_usage_entry(monkeypatch):
    moment = datetime(2030, 5, 6, tzinfo=UTC)

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return moment

    monkeypatch.setattr(published, "datetime", Clock)
    entry = published.UsageEntry.of(AgentResult(runner="example", status="completed", duration_seconds=0), "chat")
    assert entry.at == moment
    monkeypatch.undo()
    assert access.datetime is datetime


def test_record_usage_uses_the_patched_log_contract(monkeypatch):
    recorded = []

    class Log(published.UsageLog):
        def record(self, entry):
            recorded.append(entry)

    class Kernel:
        def provides(self, kind):
            return kind is Log

        def resolve(self, kind):
            assert kind is Log
            return Log()

    entry = published.UsageEntry(at=datetime(2026, 1, 2, tzinfo=UTC), cause="chat")
    published.record_usage(Kernel(), entry)
    assert recorded == []
    monkeypatch.setattr(published, "UsageLog", Log)
    published.record_usage(Kernel(), entry)
    assert recorded == [entry]
    monkeypatch.undo()
    assert usage.UsageLog is access.UsageLog

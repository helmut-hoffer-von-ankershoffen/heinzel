"""The self-chat ledger retains its published identity across the service move."""

import pickle
from pathlib import Path

import pytest

from heinzel.kernel.session._self_chat import MAX_LEDGER, SelfChatLedger
from heinzel.services.session import _self_chat_ledger

pytestmark = pytest.mark.unit


def test_ledger_keeps_the_published_class_and_limit():
    assert SelfChatLedger is _self_chat_ledger.SelfChatLedger
    assert MAX_LEDGER == _self_chat_ledger.MAX_LEDGER
    assert SelfChatLedger.__module__ == "heinzel.kernel.session._self_chat"
    assert pickle.loads(pickle.dumps(SelfChatLedger)) is SelfChatLedger  # noqa: S301 - the class was just serialized here


def test_ledger_instance_round_trips_through_the_published_path():
    ledger = SelfChatLedger(Path("unused-ledger"), "chat", ("threads", "notices"))

    restored = pickle.loads(pickle.dumps(ledger))  # noqa: S301 - round-trip only this local instance

    assert type(restored) is SelfChatLedger
    assert restored.__dict__ == ledger.__dict__


def test_a_pure_read_writes_nothing_and_a_change_is_written(tmp_path):
    # Bead 7w4k: a live ask checks the owner every 2 s and must not rewrite the ledger each time.
    ledger = SelfChatLedger(tmp_path, "chat", ("live", "threads"))
    with ledger.locked() as state:
        assert state["live"].get("s1") is None
    assert not ledger.path.exists()
    with ledger.locked() as state:
        state["live"]["s1"] = "123"
    written = ledger.path.stat()
    with ledger.locked() as state:
        assert state["live"]["s1"] == "123"
    assert ledger.path.stat().st_ino == written.st_ino
    assert ledger.path.stat().st_mtime_ns == written.st_mtime_ns
    with ledger.locked() as state:
        state["live"].pop("s1")
    with ledger.locked() as state:
        assert state["live"] == {}

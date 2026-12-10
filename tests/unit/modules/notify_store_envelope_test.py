"""The store keeps each notice's condition envelope and its replay receipt across writers and pruning."""

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

import pytest

from heinzel import Notice, NoticeKind, ResolveWhen
from heinzel.modules.system.notify._store import MAX_NOTICES, Store

pytestmark = pytest.mark.unit


def notice(now, key, condition):
    return Notice(
        id=key,
        kind=NoticeKind.DOCTOR,
        title="degraded",
        body="",
        route="/doctor",
        command="hz system doctor",
        key=key,
        at=now,
        due=now,
        popup=False,
        resolve_when=condition,
    )


def test_concurrent_writers_keep_distinct_envelopes_and_receipts(tmp_path):
    now = datetime.now(UTC)

    def write(index):
        condition = ResolveWhen(checks_up=[f"sample: check{index}"])
        return Store(tmp_path).change_once(
            now, f"receipt-{index}", lambda rows: rows.append(notice(now, str(index), condition))
        )

    with ThreadPoolExecutor(max_workers=8) as pool:
        assert all(pool.map(write, range(24)))
    store = Store(tmp_path)
    assert {item.key: item.resolve_when.checks_up for item in store.read()} == {
        str(i): [f"sample: check{i}"] for i in range(24)
    }
    assert all(store.has_once(f"receipt-{i}") for i in range(24))


def test_pruning_retains_surviving_envelopes_and_replay_receipt(tmp_path):
    now = datetime.now(UTC)
    store = Store(tmp_path)
    condition = ResolveWhen(checks_up=["sample: network"])
    items = [notice(now - timedelta(days=31), "old", condition)] + [
        notice(now, str(i), condition) for i in range(MAX_NOTICES + 1)
    ]
    assert store.change_once(now, "receipt", lambda rows: rows.extend(items))
    restored = store.read()
    assert [item.key for item in restored] == [str(i) for i in range(1, MAX_NOTICES + 1)]
    assert all(item.resolve_when == condition for item in restored)
    assert store.has_once("receipt")
    assert store.change_once(now, "receipt", lambda rows: rows.clear())
    assert len(store.read()) == MAX_NOTICES


def test_age_pruning_removes_only_stale_envelope_below_capacity(tmp_path):
    now = datetime.now(UTC)
    store = Store(tmp_path)
    condition = ResolveWhen(checks_up=["sample: network"])
    stale = notice(now - timedelta(days=31), "stale", condition)
    fresh = notice(now, "fresh", condition)
    assert store.change_once(now, "receipt", lambda rows: rows.extend([stale, fresh]))
    restored = store.read()
    assert len(restored) < MAX_NOTICES
    assert [(item.key, item.resolve_when) for item in restored] == [("fresh", condition)]
    assert store.has_once("receipt")

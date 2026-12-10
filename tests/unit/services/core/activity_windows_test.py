"""The one-hour ring: integer milliseconds per closed slot, windows, warming up and overflow (ADR 0184)."""

import pytest

from heinzel.services.core._activity_ring import MAX_NAMES, OTHER, SLOT_SECONDS, SLOTS, Ring
from heinzel.spec._activity import MAX_BUCKETS, BucketKey

pytestmark = pytest.mark.unit

GITHUB = BucketKey("connector", "github", "heinzel-github")
KERNEL = BucketKey("internal", "hz kernel")


def _second(ring: Ring, at: float, work: list[tuple[BucketKey, float]], *, process: float | None = None) -> None:
    """One second of samples at `at`: each bucket's CPU seconds, and the process's (their sum unless given)."""
    total = sum(seconds for _, seconds in work) if process is None else process
    ring.record(at, [(key, "rest", seconds) for key, seconds in work], total, 1.0)


def test_a_window_right_after_start_says_how_much_it_covers() -> None:
    ring = Ring(start=100.0)
    for second in range(42):
        _second(ring, 100.0 + second, [(GITHUB, 0.5)])

    for seconds in (60, 300, 3600):
        window = ring.window(seconds, now=141.5)
        assert window.covered_seconds == 42
        assert window.cpu_percent == 50
        assert window.buckets[0].name == "github"
        assert window.buckets[0].plugin == "heinzel-github"
        assert window.buckets[0].share == 1


def test_the_minute_window_forgets_what_the_hour_keeps() -> None:
    ring = Ring(start=0.0)
    for second in range(120):
        _second(ring, float(second), [(GITHUB if second < 60 else KERNEL, 0.2)])

    minute = ring.window(60, now=119.5)
    hour = ring.window(3600, now=119.5)

    assert [bucket.name for bucket in minute.buckets] == ["hz kernel"]
    assert minute.covered_seconds == 60
    assert {bucket.name: bucket.share for bucket in hour.buckets} == {"github": 0.5, "hz kernel": 0.5}
    assert hour.cpu_percent == 20
    assert hour.covered_seconds == 120


def test_closed_slots_hold_integer_milliseconds_and_small_samples_add_up() -> None:
    ring = Ring(start=0.0)
    for tick in range(100):  # 0.3 ms ten times a second: each would round to nothing on its own
        ring.record(tick / 10, [(GITHUB, None, 0.0003)], 0.0003, 0.1)
    ring.record(SLOT_SECONDS + 0.5, [], 0.0, 0.1)  # opens the next slot and closes the first

    closed = ring._slots[0]
    assert closed is not None
    assert closed.closed
    assert all(isinstance(value, int) for value in closed.buckets.values())
    assert sum(closed.buckets.values()) == 30
    assert ring.window(60, now=SLOT_SECONDS + 0.5).cpu_percent == pytest.approx(30 / 10 / 10.1, abs=0.01)


def test_the_process_time_bounds_every_share() -> None:
    ring = Ring(start=0.0)
    _second(ring, 0.0, [(GITHUB, 0.6), (KERNEL, 0.6)], process=1.0)  # thread clocks a little ahead of the process

    window = ring.window(60, now=0.5)

    assert sum(bucket.share for bucket in window.buckets) == pytest.approx(1)
    assert window.heads[0].head == "rest"
    assert window.heads[0].share == 1


def test_a_credit_counts_in_the_total_and_its_bucket() -> None:
    ring = Ring(start=0.0)
    _second(ring, 0.0, [(KERNEL, 0.25)])
    ring.credit(0.5, BucketKey("job", "example:sync", "heinzel-example"), 0.75)

    window = ring.window(60, now=0.9)

    assert [(bucket.name, bucket.share) for bucket in window.buckets] == [("example:sync", 0.75), ("hz kernel", 0.25)]
    assert window.cpu_percent == 100


def test_a_slot_keeps_at_most_32_buckets_and_overflows_into_other() -> None:
    ring = Ring(start=0.0)
    keys = [BucketKey("library", f"library p{n}") for n in range(40)]
    _second(ring, 0.0, [(key, 0.01 * (n + 1)) for n, key in enumerate(keys)])

    buckets = ring.window(60, now=0.5).buckets

    assert len(buckets) == MAX_BUCKETS
    assert buckets[-1].name == OTHER.name
    assert sum(bucket.share for bucket in buckets) == pytest.approx(1, abs=0.01)


def test_a_window_over_many_slots_keeps_the_busiest_and_sums_the_rest() -> None:
    ring = Ring(start=0.0)
    for n in range(40):  # one new bucket every slot, each slot well under the per-slot limit
        _second(ring, float(n * SLOT_SECONDS), [(BucketKey("library", f"library p{n}"), 0.01 * (n + 1))])

    buckets = ring.window(3600, now=400.0).buckets

    assert len(buckets) == MAX_BUCKETS
    assert buckets[0].name == "library p39"
    assert buckets[-1].name == "other"


def test_names_beyond_256_go_to_other() -> None:
    ring = Ring(start=0.0)
    for n in range(MAX_NAMES + 10):
        ring.credit(float(n), BucketKey("library", f"library p{n}"), 0.001)

    assert len(ring._names) == MAX_NAMES
    assert ring.window(3600, now=float(MAX_NAMES + 10)).buckets[-1].name == "other"


def test_a_slot_an_hour_old_is_replaced_not_added() -> None:
    ring = Ring(start=0.0)
    _second(ring, 0.0, [(GITHUB, 1.0)])
    later = float(SLOTS * SLOT_SECONDS)
    _second(ring, later, [(KERNEL, 0.1)])

    window = ring.window(3600, now=later + 0.5)

    assert [bucket.name for bucket in window.buckets] == ["hz kernel"]
    assert window.covered_seconds == 1


def test_no_samples_is_an_empty_window() -> None:
    window = Ring(start=0.0).window(300, now=5.0)

    assert (window.covered_seconds, window.cpu_percent, window.buckets, window.heads) == (0, 0, [], [])

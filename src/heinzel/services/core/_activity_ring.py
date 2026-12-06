"""One hour of CPU time in ten-second slots, by bucket and head (ADR 0184).

A ring of 360 slots, each holding integer CPU milliseconds per bucket once it is closed; the open slot keeps fractions
of a second until then, so many small samples don't round away. A slot holds at most `MAX_BUCKETS` buckets and the
ring at most `MAX_NAMES` names; what is beyond either goes to `other`. Worst case about a megabyte.
"""

import threading
from dataclasses import dataclass, field

from heinzel.spec._activity import (
    MAX_BUCKETS,
    ActivityBucket,
    ActivityWindow,
    BucketKey,
    HeadName,
    HeadShare,
    WindowSeconds,
)

__all__ = ["MAX_NAMES", "OTHER", "SLOTS", "SLOT_SECONDS", "Ring"]

SLOT_SECONDS = 10
SLOTS = 360
MAX_NAMES = 256
OTHER = BucketKey("other", "other")
_OTHER_ID = 0


@dataclass(slots=True)
class _Slot:
    index: int
    covered: float = 0.0
    """Seconds of this slot the sampler saw."""
    total: float = 0.0
    """The process's CPU time, in seconds while open and in milliseconds once closed."""
    buckets: dict[int, float] = field(default_factory=dict[int, float])
    heads: dict[HeadName, float] = field(default_factory=dict[HeadName, float])
    closed: bool = False

    def close(self) -> None:
        if self.closed:
            return
        self.total = round(self.total * 1000)
        self.buckets = {key: round(value * 1000) for key, value in self.buckets.items()}
        self.heads = {key: round(value * 1000) for key, value in self.heads.items()}
        self.closed = True

    def milliseconds(self, value: float) -> float:
        return value if self.closed else value * 1000


class Ring:
    """CPU time by bucket and head over the last hour; `now` is seconds on a monotonic clock."""

    def __init__(self, start: float) -> None:
        self._start = start
        self._slots: list[_Slot | None] = [None] * SLOTS
        self._names: list[BucketKey] = [OTHER]
        self._ids: dict[BucketKey, int] = {OTHER: _OTHER_ID}
        self._lock = threading.Lock()

    def _slot(self, now: float) -> _Slot:
        index = max(0, int((now - self._start) // SLOT_SECONDS))
        slot = self._slots[index % SLOTS]
        if slot is None or slot.index != index:
            previous = self._slots[(index - 1) % SLOTS]
            if previous is not None:
                previous.close()
            slot = self._slots[index % SLOTS] = _Slot(index)
        return slot

    def _id(self, key: BucketKey) -> int:
        found = self._ids.get(key)
        if found is not None:
            return found
        if len(self._names) >= MAX_NAMES:
            return _OTHER_ID
        self._ids[key] = len(self._names)
        self._names.append(key)
        return self._ids[key]

    def _add(self, slot: _Slot, key: BucketKey, seconds: float) -> None:
        ident = self._id(key)
        if ident not in slot.buckets and len(slot.buckets) >= MAX_BUCKETS - 1:
            ident = _OTHER_ID
        slot.buckets[ident] = slot.buckets.get(ident, 0.0) + seconds

    def record(
        self,
        now: float,
        work: list[tuple[BucketKey, HeadName | None, float]],
        process_seconds: float,
        covered: float,
    ) -> None:
        """Add one sample: each bucket's CPU seconds with the head it ran for, and the process's CPU seconds.

        The process's time counts at least as much as the buckets, so no share exceeds the whole.
        """
        with self._lock:
            slot = self._slot(now)
            attributed = 0.0
            for key, head, seconds in work:
                if seconds <= 0:
                    continue
                attributed += seconds
                self._add(slot, key, seconds)
                if head is not None:
                    slot.heads[head] = slot.heads.get(head, 0.0) + seconds
            slot.total += max(process_seconds, attributed)
            slot.covered = min(SLOT_SECONDS, slot.covered + covered)

    def credit(self, now: float, key: BucketKey, seconds: float) -> None:
        """Add CPU time measured elsewhere (a job's child processes) to `key` and to the total."""
        if seconds <= 0:
            return
        with self._lock:
            slot = self._slot(now)
            self._add(slot, key, seconds)
            slot.total += seconds

    def window(self, seconds: WindowSeconds, now: float) -> ActivityWindow:
        """The last `seconds`: its CPU, the busiest buckets (beyond `MAX_BUCKETS` in `other`) and the heads."""
        with self._lock:
            current = max(0, int((now - self._start) // SLOT_SECONDS))
            covered = total = 0.0
            buckets: dict[int, float] = {}
            heads: dict[HeadName, float] = {}
            for index in range(max(0, current - seconds // SLOT_SECONDS + 1), current + 1):
                slot = self._slots[index % SLOTS]
                if slot is None or slot.index != index:
                    continue
                covered += slot.covered
                total += slot.milliseconds(slot.total)
                for key, value in slot.buckets.items():
                    buckets[key] = buckets.get(key, 0.0) + slot.milliseconds(value)
                for head, value in slot.heads.items():
                    heads[head] = heads.get(head, 0.0) + slot.milliseconds(value)
            names = list(self._names)
        covered = min(float(seconds), covered)
        return ActivityWindow(
            seconds=seconds,
            covered_seconds=round(covered, 1),
            cpu_percent=_percent(total, covered),
            buckets=_buckets(buckets, names, total, covered),
            heads=[
                HeadShare(head=head, cpu_percent=_percent(value, covered), share=_share(value, total))
                for head, value in sorted(heads.items(), key=lambda item: -item[1])
                if value > 0
            ],
        )


def _percent(milliseconds: float, covered: float) -> float:
    return round(milliseconds / 10 / covered, 2) if covered > 0 else 0.0


def _share(milliseconds: float, total: float) -> float:
    return round(min(1.0, milliseconds / total), 4) if total > 0 else 0.0


def _buckets(found: dict[int, float], names: list[BucketKey], total: float, covered: float) -> list[ActivityBucket]:
    ordered = sorted(((value, ident) for ident, value in found.items() if value > 0 and ident), reverse=True)
    other = found.get(_OTHER_ID, 0.0)
    if len(ordered) + (other > 0) > MAX_BUCKETS:
        other += sum(value for value, _ in ordered[MAX_BUCKETS - 1 :])
        ordered = ordered[: MAX_BUCKETS - 1]
    rows = [(names[ident], value) for value, ident in ordered]
    if other > 0:
        rows.append((OTHER, other))
    return [
        ActivityBucket(
            kind=key.kind,
            name=key.name,
            plugin=key.plugin,
            cpu_percent=_percent(value, covered),
            share=_share(value, total),
        )
        for key, value in rows
    ]

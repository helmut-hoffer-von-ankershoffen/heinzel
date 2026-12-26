"""Which devices a notice still has to reach: claimed before it is sent, and tried again when the relay took none.

A file of its own, which no published hz has loaded (ADR 0180).
"""

import json
from collections.abc import Mapping, MutableMapping
from datetime import datetime, timedelta

from heinzel import Delivery, Notice

AGAIN = timedelta(minutes=5)
"""How long after a push the relay did not take the next try comes."""
FOLLOWS = timedelta(minutes=5)
"""How long after the computer popped a notice up the phone still gets it: both happen in one run of the job."""


def is_open(notice: Notice, now: datetime, window: timedelta) -> bool:
    """Whether a push of it can still be due; asked first, so that no old notice costs a look at the ledger."""
    if not notice.popup or notice.resolved_at is not None or (notice.expires is not None and now >= notice.expires):
        return False
    return notice.due <= now and now - max(notice.due, notice.delivered_at or notice.due) <= window + FOLLOWS


def claim(
    sent: MutableMapping[str, str], notice: Notice, platforms: Mapping[str, str], now: datetime, window: timedelta
) -> list[str]:
    """The devices that `notice` goes to now, noted before it is sent; `platforms` names each device's platform.

    A device gets it again only when the relay said that it did not take it. If hz ended in between, nobody knows, and
    once is better than twice.
    """
    if notice.delivered_by not in {None, Delivery.DAEMON}:
        return []  # read in an app
    popped_up = notice.delivered_by is Delivery.DAEMON
    here = [device for device, platform in platforms.items() if not (popped_up and platform == "macos")]
    if (before := sent.get(notice.id)) is not None:
        entry = json.loads(before)
        at = _again(entry, now, window)
        chosen = [device for device in here if device in entry.get("failed", [])]
        if at is None or now < at or not chosen:
            return []
        sent[notice.id] = json.dumps({key: entry[key] for key in ("at", "devices")})
        return chosen
    if not here or not _comes_now(notice, now, window):
        return []
    sent[notice.id] = json.dumps({"at": now.isoformat(), "devices": here})
    return here


def not_taken(sent: MutableMapping[str, str], notice_id: str, devices: list[str], now: datetime) -> None:
    """Note that the relay did not take `notice_id` for `devices`, so that it is tried again."""
    if devices and notice_id in sent:
        entry = json.loads(sent[notice_id])
        sent[notice_id] = json.dumps(entry | {"failed": devices, "tried": now.isoformat()})


def again_at(sent: Mapping[str, str], now: datetime, window: timedelta) -> datetime | None:
    """When the next push the relay did not take is tried again; None when none waits for that."""
    moments = [at for entry in map(json.loads, sent.values()) if (at := _again(entry, now, window)) is not None]
    return min((at for at in moments if at > now), default=None)


def _comes_now(notice: Notice, now: datetime, window: timedelta) -> bool:
    """Whether its first push may go now.

    What the computer popped up a moment ago goes to the phone too, however long ago its time came: a notice held
    overnight is shown there first, and so is one whose time passed while the computer slept.
    """
    if notice.delivered_at is not None:
        return timedelta(0) <= now - notice.delivered_at <= FOLLOWS
    return now - window <= notice.due <= now


def _again(entry: Mapping[str, object], now: datetime, window: timedelta) -> datetime | None:
    """When a claim is tried again; None when the relay took it, or when its hour is over."""
    if not entry.get("failed"):
        return None
    at, end = datetime.fromisoformat(str(entry["tried"])) + AGAIN, datetime.fromisoformat(str(entry["at"])) + window
    return at if max(at, now) <= end else None

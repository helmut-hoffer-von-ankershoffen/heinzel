"""Which devices a notice still has to reach: claimed before it is sent, and tried again when the relay took none.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.system.notify._text",
]

import json
from collections.abc import Mapping, MutableMapping
from datetime import datetime, timedelta
from typing import Any

from heinzel import Delivery, Notice
from heinzel.modules.system.notify._text import silent

AGAIN = timedelta(minutes=5)
"""How long after a push the relay did not take the next try comes."""
FOLLOWS = timedelta(minutes=5)
"""How long after the computer popped a notice up the phone still gets it: both happen in one run of the job."""
ANSWERS = timedelta(minutes=2)
"""How long the relay may take; after it, a claim without an answer is one hz ended in the middle of."""
LATE = timedelta(hours=12)
"""How late a notice still goes to a phone it was ordered for: as late as it would come here (`_service.STALE`)."""


def is_open(notice: Notice, now: datetime, window: timedelta) -> bool:
    """Whether a push of it can still be due; asked first, so that no old notice costs a look at the ledger."""
    if not notice.popup or notice.resolved_at is not None or (notice.expires is not None and now >= notice.expires):
        return False
    window = _window(notice, window)
    return notice.due <= now and now - max(notice.due, notice.delivered_at or notice.due) <= window + FOLLOWS


def is_there(notice: Notice, claimed: str | None, now: datetime, window: timedelta, *, wanted: bool) -> bool:
    """Whether a device has it, or gets its first push now, as `claim` decides it; `claimed` is its line in the ledger.

    `wanted`: its person wants pushes of this kind. A silent one never goes: it would make a phone ring.
    """
    if claimed is not None:
        return not as_it_went(notice, claimed, now).get("failed")
    return wanted and not silent(notice) and is_open(notice, now, window) and _comes_now(notice, now, window)


def seen(notice: Notice) -> bool:
    """Whether it was seen in an app, so that a device needs it no more.

    An explicit phone delivery waits until its person did something with it: an open page may stand there alone.
    """
    return notice.delivered_by not in {None, Delivery.DAEMON} and (
        notice.where not in {"phone", "both"} or notice.resolved_at is not None
    )


def claim(
    sent: MutableMapping[str, str], notice: Notice, platforms: Mapping[str, str], now: datetime, window: timedelta
) -> list[str]:
    """The devices that `notice` goes to now, noted before it is sent; `platforms` names each device's platform.

    A device gets it again only when the relay said that it did not take it. If hz ended in between, nobody knows: once
    is better than twice, except for a notice its person ordered for the phone, where twice is better than never.
    """
    if seen(notice):
        return []
    unwanted = {"phone": {"macos"}, "here": {"ios"}}.get(notice.where or "", set[str]())
    if notice.delivered_by is Delivery.DAEMON:
        unwanted |= {"macos"}  # it stands on the computer already
    here = [device for device, platform in platforms.items() if platform not in unwanted]
    if (before := sent.get(notice.id)) is not None:
        entry = as_it_went(notice, before, now)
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


def answered(sent: MutableMapping[str, str], notice_id: str, refused: list[str], now: datetime) -> None:
    """Note that every push of `notice_id` had an answer; for the devices in `refused` it is tried again."""
    if notice_id in sent:
        entry = json.loads(sent[notice_id]) | {"answered": True}
        sent[notice_id] = json.dumps(entry | ({"failed": refused, "tried": now.isoformat()} if refused else {}))


def as_it_went(notice: Notice, claimed: str, now: datetime) -> dict[str, Any]:
    """The claim of `notice`; one that never had an answer counts as refused when the phone was ordered."""
    entry: dict[str, Any] = json.loads(claimed)
    lost = "answered" not in entry and now - datetime.fromisoformat(str(entry["at"])) >= ANSWERS
    if lost and notice.where in {"phone", "both"}:
        return entry | {"failed": entry["devices"], "tried": entry["at"]}
    return entry


def again_at(sent: Mapping[str, str], now: datetime, window: timedelta) -> datetime | None:
    """When the next push the relay did not take is tried again; None when none waits for that."""
    entries = [json.loads(each) for each in sent.values()]
    moments = [at for entry in entries if (at := _again(entry, now, window)) is not None]
    moments += [datetime.fromisoformat(str(each["at"])) + ANSWERS for each in entries if "answered" not in each]
    return min((at for at in moments if at > now), default=None)


def _window(notice: Notice, window: timedelta) -> timedelta:
    return LATE if notice.where in {"phone", "both"} else window


def _comes_now(notice: Notice, now: datetime, window: timedelta) -> bool:
    """Whether its first push may go now.

    What the computer popped up a moment ago goes to the phone too, however long ago its time came: a notice held
    overnight is shown there first, and so is one whose time passed while the computer slept. One that was ordered for
    the phone goes there whatever happened here.
    """
    ordered = notice.where in {"phone", "both"}
    if notice.delivered_at is not None and not ordered:
        return timedelta(0) <= now - notice.delivered_at <= FOLLOWS
    return now - _window(notice, window) <= notice.due <= now


def _again(entry: Mapping[str, object], now: datetime, window: timedelta) -> datetime | None:
    """When a claim is tried again; None when the relay took it, or when its hour is over."""
    if not entry.get("failed"):
        return None
    at, end = datetime.fromisoformat(str(entry["tried"])) + AGAIN, datetime.fromisoformat(str(entry["at"])) + window
    return at if max(at, now) <= end else None

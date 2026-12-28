"""What a push carries (ADR 0176): the notice as the device reads it, cut to fit, with its grant (ADR 0181)."""

__lazy_modules__ = [
    "heinzel.modules.system.notify._policy",
]

import json
import logging
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING

from heinzel import Notice, NoticeKind
from heinzel.kernel._logging import get_logger, log_event
from heinzel.modules.system.notify._policy import ALERTS, order_of

if TYPE_CHECKING:
    from heinzel.services.core._attention import CountdownAlert

_EVENTS = get_logger("system.notify")

MAX_PAYLOAD = 2600
"""Bytes of a payload before sealing: sealed and in base64url it stays under the relay's 3,600 and APNs' 4 KB."""
CHAT_ROUTE = "/heinzel?chat="


def is_alert(notice: Notice) -> bool:
    """Whether its person asked to be alerted to it (ADR 0245): then it counts as important on the phone."""
    return (order_of(notice) or "").startswith(ALERTS)


def actions(notice: Notice) -> list[str]:
    """What a notification offers: `reply` in a Heinzel chat, `decide` for a draft to approve; nothing else.

    An alert offers nothing: its answers are on its own screen, and none is a word in the chat (ADR 0245).
    """
    if is_alert(notice):
        return []
    if notice.route.startswith(CHAT_ROUTE):
        return ["reply"]
    if notice.kind is NoticeKind.DRAFT:
        return ["decide"]
    return []


@dataclass(frozen=True, slots=True)
class GrantOffer:
    """What one device's copy of a notice adds so it can act from the background (ADR 0176, amended by 0181).

    `fields` go into the sealed payload (`grant`, and for a decision `digest`, `direct` and `terms`); `keep` records
    the grant once the payload is final, with whether it stayed `direct` (its terms fit).
    """

    fields: dict[str, object]
    keep: Callable[[bool], None]


def no_offer(_notice: Notice, _device: object) -> GrantOffer | None:
    """No grant: the notice opens the app."""
    return None


def payload(notice: Notice, route: str, now: datetime, extra: Mapping[str, object] | None = None) -> bytes:
    """A notice as the device reads it, at most `MAX_PAYLOAD` bytes: the body is cut to fit.

    `at` (Unix seconds) lets the device drop a stale or replayed notice: older than APNs' 12-hour expiry.
    """
    return fitted(notice, route, now, extra)[0]


def fitted(notice: Notice, route: str, now: datetime, extra: Mapping[str, object] | None = None) -> tuple[bytes, bool]:
    """The payload with `extra`, and whether its `terms` stayed: cut the body first, then drop the terms.

    Terms are never cut: they go whole or not at all, and without them the notice isn't `direct`.

    Raises:
        ValueError: If the payload doesn't fit even with an empty body and no terms.
    """
    value: dict[str, object] = {
        "v": 1,
        "type": "notice",
        "at": int(now.timestamp()),
        "id": notice.id,
        "kind": notice.kind.value,
        "title": notice.title[:200],
        "body": notice.body,
        "route": route[:1000],
        "heinzel": notice.helper.name if notice.helper is not None else None,
        "actions": actions(notice),
        **({"important": True} if is_alert(notice) else {}),
        **({"sound": True} if notice.with_sound else {}),  # nothing is pushed in quiet mode
        **(extra or {}),
    }
    body = notice.body
    while True:
        data = json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode()
        over = len(data) - MAX_PAYLOAD
        if over <= 0:
            return data, "terms" in value
        if not body and "terms" in value:
            del value["terms"]
            value["direct"] = False
            continue
        if not body:
            msg = "A push payload doesn't fit even without its body"
            raise ValueError(msg)
        body = body[: max(0, len(body) - max(over // 2, 1) - 1)]
        value["body"] = body + "…"


def countdown_payload(alert: "CountdownAlert", now: datetime) -> bytes:
    """One countdown step as a device reads it: a notice, so an app that knows nothing of steps shows its line.

    `countdown` names the step the phone may have scheduled itself, so its extension rings it only once.
    """
    value: dict[str, object] = {
        "v": 1,
        "type": "notice",
        "at": int(now.timestamp()),
        "id": f"countdown-{alert.object}-{alert.offset}",
        "kind": NoticeKind.CALENDAR.value,
        "title": alert.title[:200],
        "body": alert.body[:200],
        "route": "/",
        "actions": [],
        "countdown": {
            "object": alert.object,
            "offset": alert.offset,
            "due": alert.due,
            "sound": alert.sound,
            **({"urgent": True} if alert.urgent else {}),
        },
    }
    return json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode()


def clear_payload(ids: Sequence[str], now: datetime) -> bytes:
    """A request to remove these notices from Notification Center."""
    value = {"v": 1, "type": "clear", "at": int(now.timestamp()), "ids": list(ids)}
    return json.dumps(value, separators=(",", ":")).encode()


def device_plaintext(notice: Notice, route: str, now: datetime, offer: GrantOffer | None) -> bytes | None:
    """One device's payload; its grant is kept once the payload is final, else it goes without one.

    None: not even the plain payload can be built.
    """
    if offer is not None:
        try:
            plaintext, direct = fitted(notice, route, now, offer.fields)
            offer.keep(direct)
        except Exception as exc:  # noqa: BLE001 - isolation boundary: without a grant the notice opens the app
            log_event(_EVENTS, "notify.push.ungranted", level=logging.WARNING, problem=type(exc).__name__)
        else:
            return plaintext
    try:
        return fitted(notice, route, now)[0]
    except ValueError:
        log_event(_EVENTS, "notify.push.unbuilt", level=logging.WARNING, problem="ValueError")
        return None

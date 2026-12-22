"""GitHub's limit for requests without a login, shared by every part of hz on this computer.

GitHub's API answers 60 requests an hour without a login, per address: every Mac behind one router shares them. Once
they are used up, asking again helps nobody. So whoever is refused notes when GitHub answers again, and until then no
part of hz asks without a login; each says when it goes on. Standard library only: the desktop installer and the update
checks both read it, in processes of their own.
"""

import json
import os
import secrets
import time
from collections.abc import Mapping
from contextlib import suppress
from http import HTTPStatus
from pathlib import Path

import platformdirs

from heinzel.spec._config import APP_NAME

FILENAME = "github-limit.json"
USED_UP = "GitHub's limit for requests without a login is used up on this network."
LONGEST = 3660.0
"""The limit counts an hour, so no wait is longer; a wrong clock or answer never stops hz for good."""
UNNAMED = 900.0
"""How long to wait when GitHub refuses without saying until when."""


def _path() -> Path:
    folder = os.environ.get("HZ_CACHE_DIR")
    return (Path(folder).expanduser() if folder else platformdirs.user_cache_path(APP_NAME)) / FILENAME


def waits_until(now: float | None = None) -> float | None:
    """When GitHub answers requests without a login again, in seconds since 1970; None when it does now."""
    now = time.time() if now is None else now
    try:
        until = float(json.loads(_path().read_text(encoding="utf-8"))["until"])
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return until if now < until <= now + LONGEST else None


def refused(status: int, headers: Mapping[str, str] | None, now: float | None = None) -> float | None:
    """Note a refusal for the limit and answer until when to wait; None when `status` and `headers` say another reason.

    403 is also GitHub's answer to a missing permission: only a used-up count or a `Retry-After` makes it the limit.
    """
    now = time.time() if now is None else now
    found = headers or {}
    remaining, reset = found.get("X-RateLimit-Remaining"), found.get("X-RateLimit-Reset")
    retry = found.get("Retry-After")
    limited = status == HTTPStatus.TOO_MANY_REQUESTS or (
        status == HTTPStatus.FORBIDDEN and (remaining == "0" or retry is not None)
    )
    if not limited:
        return None
    if retry is not None and retry.isdigit():
        until = now + int(retry)
    elif reset is not None and reset.isdigit():
        until = float(reset)
    else:
        until = now + UNNAMED
    until = min(max(until, now + 1), now + LONGEST)
    _write(until)
    return until


def _write(until: float) -> None:
    path = _path()
    partial = path.with_name(f".{path.name}.{secrets.token_hex(8)}")
    with suppress(OSError):  # an unwritable cache only costs the next refusal
        path.parent.mkdir(parents=True, exist_ok=True)
        partial.write_text(json.dumps({"until": until}), encoding="utf-8")
        partial.replace(path)


def clock(until: float) -> str:
    """`until` as a person reads it: the hour and minute here, with the day when that isn't today."""
    at = time.localtime(until)
    today = at[:3] == time.localtime()[:3]
    return time.strftime("%H:%M" if today else "%H:%M on %Y-%m-%d", at)


def sentence(until: float) -> str:
    """Why hz asks GitHub nothing now, and when it goes on."""
    return f"{USED_UP} hz asks again by itself after {clock(until)}."

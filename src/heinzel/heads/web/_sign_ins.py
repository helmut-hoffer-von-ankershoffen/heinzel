"""The sign-in links this server takes, each until a person removes a device it signed in (ADR 0046).

`hz ui serve` makes one session token per process, and whoever opens its link signs in with it. A page keeps that token
beside the device token it pairs for, so removing the device alone left the page signed in. Here a token knows the
devices whose pages hold it: the page that pairs, or is paired already, says so. Once one of them is removed the token
is refused at once, and what was opened with it ends (`_removed`). The other pages that shared it fall back to their own
device token, as after a restart; the next link has a new token.

A device that merely went unused is taken off its links. The others on them go on; a link nobody else is on ends.

So that few share one, a link made to be handed on (`hz ui open`, Copy sign-in link) gets a token of its own. It also
ends with the devices of the page that made it.

Only a digest of a token is kept, but for the one the next link shows. A restart hands the list on (`_resume`), so a
removal still counts after it.
"""

import contextlib
import hashlib
import math
import secrets
import threading
import time
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from typing import Protocol

from heinzel.heads._kit import SessionKey
from heinzel.heads.web._removed import TRUST_SECONDS
from heinzel.kernel import HeinzelError
from heinzel.services.core._paired_devices import PairedRecord, Standing

type Handed = tuple[str, tuple[str, ...]]
"""A link as a restart hands it on: its token's digest and the devices whose pages hold it."""

NOTE_SECONDS = 3600.0
MAX_LINKS = 50
"""Links kept at once; beyond it the oldest that signed nobody in goes, then the oldest."""


KEY_LENGTH = 64
"""A digest's length, which no device id has."""


def key_of(token: str) -> str:
    """What is kept of a token: its digest."""
    return hashlib.sha256(token.encode()).hexdigest()


class Paired(Protocol):
    """What the links ask of the paired devices (`Devices`)."""

    def standing(self, device_id: str, /) -> Standing: ...

    def used(self, device_id: str, /) -> None: ...

    def paired(self) -> Sequence[PairedRecord]: ...


@dataclass(slots=True)
class _Link:
    devices: set[str] = field(default_factory=set[str])
    seen: float = 0.0
    """When its devices were last known to be paired; how long a store that can't be read is given."""
    noted: float = -math.inf
    """When its use was last noted as its device's."""


class SignIns:
    """The links of one server, by the digest of their token."""

    def __init__(
        self,
        token: str,
        devices: Paired,
        *,
        handed: Iterable[Handed] | None = (),
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        """Take `token` and the links a restart handed on.

        `handed` is None when an older hz handed `token` on without saying who holds it: then it may be any of the
        paired devices, and it ends with the first of them that is removed.
        """
        self._devices, self._clock = devices, clock
        self._lock = threading.Lock()
        self._token = token
        self._links: dict[str, _Link] = {key: _Link(set(devices), clock()) for key, devices in handed or ()}
        self._links.setdefault(key_of(token), _Link(seen=clock()))
        if handed is None:
            self._links[key_of(token)].devices |= self._paired_now()

    def _paired_now(self) -> set[str]:
        """Every device whose pairing stands; one that went unused before holds nothing."""
        ids = {device.id for device in self._devices.paired()}
        with contextlib.suppress(HeinzelError, OSError):
            return {device for device in ids if self._devices.standing(device) == "paired"}
        return ids

    def current(self) -> str:
        """The token this computer's own app and commands sign in with; a new one once a device's removal ended it."""
        if not self._stands(key_of(self._token), default=True):
            with self._lock:
                self._token = secrets.token_urlsafe(32)
                self._links[key_of(self._token)] = _Link(seen=self._clock())
        return self._token

    def new(self, by: str | None = None) -> str:
        """A token for a link that is handed on; it also ends with the devices that hold `by`, the page that made it."""
        token = secrets.token_urlsafe(32)
        with self._lock:
            made = self._links.get(by) if by is not None else None
            self._links[key_of(token)] = _Link(set(made.devices) if made is not None else set(), self._clock())
            while len(self._links) > MAX_LINKS:
                others = [key for key in self._links if key != key_of(self._token)]
                del self._links[next((key for key in others if not self._links[key].devices), others[0])]
        return token

    def accept(self, presented: str) -> SessionKey | None:
        """The session `presented` opens, or None: unknown, or a device it signed in was removed."""
        key = key_of(presented)  # a digest of 256 random bits: finding it tells a guesser nothing about the token
        if not self._stands(key, default=False):
            return None
        self._note(key)
        return SessionKey(key)

    def _note(self, key: str) -> None:
        """Note the use as its device's, now and then: an app that calls with its session never shows its device token.

        Not when several share the session; then their pages say who they are.
        """
        with self._lock:
            link, now = self._links.get(key), self._clock()
            if link is None or len(link.devices) != 1 or now - link.noted < NOTE_SECONDS:
                return
            link.noted = now
            [device] = link.devices
        with contextlib.suppress(HeinzelError, OSError):
            self._devices.used(device)

    def holds(self, key: str, device: str) -> None:
        """Note that `device`'s page holds the session `key`: it ends with that device."""
        with self._lock:
            if (link := self._links.get(key)) is not None:
                link.devices.add(device)

    def device_of(self, key: str) -> str | None:
        """The one device whose page holds the session `key`; None when nobody said so, or several share it."""
        with self._lock:
            link = self._links.get(key)
            return next(iter(link.devices)) if link is not None and len(link.devices) == 1 else None

    def still(self, key: str) -> bool:
        """Whether the session `key` still stands; raises what reading the paired devices raises."""
        with self._lock:
            link = self._links.get(key)
            devices = tuple(link.devices) if link is not None else ()
        if link is None:
            return False
        found = {device: self._devices.standing(device) for device in devices}
        if "gone" in found.values():
            with self._lock:
                self._links.pop(key, None)
            return False
        link.seen = self._clock()
        return self._leave(key, {device for device, standing in found.items() if standing == "unused"})

    def _leave(self, key: str, unused: set[str]) -> bool:
        """Take devices that went unused off the link `key`; whether it still stands, for the others on it."""
        with self._lock:
            link = self._links.get(key)
            if link is None or not unused & link.devices:
                return link is not None
            link.devices -= unused
            if not link.devices:
                del self._links[key]
            return bool(link.devices)

    def untie(self, unused: set[str]) -> None:
        """Take devices off every link, before their records go: a missing one means that a person removed it."""
        for key in list(self._links):
            self._leave(key, unused)

    def _stands(self, key: str, *, default: bool) -> bool:
        """As `still`, for a request: a store that can't be read counts as before for `TRUST_SECONDS`, then as no."""
        try:
            return self.still(key)
        except (HeinzelError, OSError):
            link = self._links.get(key)
            return default or (link is not None and self._clock() - link.seen < TRUST_SECONDS)

    def handover(self) -> list[Handed]:
        """The links for the process that takes over, newest last: the first ones go when there is no room for all.

        The current one comes last of all. Its token is handed on in any case, so who holds it must be too.
        """
        own = key_of(self._token)
        with self._lock:
            keys = [*(key for key in self._links if key != own), *([own] if own in self._links else [])]
            return [(key, tuple(sorted(self._links[key].devices))) for key in keys]


__all__ = ["KEY_LENGTH", "MAX_LINKS", "Handed", "SignIns", "key_of"]

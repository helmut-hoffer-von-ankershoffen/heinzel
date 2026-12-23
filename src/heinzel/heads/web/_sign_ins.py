"""The sign-in links this server takes, each until a person removes a device it signed in (ADR 0046).

`hz ui serve` makes one session token per process, and whoever opens its link signs in with it. A page keeps that token
beside the device token it pairs for, so removing the device alone left the page signed in. Here a token knows the
devices whose pages hold it: the page that pairs, or is paired already, says so. Once one of them is removed the token
is refused at once, and what was opened with it ends (`_removed`). The other pages that shared it fall back to their own
device token, as after a restart; the next link has a new token.

A device that merely went unused is taken off its links. The others on them go on; a link nobody else is on ends.

So that few share one, a link made to be handed on (`hz ui open`, Copy sign-in link) gets a token of its own. It also
ends with the devices of the page that made it. A link nobody paired with yet is access that no list shows, and it may
be copied into any message: it ends after an hour, with a restart, and with `hz ui serve --revoke all`. Only this
server's own token, which its own computer's app and commands ask for, stands without a device.

Only a digest of a token is kept, but for the one the next link shows. A restart hands the list on (`_resume`), so a
removal still counts after it. A version that hands on no list gets a new token instead: paired pages go on with their
own device token, the Mac app asks for the new one, and a page that never paired needs a new link once.
"""

import contextlib
import hashlib
import math
import secrets
import threading
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from typing import Protocol

from heinzel.heads._kit import SessionKey
from heinzel.heads.web._removed import TRUST_SECONDS
from heinzel.kernel import HeinzelError
from heinzel.services.core._paired_devices import UNREADABLE, DevicesUnavailableError, Standing

type Handed = tuple[str, tuple[str, ...], tuple[str, ...]]
"""A link as a restart hands it on: its token's digest, the devices that hold it and those of the page that made it."""

NOTE_SECONDS = 3600.0
UNHELD_SECONDS = 3600.0
"""How long a link stands that nobody paired with."""
MAX_LINKS = 50
"""Links kept at once. Beyond it the oldest nobody holds goes, else the oldest whose devices all hold another one."""
FULL = (
    f"{MAX_LINKS} devices are signed in with links of their own, and there is no room for one more. Remove those you "
    "no longer use: `hz ui serve --devices` lists them."
)


def _elapsed() -> float:
    """Seconds that also count while the computer sleeps, whatever its clock is set to."""
    return time.clock_gettime(getattr(time, "CLOCK_BOOTTIME", time.CLOCK_MONOTONIC))


KEY_LENGTH = 64
"""A digest's length, which no device id has."""


def key_of(token: str) -> str:
    """What is kept of a token: its digest."""
    return hashlib.sha256(token.encode()).hexdigest()


class Paired(Protocol):
    """What the links ask of the paired devices (`Devices`)."""

    def standing(self, device_ids: Iterable[str], /) -> dict[str, Standing]: ...

    def used(self, device_id: str, /) -> None: ...

    def links_ended(self) -> str: ...


@dataclass(slots=True)
class _Link:
    made: float
    devices: set[str] = field(default_factory=set[str])
    """Those whose page holds it."""
    makers: set[str] = field(default_factory=set[str])
    """Those whose page made it: it ends with them too, but holding it is another matter."""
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
        clock: Callable[[], float] = _elapsed,
    ) -> None:
        """Take `token` and the links a restart handed on; `token` is what they and this server begin with.

        A token is taken over only when the restart says who holds it. `handed` is None when an older hz handed it on
        without: then nobody can say whom it signed in, or whether that device was removed, so a new one takes its
        place. While the store can't be read at the start, the same goes for a link that names no device.
        """
        self._devices, self._clock = devices, clock
        self._lock = threading.Lock()
        now, given = clock(), None if handed is None else tuple(handed)
        links = {key: _Link(now, set(held), set(makers), seen=now) for key, held, makers in given or ()}
        self._ended: str | None = None
        """What the store said when all links were last ended by `--revoke all`; None before it could be read."""
        try:
            self._ended = devices.links_ended()
        except (HeinzelError, OSError):
            links = {key: link for key, link in links.items() if link.devices}
        if given is None or (given and key_of(token) not in links):
            token = secrets.token_urlsafe(32)
        self.token = self._token = token
        """What this server begins with; `current` is what it signs in with now."""
        links.setdefault(key_of(token), _Link(now, seen=now))
        self._links = links

    def current(self) -> str:
        """The token this computer's own app and commands sign in with; a new one once a device's removal ended it."""
        if not self._stands(key_of(self._token), default=True):
            with self._lock:
                self._token = secrets.token_urlsafe(32)
                self._links[key_of(self._token)] = _Link(self._clock(), seen=self._clock())
        return self._token

    def new(self, by: str | None = None) -> str:
        """A token for a link that is handed on; it also ends with the devices that hold `by`, the page that made it.

        Raises:
            HeinzelError: If there is no room for one more.
        """
        token, now = secrets.token_urlsafe(32), self._clock()
        with self._lock:
            for key in [key for key, link in self._links.items() if self._over(key, link)]:
                del self._links[key]
            if len(self._links) >= MAX_LINKS:
                del self._links[self._spare()]
            maker = self._links.get(by) if by is not None else None
            makers = maker.devices | maker.makers if maker is not None else set[str]()
            self._links[key_of(token)] = _Link(now, makers=makers, seen=now)
        return token

    def _over(self, key: str, link: _Link) -> bool:
        """Whether nobody paired with this link in its hour."""
        return not link.devices and key != key_of(self._token) and self._clock() - link.made >= UNHELD_SECONDS

    def _spare(self) -> str:
        """The link that makes room for another.

        Raises:
            HeinzelError: If each is the only one of some device.
        """
        own = key_of(self._token)
        keys = [key for key in self._links if key != own]
        if (unheld := next((key for key in keys if not self._links[key].devices), None)) is not None:
            return unheld
        spare, elsewhere = None, set(self._links[own].devices) if own in self._links else set[str]()
        for key in reversed(keys):  # the newest first, so the oldest that can go is found last
            if self._links[key].devices <= elsewhere:
                spare = key
            elsewhere |= self._links[key].devices
        if spare is None:
            raise HeinzelError(FULL)
        return spare

    def accept(self, presented: str) -> SessionKey | None:
        """The session `presented` opens, or None: unknown, ended, or a device it signed in was removed.

        While the paired devices can't be read, one of ours raises `DevicesUnavailableError` after half a minute.
        """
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
        self._end_unheld(self._devices.links_ended())
        with self._lock:
            link = self._links.get(key)
            devices = link.devices | link.makers if link is not None else set[str]()
        if link is None:
            return False
        found = self._devices.standing(devices)
        if "gone" in found.values() or self._over(key, link):
            with self._lock:
                self._links.pop(key, None)
            return False
        link.seen = self._clock()
        return self._leave(key, {device for device, standing in found.items() if standing == "unused"})

    def _end_unheld(self, ended: str) -> None:
        """End the links nobody paired with, this server's own too, once a person removed all devices.

        When the store couldn't be read before, nobody knows whether that was since the start: then they end as well.
        """
        with self._lock:
            if ended != (self._ended or ""):
                self._links = {key: link for key, link in self._links.items() if link.devices}
            self._ended = ended

    def _leave(self, key: str, unused: set[str]) -> bool:
        """Take devices that went unused off the link `key`; whether it still stands, for the others on it."""
        with self._lock:
            link = self._links.get(key)
            if link is None:
                return False
            link.makers -= unused
            if not unused & link.devices:
                return True
            link.devices -= unused
            if not link.devices:
                del self._links[key]
            return bool(link.devices)

    def untie(self, unused: set[str]) -> None:
        """Take devices off every link, before their records go: a missing one means that a person removed it."""
        for key in list(self._links):
            self._leave(key, unused)

    def _stands(self, key: str, *, default: bool) -> bool:
        """As `still`, for a request: a store that can't be read counts as before for `TRUST_SECONDS`.

        Raises:
            DevicesUnavailableError: If it still can't be read then: this is one of our links, and nobody can say more.
        """
        try:
            return self.still(key)
        except (HeinzelError, OSError) as exc:
            link = self._links.get(key)
            if default or link is None or self._clock() - link.seen < TRUST_SECONDS:
                return default or link is not None
            raise DevicesUnavailableError(UNREADABLE) from exc

    def handover(self) -> list[Handed]:
        """The links somebody holds for the process that takes over: the first ones go when there is no room for all.

        The current one comes last of all. Its token is handed on in any case, so who holds it must be too.
        """
        own = key_of(self._token)
        with self._lock:
            links = [(key, link) for key, link in self._links.items() if key != own and link.devices]
            links += [(own, self._links[own])] if own in self._links else []
            return [(key, tuple(sorted(link.devices)), tuple(sorted(link.makers))) for key, link in links]


__all__ = ["FULL", "KEY_LENGTH", "MAX_LINKS", "Handed", "SignIns", "key_of"]

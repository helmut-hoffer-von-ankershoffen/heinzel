"""Device tokens: an installed web app (a Dock icon) reopens without a new link from `hz ui serve` (ADR 0046).

`hz ui serve` still makes a session token per process and opens the browser with it in the URL fragment. With that
session
token, and only with it, the app asks for a device token once (`POST /api/_web/device`) and keeps it in its own
storage; afterwards any `hz ui serve` on the same fixed port accepts it as `Authorization: Bearer`. Only a SHA-256 of
each
token is kept, in the state directory (0700, the file 0600), with a name, when it was made and when it was last used.
`hz ui serve --devices` lists them, `hz ui serve --revoke ID` (or `all`) removes them, and the app can forget its
own.

A device token is 32 random bytes, so a plain SHA-256 is enough to make the stored file useless to whoever reads it;
lookups compare digests with `hmac.compare_digest`.
"""

__lazy_modules__ = [
    "heinzel.modules.system.client._state_directory",
    "heinzel.modules.system.client._widget_fence",
]

import contextlib
import fcntl
import hashlib
import hmac
import json
import os
import re
import secrets
from collections.abc import Callable, Generator, Iterable
from contextlib import contextmanager
from dataclasses import asdict
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Annotated

from pydantic import AwareDatetime, BaseModel, Field, TypeAdapter, ValidationError, model_validator

from heinzel.kernel import CurrentUser, HeinzelError, clean_text
from heinzel.modules.system.client._state_directory import private_directory
from heinzel.modules.system.client._widget_fence import FenceConflictError, FenceState, Receipt, Request, transition
from heinzel.modules.system.client._widget_records import (
    HEX_64_PATTERN,
    ReplacedCredential,
    WidgetCredential,
    WidgetFence,
    WidgetNotOpenedError,
    WidgetReceipt,
)
from heinzel.services.core._paired_devices import (
    UNREADABLE,
    UNUSED_FOR,
    DevicesUnavailableError,
    Standing,
    standing,
    stands,
)

PREFIX = "hzd_"
"""Device tokens start with this, so they are told apart from session tokens at a glance (and in a secret scan)."""
MAX_DEVICES = 100
MAX_STORE_BYTES = 256 * 1024
NAME_LIMIT = 60
LOOK_AGAIN = timedelta(days=1)
RENEWED_FOR = timedelta(days=3)
"""How long a widget credential lasts that the widget renewed itself."""
RENEWED_FROM = timedelta(days=2)
"""It is renewed once no more than this is left."""
RENEWED_UNOPENED = timedelta(days=14)
"""The page must have been open within this time: no renewed credential ends later than this after `last_used`."""
TOUCH_EVERY = timedelta(hours=1)
"""`last_used` is written at most this often, so every request doesn't rewrite the file."""
PRIVATE_DIR = 0o700
PRIVATE_FILE = 0o600
DEVICES_FILENAME = "devices.json"
LINKS_FILENAME = "links-ended"
MAX_EARLIER = 2
SHARED_SIGN_IN = "iCloud sign-in"
"""What the Mac app calls the sign-in it shares with the person's other devices (`CloudSignInPlan.deviceName`)."""


class Device(BaseModel):
    """A browser or installed app that may reopen the web app with its own token."""

    id: str = Field(description="Short identifier, for `hz ui serve --revoke`.")
    name: str = Field(description="What the app called itself, e.g. `Chrome on macOS (installed)`.")
    created: AwareDatetime = Field(description="When it was paired.")
    last_used: AwareDatetime = Field(description="When it was last used, to the hour.")
    sha256: str = Field(pattern=HEX_64_PATTERN, description="SHA-256 of the token; the token itself is never stored.")
    widget: WidgetCredential | None = None
    widget_fence: WidgetFence | None = None
    earlier: list[Annotated[str, Field(pattern=HEX_64_PATTERN)]] = Field(
        default_factory=list,
        max_length=MAX_EARLIER,
        description="SHA-256 of the keys it had before its last renewal, until whoever renewed it lets them go.",
    )

    unused_since: AwareDatetime | None = Field(
        default=None, description="When a look first found its pairing ended unused; it goes at one a day later."
    )

    def opened_by(self, sha256: str) -> bool:
        """Whether this is the digest of a key of this device."""
        return any(hmac.compare_digest(key, sha256) for key in (self.sha256, *self.earlier))

    @model_validator(mode="after")
    def validate_fence(self) -> "Device":
        """Reject inconsistent persisted fencing state instead of resetting it.

        Raises:
            ValueError: The stored credential and fence disagree.
        """
        fence = self.widget_fence
        if fence is None:
            return self
        if fence.receipt is None:
            if self.widget is not None or fence.revision != fence.initial_revision:
                msg = "Widget fence has an untracked credential"
                raise ValueError(msg)
            return self
        receipt = fence.receipt
        valid = receipt.revision == fence.revision
        if receipt.operation == "issue":
            valid = valid and self.widget is not None and receipt.commitment == self.widget.sha256
            valid = valid and self.widget is not None and receipt.expires == self.widget.expires
            valid = valid and self.widget is not None and self.widget.owner == fence.owner
            valid = valid and self.widget is not None and self.widget.workspace == fence.workspace
        else:
            valid = valid and self.widget is None and receipt.commitment is None and receipt.expires is None
        if not valid:
            msg = "Inconsistent widget fence"
            raise ValueError(msg)
        return self


_DEVICES = TypeAdapter(list[Device])


def digest(token: str) -> str:
    """The SHA-256 of a token, hex."""
    return hashlib.sha256(token.encode()).hexdigest()


class Devices:
    """The paired devices of this machine, in `directory`."""

    def __init__(self, directory: Path, clock: Callable[[], datetime] | None = None) -> None:
        """Keep devices in `directory`/devices.json."""
        self.directory = directory
        self.path = directory / DEVICES_FILENAME
        self._lock = directory / "devices.lock"
        self._clock = clock or (lambda: datetime.now(UTC))

    def paired(self) -> list[Device]:
        """Every paired device, oldest first; a missing or damaged file is none."""
        try:
            with self._folder() as folder:
                return self._read(folder)
        except (OSError, HeinzelError):
            return []

    def listed(self) -> list[Device]:
        """As `paired`, read strictly: a file that can't be read is not an empty one.

        Raises:
            HeinzelError: If the store is damaged or unsafe.
            OSError: If it can't be read.
        """
        with self._folder() as folder:
            return self._read(folder)

    def nobody(self) -> bool:
        """Whether nothing is paired; a store that can't be read is not nobody."""
        try:
            with self._folder() as folder:
                return not self._read(folder)
        except (OSError, HeinzelError):
            return False

    def pair(self, name: str) -> tuple[Device, str]:
        """Make a device token for `name`; the record and the token, which is shown this once.

        Nobody gets the name of the shared sign-in this way: whoever had it would be renewed in its place.

        Raises:
            HeinzelError: If MAX_DEVICES are paired already.
        """
        label = re.sub(r"\s+", " ", clean_text(name)).strip()[:NAME_LIMIT]
        return self._pair("a browser" if label.casefold() in {"", SHARED_SIGN_IN.casefold()} else label)

    def _pair(self, label: str) -> tuple[Device, str]:
        token = PREFIX + secrets.token_urlsafe(32)
        with self._locked() as folder:
            now = self._clock()
            previous = self._read(folder)
            if sum(now - device.last_used <= UNUSED_FOR for device in previous) >= MAX_DEVICES:
                msg = (
                    f"{MAX_DEVICES} devices are paired already; remove one with `hz ui serve --revoke ID` "
                    "(`hz ui serve --devices`)"
                )
                raise HeinzelError(msg)
            for _ in range(MAX_DEVICES + 1):
                identifier = secrets.token_hex(4)
                if all(existing.id != identifier for existing in previous):
                    break
            else:
                msg = "Could not allocate a unique device identifier"
                raise HeinzelError(msg)
            device = Device(id=identifier, name=label, created=now, last_used=now, sha256=digest(token))
            self._write(folder, [*previous, device])  # an unused one takes no place, and goes in its own time
        return device, token

    def pair_shared(self) -> tuple[Device, str]:
        """A key for the one device that stands for all that use the sign-in the Mac app shares.

        The first time it pairs. After that the same device gets a new key, so what those devices registered and have
        open goes on. The key before it counts until `let_go` or the next renewal: they learn of the new one later.
        """
        token = PREFIX + secrets.token_urlsafe(32)
        with self._locked() as folder:
            now, devices = self._clock(), self._read(folder)
            shared = [d for d in devices if d.name == SHARED_SIGN_IN and now - d.last_used <= UNUSED_FOR]
            if shared:  # an older hz may have left one nobody ever got: the one in use is the one to renew
                old = max(shared, key=lambda device: (device.last_used, device.created))
                if self._fence_marker(folder, old):  # the widget's fence stands beside the key
                    self._fence_marker(folder, old.model_copy(update={"sha256": digest(token)}), create=True)
                new = old.model_copy(
                    update={
                        "sha256": digest(token),
                        "last_used": now,
                        "earlier": [old.sha256, *old.earlier][:MAX_EARLIER],
                    }
                )
                self._write(folder, [new if d.id == old.id else d for d in devices])
                return new, token
        return self._pair(SHARED_SIGN_IN)

    def let_go(self, token: str) -> bool:
        """End the keys a device had before its last renewal, when `token` is one of them; False when it is none.

        Whoever renewed it does this with the old key, as `DELETE` always meant for it. It is no removal.
        """
        presented = digest(token)
        with self._locked() as folder:
            devices = self._read(folder)
            found = next((d for d in devices if any(hmac.compare_digest(key, presented) for key in d.earlier)), None)
            if found is not None:
                renewed = found.model_copy(update={"earlier": []})
                self._write(folder, [renewed if d.id == found.id else d for d in devices])
        return found is not None

    def check(self, token: str) -> Device | None:
        """The device whose token this is, or None; notes when it was used, to the hour.

        None means that it is not paired. While the list can't be read this raises `DevicesUnavailableError`.
        """
        if not token.startswith(PREFIX):
            return None
        presented = digest(token)
        found = next((d for d in self.listed() if d.opened_by(presented)), None)
        if found is None:
            return None
        age = self._clock() - found.last_used
        if age <= TOUCH_EVERY:
            return found
        try:
            with self._locked() as folder:
                devices = self._read(folder)
                found = next((d for d in devices if d.opened_by(presented)), None)
                if found is None:
                    return None
                now = self._clock()
                if now - found.last_used > UNUSED_FOR:
                    found = None
                elif now - found.last_used > TOUCH_EVERY:
                    with contextlib.suppress(OSError, HeinzelError):
                        self._write(
                            folder,
                            [d.model_copy(update={"last_used": now}) if d.id == found.id else d for d in devices],
                        )
                return found
        except (OSError, HeinzelError):
            return found if found is not None and self._clock() - found.last_used <= UNUSED_FOR else None

    def used(self, device_id: str) -> None:
        """Note that a device was used although it didn't show its token: its page calls with a session of its own."""
        with self._locked() as folder:
            devices, now = self._read(folder), self._clock()
            aged = [d for d in devices if d.id == device_id and TOUCH_EVERY < now - d.last_used <= UNUSED_FOR]
            if aged:
                self._write(folder, [d.model_copy(update={"last_used": now}) if d in aged else d for d in devices])

    def widget_issue(self, device_id: str, owner: str, token: str | None = None) -> tuple[str, str, datetime] | None:
        """Replace this device's widget credential; never issue to an unpaired device."""
        with self._locked() as folder:
            devices = self._read(folder)
            device = next((d for d in devices if d.id == device_id), None)
            if token is not None:
                device = self._widget_parent(devices, device_id, token)
            if device is None or self._clock() - device.last_used > UNUSED_FOR:
                return None
            if device.widget_fence is not None or self._fence_marker(folder, device):
                return None
            workspace = self._widget_workspace(folder)
            token = "hzw_" + secrets.token_urlsafe(32)
            expires = self._clock() + timedelta(hours=24)
            credential = WidgetCredential(sha256=digest(token), owner=owner, workspace=workspace, expires=expires)
            self._write(
                folder,
                [
                    d.model_copy(update={"widget": credential})
                    if d.id == device.id and d.sha256 == device.sha256
                    else d
                    for d in devices
                ],
            )
            return token, workspace, expires

    def widget_check(self, token: str, owner: str, workspace: str) -> str | None:
        """Check scope, expiry and live parent pairing on every request.

        Raises:
            HeinzelError: The private fence or workspace identity is damaged.
        """
        with self._locked() as folder:
            found = self._widget_holder(folder, self._read(folder), token, owner, workspace)
            return found.id if found else None

    def _widget_holder(
        self, folder: int, devices: list[Device], token: str, owner: str, workspace: str
    ) -> Device | None:
        """The device whose widget reads with `token` now; the first use of a renewed one ends the one before.

        Raises:
            HeinzelError: The private fence or workspace identity is damaged.
        """
        if not token.startswith("hzw_") or not re.fullmatch(r"[0-9a-f]{64}", workspace):
            return None
        if not hmac.compare_digest(self._widget_workspace(folder, create=False), workspace):
            return None
        now, presented = self._clock(), digest(token)
        for place, found in enumerate(devices):
            device, widget = found, found.widget
            if (
                widget
                and widget.owner == owner
                and widget.workspace == workspace
                and now - device.last_used <= UNUSED_FOR
                and widget.opened_by(presented, now)
            ):
                if self._fence_marker(folder, device) != (device.widget_fence is not None):
                    msg = "The widget fence is damaged"
                    raise HeinzelError(msg)
                if widget.replaced and hmac.compare_digest(widget.sha256, presented):
                    alone = widget.model_copy(update={"replaced": None})
                    devices[place] = device = found.model_copy(update={"widget": alone})
                    self._write(folder, devices)
                return device
        return None

    def widget_revoke(self, device_id: str, token: str | None = None) -> bool:
        """Revoke only this paired device's widget credential."""
        with self._locked() as folder:
            devices = self._read(folder)
            device = next((d for d in devices if d.id == device_id), None)
            if token is not None:
                device = self._widget_parent(devices, device_id, token)
                if device is None:
                    return False
            if device and (device.widget_fence is not None or self._fence_marker(folder, device)):
                return False
            if device:
                self._write(
                    folder,
                    [
                        d.model_copy(update={"widget": None}) if d.id == device.id and d.sha256 == device.sha256 else d
                        for d in devices
                    ],
                )
            return True

    def _fence_marker(self, folder: int, device: Device, *, create: bool = False) -> bool:
        name = "widget-fenced-" + device.sha256
        try:
            descriptor = CurrentUser.open_private(folder, name, os.O_RDONLY)
        except FileNotFoundError:
            if not create:
                return False
            descriptor = CurrentUser.open_private(folder, name, os.O_WRONLY | os.O_CREAT | os.O_EXCL)
            with os.fdopen(descriptor, "wb") as handle:
                handle.write(b"1")
                handle.flush()
                os.fsync(handle.fileno())
            os.fsync(folder)
            return True
        with os.fdopen(descriptor, "rb") as handle:
            CurrentUser.verify_private(os.fstat(handle.fileno()))
            if handle.read(2) != b"1":
                msg = "The widget fence marker is damaged"
                raise HeinzelError(msg)
        return True

    def _widget_parent(self, devices: list[Device], device_id: str, token: str) -> Device | None:
        if not token.startswith(PREFIX):
            return None
        presented = digest(token)
        return next(
            (
                d
                for d in devices
                if d.id == device_id and d.opened_by(presented) and self._clock() - d.last_used <= UNUSED_FOR
            ),
            None,
        )

    def widget_fence_negotiate(self, device_id: str, token: str, owner: str) -> WidgetFence | None:
        """Bind a durable fence to the exact live pairing; a partial setup fails closed.

        Raises:
            HeinzelError: The stored fence is damaged or belongs to another workspace.
        """
        with self._locked() as folder:
            devices = self._read(folder)
            device = self._widget_parent(devices, device_id, token)
            if device is None:
                return None
            marked = self._fence_marker(folder, device)
            workspace = self._widget_workspace(folder)
            if device.widget_fence is not None:
                if not marked or device.widget_fence.owner != owner or device.widget_fence.workspace != workspace:
                    msg = "The widget fence is damaged"
                    raise HeinzelError(msg)
                os.fsync(folder)
                return device.widget_fence
            if marked:
                msg = "The widget fence is incomplete"
                raise HeinzelError(msg)
            state = FenceState.new()
            fence = WidgetFence(
                epoch=state.epoch,
                revision=state.revision,
                initial_revision=state.revision,
                owner=owner,
                workspace=workspace,
            )
            self._fence_marker(folder, device, create=True)
            self._write(
                folder,
                [
                    d.model_copy(update={"widget": None, "widget_fence": fence})
                    if d.id == device.id and d.sha256 == device.sha256
                    else d
                    for d in devices
                ],
            )
            return fence

    def widget_fence_mutate(
        self, device_id: str, token: str, owner: str, request: Request
    ) -> tuple[WidgetFence, Receipt] | None:
        """Authenticate, compare and commit the operation under one process lock.

        Raises:
            HeinzelError: The stored fence is damaged or belongs to another workspace.
        """
        with self._locked() as folder:
            devices = self._read(folder)
            device = self._widget_parent(devices, device_id, token)
            if device is None:
                return None
            return self._mutated(folder, devices, device, self._fence(folder, device, owner), request)

    def widget_renewable(self, token: str, owner: str, workspace: str) -> tuple[WidgetFence, datetime] | None:
        """The fence a renewal by the widget goes on from, and until when the page must have been open again.

        None: `token` doesn't read here. Asking is no use of the pairing.

        Raises:
            WidgetNotOpenedError: If the page was not open for `RENEWED_UNOPENED`.
            FenceConflictError: If the page never gave this device a credential this way.
            HeinzelError: If the fence is damaged or belongs to another workspace.
        """
        with self._locked() as folder:
            found = self._renewable(folder, self._read(folder), token, owner, workspace)
            return found and (found[1], found[2])

    def widget_renew(
        self, token: str, owner: str, workspace: str, request: Request
    ) -> tuple[WidgetFence, Receipt, datetime] | None:
        """Renew the widget's credential for whoever holds it, `token`; the request names only the new one's digest.

        Everything is read and written under one lock. The renewal is no use of the pairing: `last_used` stays, so
        renewals alone never keep a device paired. hz alone sets the end: three days, and never later than
        `RENEWED_UNOPENED` after the page was last open. The credential before reads on until the new one was used, for
        an answer that got lost; it may only ask for that same renewal again. None: `token` doesn't read here.

        Raises:
            WidgetNotOpenedError: If the page was not open for `RENEWED_UNOPENED`.
            FenceConflictError: If the request is no renewal, is stale, or comes before `RENEWED_FROM`.
            HeinzelError: If the fence is damaged or belongs to another workspace.
        """
        with self._locked() as folder:
            devices = self._read(folder)
            found = self._renewable(folder, devices, token, owner, workspace)
            if found is None:
                return None
            device, fence, opened_until = found
            again = fence.receipt is not None and fence.receipt.attempt == request.attempt
            if request.operation != "issue" or not (again or self._due(device, token)):
                raise FenceConflictError
            ends = min(self._clock() + RENEWED_FOR, opened_until)
            return *self._mutated(folder, devices, device, fence, request, ends=ends), opened_until

    def _due(self, device: Device, token: str) -> bool:
        """Whether `token` may begin a renewal: only the newest credential, and only near its end."""
        widget = device.widget
        return (
            widget is not None
            and hmac.compare_digest(widget.sha256, digest(token))
            and widget.expires - self._clock() <= RENEWED_FROM
        )

    def _renewable(
        self, folder: int, devices: list[Device], token: str, owner: str, workspace: str
    ) -> tuple[Device, WidgetFence, datetime] | None:
        device = self._widget_holder(folder, devices, token, owner, workspace)
        if device is None:
            return None
        opened_until = device.last_used + RENEWED_UNOPENED
        if self._clock() >= opened_until:
            msg = "Open Heinzel on this device once to keep its widgets up to date"
            raise WidgetNotOpenedError(msg)
        if device.widget_fence is None:
            raise FenceConflictError
        return device, self._fence(folder, device, owner), opened_until

    def _fence(self, folder: int, device: Device, owner: str) -> WidgetFence:
        fence = device.widget_fence
        if fence is None or not self._fence_marker(folder, device):
            msg = "The widget fence is unavailable"
            raise HeinzelError(msg)
        if fence.owner != owner or fence.workspace != self._widget_workspace(folder, create=False):
            msg = "The widget fence belongs to another workspace"
            raise HeinzelError(msg)
        return fence

    def _mutated(  # noqa: PLR0913 - one step of a store that is open and locked
        self,
        folder: int,
        devices: list[Device],
        device: Device,
        fence: WidgetFence,
        request: Request,
        *,
        ends: datetime | None = None,
    ) -> tuple[WidgetFence, Receipt]:
        """Commit `request`; `ends`: it is a renewal by the widget, which leaves the credential before until then."""
        before = device.widget
        receipt = Receipt(**fence.receipt.model_dump()) if fence.receipt else None
        state = FenceState(
            fence.epoch, fence.revision, before.sha256 if before else None, before.expires if before else None, receipt
        )
        result, saved = transition(state, request, self._clock(), ends=ends)
        if result == state:
            os.fsync(folder)
            return fence, saved
        updated_fence = WidgetFence(
            epoch=result.epoch,
            revision=result.revision,
            initial_revision=fence.initial_revision,
            owner=fence.owner,
            workspace=fence.workspace,
            receipt=WidgetReceipt.model_validate(asdict(saved)),
        )
        widget = (
            WidgetCredential(
                sha256=result.child_hash,
                owner=fence.owner,
                workspace=fence.workspace,
                expires=result.child_expires,
                replaced=ReplacedCredential(sha256=before.sha256, expires=before.expires) if before and ends else None,
            )
            if result.child_hash and result.child_expires
            else None
        )
        self._write(
            folder,
            [
                d.model_copy(update={"widget": widget, "widget_fence": updated_fence})
                if d.id == device.id and d.sha256 == device.sha256
                else d
                for d in devices
            ],
        )
        return updated_fence, saved

    def widget_workspace(self) -> str:
        """The id of this workspace as every widget knows it.

        Raises:
            HeinzelError: The workspace identity is damaged.
        """
        with self._locked() as folder:
            return self._widget_workspace(folder)

    def _widget_workspace(self, folder: int, *, create: bool = True) -> str:
        try:
            descriptor = CurrentUser.open_private(folder, "widget-workspace", os.O_RDONLY)
        except FileNotFoundError:
            if not create:
                return ""
            value = secrets.token_hex(32)
            descriptor = CurrentUser.open_private(folder, "widget-workspace", os.O_WRONLY | os.O_CREAT | os.O_EXCL)
            with os.fdopen(descriptor, "w", encoding="ascii") as handle:
                handle.write(value)
                handle.flush()
                os.fsync(handle.fileno())
            os.fsync(folder)
        else:
            with os.fdopen(descriptor, "r", encoding="ascii") as handle:
                CurrentUser.verify_private(os.fstat(handle.fileno()))
                value = handle.read(65)
        if not re.fullmatch(r"[0-9a-f]{64}", value):
            msg = "The widget workspace identity is damaged"
            raise HeinzelError(msg)
        return value

    def still_paired(self, device_id: str, since: datetime | None = None) -> bool:
        """Whether `device_id` is paired, was paired by `since` and is not expired: what it registered then stands.

        Without `since`, whether it is paired now.

        Read strictly, unlike `paired`: a store that can't be read raises, so a passing fault never counts as unpaired.

        Raises:
            HeinzelError: If the store is damaged or unsafe.
            OSError: If it can't be read.
        """
        with self._folder() as folder:
            devices = self._read(folder)
        return stands(devices, device_id, since, self._clock())

    def standing(self, device_ids: Iterable[str]) -> dict[str, Standing]:
        """What became of each of these devices, in one look; read strictly, as `still_paired`.

        Raises:
            HeinzelError: If the store is damaged or unsafe.
            OSError: If it can't be read.
        """
        with self._folder() as folder:
            devices = self._read(folder)
        now = self._clock()
        return {device_id: standing(devices, device_id, now) for device_id in device_ids}

    def revoke(self, which: str) -> list[Device]:
        """Remove the device `which` (an id), or every one with `all`; the ones removed.

        `all` also ends the sign-in links nobody paired with, in the server that made them.
        """
        with self._locked() as folder:
            devices = self._read(folder)
            if which == "all":
                self._replace(folder, LINKS_FILENAME, secrets.token_hex(16).encode())
            gone = [d for d in devices if which in {"all", d.id}]
            if gone:
                self._write(folder, [d for d in devices if d not in gone])
        return gone

    def links_ended(self) -> str:
        """Something that differs after every `revoke("all")`; empty before the first. Read strictly.

        Raises:
            HeinzelError: If the file is unsafe.
            OSError: If it can't be read.
        """
        with self._folder() as folder:
            try:
                descriptor = CurrentUser.open_private(folder, LINKS_FILENAME, os.O_RDONLY)
            except FileNotFoundError:
                return ""
            with os.fdopen(descriptor, "rb") as handle:
                return handle.read(64).hex()

    def unused(self) -> list[Device]:
        """The devices whose pairing went unused too long, once two looks a day apart found it so.

        One look is not enough: a clock that is wrong for a moment would remove everybody for good.
        """
        now = self._clock()

        def looked(device: Device) -> Device:
            since = device.unused_since
            if now - device.last_used <= UNUSED_FOR:
                since = None
            elif since is None or since > now:
                since = now
            return device if since == device.unused_since else device.model_copy(update={"unused_since": since})

        if not any(d.unused_since is not None or looked(d) is not d for d in self.paired()):
            return []
        with self._locked() as folder:
            before = self._read(folder)
            after = [looked(device) for device in before]
            if after != before:
                self._write(folder, after)
        return [d for d in after if d.unused_since is not None and now - d.unused_since >= LOOK_AGAIN]

    def forget(self, gone: set[str]) -> list[Device]:
        """Take the records of these devices away, if their pairing is still unused; the ones taken."""
        now = self._clock()
        with self._locked() as folder:
            devices = self._read(folder)
            taken = [d for d in devices if d.id in gone and now - d.last_used > UNUSED_FOR]
            if taken:
                self._write(folder, [device for device in devices if device not in taken])
        return taken

    def _read(self, folder: int) -> list[Device]:
        try:
            descriptor = CurrentUser.open_private(folder, DEVICES_FILENAME, os.O_RDONLY)
            with os.fdopen(descriptor, "rb") as handle:
                data = handle.read(MAX_STORE_BYTES + 1)
        except FileNotFoundError:
            return []
        except (OSError, HeinzelError) as exc:
            raise DevicesUnavailableError(UNREADABLE) from exc
        if len(data) > MAX_STORE_BYTES:
            msg = "The paired device store is damaged"
            raise DevicesUnavailableError(msg)
        try:
            devices = _DEVICES.validate_json(data, strict=True)
        except ValidationError:
            msg = "The paired device store is damaged"
            raise DevicesUnavailableError(msg) from None
        if len({device.id for device in devices}) != len(devices) or len({device.sha256 for device in devices}) != len(
            devices
        ):
            msg = "The paired device store has ambiguous identities"
            raise DevicesUnavailableError(msg)
        return devices

    def _write(self, folder: int, devices: list[Device]) -> None:
        data = (json.dumps(_DEVICES.dump_python(devices, mode="json"), indent=1) + "\n").encode()
        if len(data) > MAX_STORE_BYTES:
            msg = "The paired device store exceeds its safe size; no change was saved"
            raise HeinzelError(msg)
        self._replace(folder, DEVICES_FILENAME, data)

    @staticmethod
    def _replace(folder: int, name: str, data: bytes) -> None:
        partial = f".devices-{secrets.token_hex(12)}"
        descriptor = CurrentUser.open_private(folder, partial, os.O_WRONLY | os.O_CREAT | os.O_EXCL)
        try:
            with os.fdopen(descriptor, "wb") as handle:
                handle.write(data)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(partial, name, src_dir_fd=folder, dst_dir_fd=folder)
            os.fsync(folder)
        finally:
            with contextlib.suppress(FileNotFoundError):
                os.unlink(partial, dir_fd=folder)

    @contextmanager
    def _folder(self) -> Generator[int]:
        with contextlib.ExitStack() as opened:
            try:
                folder = opened.enter_context(private_directory(self.directory))
            except (OSError, HeinzelError) as exc:
                raise DevicesUnavailableError(UNREADABLE) from exc
            yield folder

    @contextmanager
    def _locked(self) -> Generator[int]:
        with self._folder() as folder:
            try:
                descriptor = CurrentUser.open_private(folder, "devices.lock", os.O_WRONLY | os.O_CREAT | os.O_APPEND)
            except (OSError, HeinzelError) as exc:
                raise DevicesUnavailableError(UNREADABLE) from exc
            with os.fdopen(descriptor, "a") as handle:
                fcntl.flock(handle, fcntl.LOCK_EX)
                try:
                    yield folder
                finally:
                    fcntl.flock(handle, fcntl.LOCK_UN)

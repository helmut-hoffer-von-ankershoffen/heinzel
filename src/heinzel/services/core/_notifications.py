"""Notifications: what deserves a person's attention now, recorded on this machine for heads to show (ADR 0043).

Modules report a `Notice` through the injected `Notifications` service: a draft is ready, a contract run failed,
doctor found a problem, a release is out. The `system.notify` module provides the service and owns the one policy
(which kinds, quiet mode, the profile's working hours, de-duplication, a rate limit) and the local store. Heads only
show what the policy lets through: the web app while it is open, the daemon as a native notification when it isn't.
Nothing leaves the machine.

A notice may carry a declarative condition (`ResolveWhen`) that the service evaluates on reads and ticks: once it
holds, the notice is resolved and disappears from the list, Today and the unread count, with the reason kept in its
history. Resolution never marks anything read: only the person does that (ADR 0043, amendment 2026-11-07).
"""

from collections.abc import Callable, Generator, Mapping, Sequence
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime
from enum import StrEnum
from typing import TYPE_CHECKING, Annotated, Literal

from pydantic import AwareDatetime, ConfigDict, Field, JsonValue, StringConstraints, model_validator

from heinzel.spec._errors import HeinzelError
from heinzel.spec._model import BaseModel

if TYPE_CHECKING:
    from heinzel.services.core._attention import CountdownAlert
    from heinzel.services.core._paired_devices import StillPaired

_PUBLISHED_MODULE = "heinzel.kernel._notifications"

_notice_producer: ContextVar[str | None] = ContextVar("heinzel_notice_producer", default=None)


@contextmanager
def notice_producer_scope(producer: str | None) -> Generator[None]:
    """Bind a registered notice producer for a kernel dispatch."""
    token = _notice_producer.set(producer)
    try:
        yield
    finally:
        _notice_producer.reset(token)


class NoticeKind(StrEnum):
    """What a notice is about; each kind can be switched off in `[system.notify]`."""

    __module__ = _PUBLISHED_MODULE

    DRAFT = "draft"
    """A draft is ready to read, edit and approve (ADR 0038)."""
    FAILED = "failed"
    """A contract run failed."""
    DOCTOR = "doctor"
    """`hz system doctor` found something degraded or down."""
    RELEASE = "release"
    """A newer release of Heinzelmännchen is available."""
    PLUGIN = "plugin"
    """A notice published by an installed provider through the shared notification policy."""
    TEST = "test"
    """`hz system notify test`: to see that notifications reach you."""
    HEINZEL = "heinzel"
    """A scheduled durable personal Heinzel checked in."""
    CALENDAR = "calendar"
    """A time-sensitive calendar reminder, after explicit opt-in."""


class Delivery(StrEnum):
    """Who showed a notice to the person."""

    __module__ = _PUBLISHED_MODULE

    WEB = "web"
    """The web app, while it was open."""
    DAEMON = "daemon"
    """The daemon, as a native notification, because no app was open."""


HatColour = Literal["red", "rust", "ochre", "green", "teal", "blue", "purple", "slate"]
"""The shared closed palette for a personal Heinzel's hat."""


class NoticeHelper(BaseModel):
    """The personal Heinzel behind a notice, using the bundled face and a closed hat palette."""

    __module__ = _PUBLISHED_MODULE

    model_config = ConfigDict(extra="forbid", frozen=True)

    name: str = Field(max_length=100, description="The personal Heinzel's display name.")
    hat: HatColour | None = Field(default=None, description="Hat colour for the bundled face; none uses red.")
    reason: str = Field(max_length=120, description="Why the Heinzel speaks now, such as scheduled check-in.")


DISTRIBUTION = r"^[A-Za-z0-9]([A-Za-z0-9._-]*[A-Za-z0-9])?$"
VERSION = r"^[0-9]+(\.[0-9]+){1,3}([.-]?(a|b|rc|dev|post)[0-9]*)?$"
"""A release version a condition may name: PEP 440 shaped, no local part."""
OPERATION = r"^[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*)*:[a-z][a-z0-9_-]*$"
"""`<module qualname>:<operation name>`, such as `system.daemon:status`."""
FIELD = r"^[a-z][a-z0-9_]*$"
CHECK = r"^[^\s:|]+: [^\s|][^|\n]*$"
"""`<module qualname>: <check name>`, as doctor names a check that isn't up."""


class CapabilityState(BaseModel):
    """A capability's reported state, read through a read-only operation of the module that owns it (ADR 0094).

    The core never imports a plugin: it finds the operation among the kernel's lets by name and compares one top-level
    field of its result. An operation that is missing, unavailable, not read-only or failing never resolves a notice.
    """

    __module__ = _PUBLISHED_MODULE

    model_config = ConfigDict(extra="forbid", frozen=True)

    operation: str = Field(
        pattern=OPERATION, max_length=120, description="`<module>:<operation>`, read-only, e.g. `system.daemon:status`."
    )
    field: str = Field(pattern=FIELD, max_length=64, description="A top-level field of its result, e.g. `loaded`.")
    equals: str | bool | int = Field(description="The value that field must have for the condition to hold.")


class ResolveWhen(BaseModel):
    """When a notice stops deserving attention; every condition given must hold.

    The service evaluates it, never a head, so a stale browser or process can't keep a notice alive.
    """

    __module__ = _PUBLISHED_MODULE

    model_config = ConfigDict(extra="forbid", frozen=True)

    installed_version_at_least: str | None = Field(
        default=None,
        pattern=VERSION,
        description="Holds once the hz installed on this machine (on disk, not the running process) is at least this.",
    )
    capability: CapabilityState | None = Field(default=None, description="Holds once a capability reports a state.")
    checks_up: list[Annotated[str, Field(pattern=CHECK, max_length=200)]] | None = Field(
        default=None,
        exclude_if=lambda value: value is None,
        min_length=1,
        max_length=50,
        description="Holds once every named health check (`<module>: <check>`) is up again in `hz system doctor`.",
    )
    plugins_installed: tuple[Annotated[str, StringConstraints(pattern=DISTRIBUTION)], ...] | None = Field(
        default=None,
        exclude_if=lambda value: value is None,
        min_length=1,
        max_length=16,
        description="Holds once every plugin distribution named is installed on this machine (on disk).",
    )

    @model_validator(mode="after")
    def _not_empty(self) -> "ResolveWhen":
        """Refuse an empty condition.

        Raises:
            ValueError: If no condition is given.
        """
        if (
            self.installed_version_at_least is None
            and self.capability is None
            and self.checks_up is None
            and self.plugins_installed is None
        ):
            msg = "A resolve condition needs installed_version_at_least, capability, checks_up or plugins_installed"
            raise ValueError(msg)
        return self


type NoticePlace = Literal["phone", "here", "both"]
"""Where a notice comes: on the person's phone, in hz and on this computer, or both."""


class Notice(BaseModel):
    """One thing that deserves attention, as recorded: what it is, where to look, and whether it was shown."""

    __module__ = _PUBLISHED_MODULE

    id: str = Field(description="Identifier of the notice, unique on this machine; later notices sort after it.")
    kind: NoticeKind = Field(description="What it is about.")
    title: str = Field(description="One line: what happened.")
    body: str = Field(description="A sentence more, in plain text; may be empty.")
    route: str = Field(description="Where the web app shows it, a path such as `/doctor`.")
    command: str = Field(description="The command that shows it in a terminal, such as `hz system doctor`.")
    key: str = Field(description="What makes two notices the same, so a repeat within the window is dropped.")
    replaces: str | None = Field(
        default=None,
        description="The replacement group within the registered producer, notice kind, route and command.",
    )
    producer: str | None = Field(
        default=None,
        description="The registered distribution and module for a replacement group, assigned by the kernel.",
    )
    urgent: bool = Field(default=False, description="Whether it may interrupt outside working hours.")
    order: str | None = Field(
        default=None, description="What its person ordered it for, such as a job; it comes at its time then."
    )
    where: NoticePlace | None = Field(
        default=None,
        description="Where its person wants it: on the phone, here in hz and on this computer, or both; none: hz "
        "decides.",
        exclude_if=lambda value: value is None,
    )
    with_sound: bool = Field(
        default=False,
        description="Whether its person asked for a sound with it: then it makes one also where the switch for all "
        "notices is off, never in quiet mode, and only when it pops up.",
        exclude_if=lambda value: value is False,
    )
    person_only: bool = Field(
        default=False,
        description="Whether only its person reads it: that it came at all says something no agent may know.",
        exclude_if=lambda value: value is False,
    )
    at: AwareDatetime = Field(description="When it was recorded.")
    due: AwareDatetime = Field(description="When it may pop up: `at`, or the next start of your working hours.")
    expires: AwareDatetime | None = Field(default=None, description="Exclusive deadline for showing this notice.")
    popup: bool = Field(description="Whether it is shown as a desktop notification at all; false: in the list only.")
    held: str | None = Field(default=None, description="Why it isn't shown as a desktop notification; none if it is.")
    helper: NoticeHelper | None = Field(default=None, description="The personal Heinzel behind this notice, if any.")
    delivered_by: Delivery | None = Field(default=None, description="Who showed it; none while it waits.")
    delivered_at: AwareDatetime | None = Field(default=None, description="When it was shown; none while it waits.")
    resolve_when: ResolveWhen | None = Field(
        default=None, description="When it resolves by itself and disappears; none: it stays until it ages out."
    )
    resolved_at: AwareDatetime | None = Field(
        default=None, description="When its condition held and it disappeared; none while it is shown."
    )
    resolved: str | None = Field(default=None, description="Why it disappeared, in words; none while it is shown.")


class HeinzelNoticeRemoval:
    """Removes the notices kept about a personal Heinzel being deleted for good; `system.notify` provides it."""

    def forget_heinzel(self, session_id: str) -> int:
        """Remove every kept notice whose route is `/heinzel?chat=<session_id>`, archives included; how many.

        Raises:
            OSError: If the notification store cannot be changed safely; the deletion retries later.
        """
        raise NotImplementedError


class Notifications:
    """Where modules report notices and heads find what to show; `system.notify` provides the subclass (ADR 0043).

    A base class rather than a protocol, so that the kernel can inject it by type like any other service. Every
    method raises `NotImplementedError` here.
    """

    __module__ = _PUBLISHED_MODULE

    @staticmethod
    def _current_producer() -> str | None:
        """Return the registered producer to the SDK service implementation."""
        return _notice_producer.get()

    def enabled(self, kind: NoticeKind) -> bool:
        """Whether a user has enabled recording this kind of notice."""
        raise NotImplementedError

    def switched_off(self, kind: NoticeKind) -> bool:
        """Whether the settings could be read and say no to this kind; `enabled` also says no when they can't be."""
        del kind
        return False

    def reaches_a_phone(self) -> bool | None:
        """Whether a notice can go to an iPhone or iPad as things are set now; None when that can't be told."""
        return None

    def emit(  # noqa: PLR0913 - what a notice is, all by keyword
        self,
        kind: NoticeKind,
        title: str,
        body: str = "",
        *,
        route: str,
        command: str,
        key: str,
        urgent: bool = False,
        helper: NoticeHelper | None = None,
        resolve_when: ResolveWhen | None = None,
        replaces: str | None = None,
    ) -> Notice | None:
        """Record a notice under the policy; the recorded one (or the earlier one it repeats), None if its kind is off.

        A nonempty `replaces` resolves older notices from the same registered module, kind, route, command and group.
        Unregistered calls and older notices without an assigned producer are outside replacement groups.

        With `resolve_when`, a notice whose condition already holds is not recorded (None), and one that is recorded
        disappears once it holds. Never raises for a full or unwritable store: a lost notice must not fail the job
        that reported it.
        """
        raise NotImplementedError

    def emit_once(  # noqa: PLR0913 - the notice fields match emit
        self,
        kind: NoticeKind,
        title: str,
        body: str,
        *,
        route: str,
        command: str,
        key: str,
        helper: NoticeHelper | None = None,
        expires: datetime | None = None,
        order: str | None = None,
        where: NoticePlace | None = None,
        with_sound: bool = False,
        person_only: bool = False,
    ) -> bool:
        """Atomically persist one notice and its durable key, or recognize the previously recorded key.

        With `order` its person ordered it for this time, such as the time every hour, and the order names for what:
        only quiet mode holds it, and it takes the place of the one before. `with_sound`: its person asked for a sound
        with it, which changes nothing about whether and when it comes. `person_only`: no agent finds it in the list.
        """
        raise NotImplementedError

    def withdraw(self, key: str) -> bool:
        """Suppress pending notices with this key, without forgetting their durable replay receipt.

        Returns:
            Whether there was one to suppress; asking again for the same key changes nothing and writes nothing.
        """
        raise NotImplementedError

    def forget_once(self, key: str) -> bool:
        """Forget a completed outbox key after its authoritative owner journal commits completion."""
        raise NotImplementedError

    def forget_completed(self, keys: set[str]) -> bool:
        """Compact a batch of completed outbox keys while preserving unresolved keys and visible notices."""
        raise NotImplementedError

    def forget_chats(self, listed: Callable[[], set[str]]) -> int:
        """Forget what chat delivery keeps for Heinzel chats `listed()` (those that exist) no longer lists.

        `listed` is read only after what is kept was looked at, so a chat created meanwhile keeps its own; how many
        it forgot.
        """
        raise NotImplementedError

    def has_once(self, key: str) -> bool | None:
        """Check a durable key; None means the store could not answer safely."""
        raise NotImplementedError

    def resolve(self) -> int:
        """Resolve the shown notices whose condition now holds, so they disappear; how many were resolved."""
        raise NotImplementedError

    def recent(self, limit: int = 50) -> list[Notice]:
        """The latest notices, newest first, at most `limit`."""
        raise NotImplementedError

    def due(self, now: datetime | None = None) -> list[Notice]:
        """Notices to pop up now: shown by nobody yet, their time come, not stale; oldest first."""
        raise NotImplementedError

    def deliver(self, ids: Sequence[str], by: Delivery) -> list[Notice]:
        """Mark notices as shown by `by`, so no one shows them again; the ones that weren't shown before."""
        raise NotImplementedError

    def watched(self) -> None:
        """Say that a head shows notices right now (the web app's stream), so the daemon holds back for a while."""
        raise NotImplementedError

    def post_native(self) -> int:
        """Pop up the due notices as native notifications unless a head shows them; how many were posted."""
        raise NotImplementedError

    def gather(self, since: datetime) -> int:
        """Let what was recorded since `since` and nobody saw pop up as one notice, which says how many more there are.

        For the end of a pause of the background service; the others stay in the list. How many those are.
        """
        del since
        return 0

    def countdown_push_ready(self) -> bool:
        """Whether the meeting countdown's steps could be pushed to an iPhone now; without `system.notify`, no."""
        return False

    def push_countdown(self, alert: "CountdownAlert") -> int:
        """Push one countdown step to the iPhones, once; how many took it. Without `system.notify`, none."""
        del alert
        return 0

    def refresh_countdown(self) -> int:
        """Ask every iPhone to read the meeting countdown again, silently; how many were asked. Never raises."""
        return 0

    def device_unpaired(self, *, last: bool = False) -> list[str]:
        """Devices were just unpaired: end their pushes; the names of push devices linked to no paired one (ADR 0176).

        `last` says nothing is paired any more. Without `system.notify`, nothing is pushed.
        """
        del last
        return []

    def trust_paired(self, paired: "StillPaired") -> None:
        """Learn from the web head whether a paired device still stands (ADR 0181).

        `paired(device, since)` says it is paired, was paired by `since` and is current, and raises when it cannot
        tell. Until then no action key is accepted or replaced.
        """
        del paired

    def register_widgets(self, device: str, token: str, environment: str, topic: str) -> None:
        """Keep the token by which the widgets of a paired device are asked to look again (ADR 0249).

        Raises:
            HeinzelError: If it can't be kept; without `system.notify`, always.
        """
        del device, token, environment, topic
        msg = "Pushes to widgets are off"
        raise HeinzelError(msg)

    def forget_widgets(self, device: str) -> bool:
        """Drop that token of a paired device; whether it had one."""
        del device
        return False

    def widgets_look(self, cards: "Callable[[], tuple[str, str]]") -> int:
        """Ask the devices whose cards changed to look again, as far as it is their turn; how many. Never raises.

        `cards` gives a digest of the cards anybody may know of and one of the private ones; it is asked only when a
        device is there to tell.
        """
        del cards
        return 0

    def add_device_action(
        self,
        name: str,
        scope: str,
        run: Callable[[str, bytes], tuple[int, dict[str, JsonValue]]],
        enabled: Callable[[], bool],
    ) -> None:
        """Connect a background action under `scope`, there while `enabled` says; without `system.notify`, nothing."""
        del name, scope, run, enabled

    def action_parent(self, device: str) -> str | None:
        """The paired device behind one that signs actions, by its id for pushes; None without `system.notify`."""
        del device
        return None

    def wake_apps(self) -> int:
        """Wake the apps of the paired iPhones and iPads without a word, so that they ask hz anew; how many."""
        return 0

    def has_device_action(self, name: str) -> bool:
        """Whether a background action `name` exists and is switched on (ADR 0181); without `system.notify`, no."""
        del name
        return False

    def device_action(self, name: str, headers: Mapping[str, str], body: bytes) -> tuple[int, dict[str, JsonValue]]:
        """Run the background action `name` that a paired device's action key signed (ADR 0181): status and answer.

        `headers` are the request's headers with lower-case names, each once. Refuses unless every check holds; here,
        without `system.notify`, there is no action: 404.
        """
        del name, headers, body
        return 404, {"error": "Not found"}


notice_producer_scope.__module__ = _PUBLISHED_MODULE

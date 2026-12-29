"""The notify submodule of system: what deserves your attention, popped up once, in the web app or natively (ADR 0043).

Modules report notices through the injected `Notifications` service (a draft is ready, a contract run failed); once an
hour the background service adds what doctor finds and a newer release. One policy decides what pops up and when: the
kinds you want, quiet mode, your profile's working hours unless a notice is urgent, no repeats, a rate limit. Notices
are kept on this machine only (the state directory, bounded, pruned); nothing is sent anywhere unless you switch on
chat as an extra place: then notices, and a Heinzel's questions, also go to your own direct messages (ADR 0160).
"""

__lazy_modules__ = [
    "heinzel.modules.system.notify._native",
    "heinzel.modules.system.notify._removal",
    "heinzel.modules.system.notify._upkeep",
]

import os
import sys
from typing import Annotated

from pydantic import Field
from rich.console import RenderableType

from heinzel import Check, CurrentUser, JobInactive, ManualInstall, Module, NothingDue, Notifications
from heinzel.kernel import NotifierHeadRefresh
from heinzel.modules.system.notify._models import (
    Channel,
    Cleaned,
    Delivered,
    Installed,
    NoticeList,
    NotifySettings,
    Opened,
    Resolved,
    SelfChatStatus,
    Tested,
)
from heinzel.modules.system.notify._native import SESSION
from heinzel.modules.system.notify._push import (
    ACTION_KEY,
    DEVICE,
    TOKEN,
    TOPIC,
    ActionScope,
    Environment,
    Platform,
    PushStatus,
)
from heinzel.modules.system.notify._removal import NoticeRemoval
from heinzel.modules.system.notify._service import NotifyService
from heinzel.modules.system.notify._upkeep import refresh_notifier
from heinzel.services.ai._who_reads import an_agent_reads
from heinzel.services.core._notifications import HeinzelNoticeRemoval


def render_installed(result: Installed) -> RenderableType:
    """What was installed or updated, whether the test went out, and what to do if no notification appeared."""
    from heinzel.modules.system.notify._render import render_installed  # noqa: PLC0415 - CLI presentation is loaded only when rendered

    return render_installed(result)


def render_list(result: NoticeList) -> RenderableType:
    """One row per notice, newest first, and how notices reach you."""
    from heinzel.modules.system.notify._render import render_list  # noqa: PLC0415 - CLI presentation is loaded only when rendered

    return render_list(result)


def render_tested(result: Tested) -> RenderableType:
    """What was recorded, and how the native pop-up went."""
    from heinzel.modules.system.notify._render import render_tested  # noqa: PLC0415 - CLI presentation is loaded only when rendered

    return render_tested(result)


module = Module("notify", "Pop up what deserves your attention: in the web app while it is open, else natively.")
module.settings(NotifySettings)
module.service(NotifyService, NotifyService.for_user)
module.service(NotifierHeadRefresh, lambda: NotifierHeadRefresh(refresh_notifier))


def _linux_desktop(settings: NotifySettings) -> bool:
    return (
        sys.platform == "linux"
        and settings.enabled
        and not settings.quiet
        and any(os.environ.get(name) for name in SESSION)
    )


module.prerequisite(
    "notify-send",
    title="notify-send",
    purpose="Pops up desktop notifications on Linux.",
    when="feature",
    needed=_linux_desktop,
    condition="This is a Linux desktop session and notifications are on and not quiet.",
    linux=ManualInstall("Install libnotify, e.g. `sudo apt install libnotify-bin` or `sudo dnf install libnotify`."),
    version_args=("--version",),
)


def _notifications(service: NotifyService) -> Notifications:
    return service


module.service(Notifications, _notifications)


def _notice_removal(service: NotifyService) -> HeinzelNoticeRemoval:
    return NoticeRemoval(service)


module.service(HeinzelNoticeRemoval, _notice_removal)

# Notices name your contracts and what failed on your machine: like `drafts`, they aren't for the unauthenticated REST
# head, which any web page can reach; the web head's token closes that hole (ADR 0039).
HEADS = frozenset({"cli", "mcp", "web"})


@module.operation(name="list", render=render_list, heads=HEADS)
def list_(
    service: NotifyService,
    current: CurrentUser,
    limit: Annotated[int, Field(description="How many of the latest notices to show.", ge=1, le=200)] = 50,
    before: Annotated[
        str | None,
        Field(description="Only notices older than this id, for the next page.", pattern=r"^[A-Za-z0-9-]+$"),
    ] = None,
    resolved: Annotated[
        bool, Field(description="Include notices that resolved by themselves and disappeared, for their history.")
    ] = False,
) -> NoticeList:
    """Show the latest notices, whether each popped up and who showed it, and how they reach you."""
    return service.listing(limit, before=before, resolved=resolved, own=not an_agent_reads(current))


@module.operation(read_only=False, heads=HEADS, agents="approve")
def ack(
    service: NotifyService,
    ids: Annotated[
        str,
        Field(
            description="Ids of the notices that were shown, from `list`, separated by commas.",
            max_length=8000,
            pattern=r"^[A-Za-z0-9-]+(,[A-Za-z0-9-]+)*$",
        ),
    ],
) -> Delivered:
    """Mark notices as shown, so the daemon doesn't pop them up again.

    The web app calls it for every notice it popped up.
    """
    return service.ack(ids.split(","))


# A test may pop up a native notification and let macOS ask whether to allow it: that's for a person at the screen
# (the CLI, the web app's button), not for an agent over MCP.
def _tested_exit_code(result: Tested) -> int:
    return 0 if result.pops_up else 1


@module.operation(name="test", read_only=False, render=render_tested, exit_code=_tested_exit_code, heads={"cli", "web"})
def send_test(
    service: NotifyService,
    native: Annotated[
        bool, Field(description="Pop it up through the native notifier now too, as the web app's test button does.")
    ] = False,
) -> Tested:
    """Record a test notice, report each way it can reach you, and exit 1 if nothing pops it up.

    The open web app or the next daemon tick pops it up; `hz system notify install` pops one up at once, through the
    native notifier only.

    Raises:
        HeinzelError: If notifications are off, or quiet mode keeps it from popping up.
    """
    return service.test(native=native)


# Installing an app into ~/Applications and popping up a notification is for the person at the terminal.
@module.operation(read_only=False, render=render_installed, heads={"cli"})
def install(service: NotifyService) -> Installed:
    """Install the native notifier (Heinzel Notifier on macOS) and pop up a test notification now."""
    return service.install()


# Ends processes on this machine: for the person at the terminal, never an agent.
@module.operation(read_only=False, heads={"cli"})
def clean(service: NotifyService) -> Cleaned:
    """End leftover Heinzel Notifier processes and make macOS forget its stray copies."""
    return service.clean()


# Marks notices as resolved: for the person at the terminal, who sees the count first.
@module.operation(name="resolve", read_only=False, heads={"cli"})
def resolve(
    service: NotifyService,
    apply: Annotated[
        bool, Field(description="Resolve the notices whose condition holds; without it only report how many.")
    ] = False,
) -> Resolved:
    """Resolve shown notices whose condition holds, such as "hz X is available" once X is installed.

    Without --apply it only reports. With it, each such notice is marked resolved with its reason and disappears.
    """
    return service.resolve_stale(apply=apply)


# Opens a window on the machine hz runs on, for the person who clicked: the CLI and the web app, not agents.
@module.operation(name="settings", read_only=False, heads={"cli", "web"})
def open_settings(service: NotifyService) -> Opened:
    """Open a window on this computer: the system's notification settings, to allow hz's pop-ups there.

    It answers with what it opened, not with any setting. On macOS the window is System Settings.
    """
    return service.open_settings()


@module.operation(name="chat", heads=HEADS)
def chat(service: NotifyService) -> SelfChatStatus:
    """Show whether notices and questions also reach you in chat, and through which connector.

    Switch each on with `hz system config set system.notify.chat_notifications true` (or `chat_questions`); it
    works once a bound chat connector can message you (ADR 0160). The app keeps showing everything.
    """
    return service.chat_status()


@module.operation(name="push", heads=HEADS)
def push(service: NotifyService) -> PushStatus:
    """Show whether notices are also pushed to your Apple devices, which kinds, and to which devices.

    Pushes are end-to-end encrypted for each device and go through the Heinzel push relay (ADR 0176). Switch them on
    with `hz system config set system.notify.push true`; each kind with `push_<kind>`. Preview: needs the feature
    `push_notices`.
    """
    return service.push_status()


# The app on a device registers itself over its paired connection: the web head only, never an agent.
# Private: the token and key arrive in a strict JSON body, never a query string a proxy or log could keep.
@module.operation(name="push-register", private=True, read_only=False, heads={"web"}, agents="never")
def push_register(  # noqa: PLR0913, PLR0917 - what a device registers, as the app sends it
    service: NotifyService,
    device: Annotated[str, Field(description="The device's own id, a UUID the app made.", pattern=DEVICE.pattern)],
    name: Annotated[str, Field(description="What the device is called, such as `iPhone`.", max_length=100)],
    platform: Annotated[Platform, Field(description="`ios` (iPhone and iPad) or `macos`.")],
    environment: Annotated[Environment | None, Field(description="The APNs environment of the app's build.")] = None,
    topic: Annotated[str | None, Field(description="The app's bundle id.", pattern=TOPIC.pattern)] = None,
    token: Annotated[
        str | None, Field(description="The device's APNs token, hexadecimal.", pattern=TOKEN.pattern)
    ] = None,
    public_key: Annotated[
        str | None, Field(description="The device's X25519 public key, base64url.", pattern=r"^[A-Za-z0-9_-]{43}$")
    ] = None,
    action_key: Annotated[
        str | None,
        Field(
            description=(
                "The device's Ed25519 public key for this workspace, base64url: it signs background actions from a "
                "notification (ADR 0181). Only a paired device may register one; leaving it out removes it."
            ),
            pattern=ACTION_KEY,
        ),
    ] = None,
    action_scopes: Annotated[
        list[ActionScope] | None,
        Field(description="What the action key may do, each switched on separately.", max_length=5),
    ] = None,
    places: Annotated[
        bool | None,
        Field(
            description=(
                "Whether the action key shall tell when you come to a place you named or leave it (ADR 0264); left out "
                "by an app from before this question."
            )
        ),
    ] = None,
) -> PushStatus:
    """Register this device for pushes, or give it a new APNs token; the same device keeps its route.

    Without `token`, `public_key`, `topic` and `environment` it is a key-only registration (ADR 0181): the device
    gets an action key for the countdown and your places, never a push, and nothing goes to the relay.

    Raises:
        HeinzelError: If the feature is off, the action key is invalid or not from a paired device, or the relay
            refused the device.
    """
    push = {"environment": environment, "topic": topic, "token": token, "public_key": public_key}
    return service.push_register(
        action_key=action_key,
        action_scopes=action_scopes or (),
        places=places,
        device=device,
        name=name,
        platform=platform,
        **{key: value for key, value in push.items() if value is not None},
    )


@module.operation(name="push-unregister", read_only=False, heads={"cli", "web"}, agents="never")
def push_unregister(
    service: NotifyService,
    device: Annotated[str, Field(description="The device's id, from `push`.", pattern=DEVICE.pattern)],
    own: Annotated[
        bool,
        Field(description="The device switched itself off: forget it without refusing its id later."),
    ] = False,
) -> PushStatus:
    """Remove a device: forget it here and at the relay, and refuse it until `push-allow`."""
    return service.push_unregister(device, own=own)


@module.operation(name="push-allow", read_only=False, heads={"cli", "web"}, agents="never")
def push_allow(
    service: NotifyService,
    device: Annotated[str, Field(description="The removed device's id, from `push`.", pattern=DEVICE.pattern)],
) -> PushStatus:
    """Let a removed device register for pushes again."""
    service.pusher.allow(device)
    return service.push_status()


@module.job(every="5m", name="notices", timeout="5m")
def notices_on_schedule(service: NotifyService) -> int | JobInactive | NothingDue:
    """Pop up the notices no open app showed; once an hour, look for what doctor finds and a newer release."""
    return service.show_waiting()


@module.health
def health(service: NotifyService) -> list[Check]:
    """How notices reach you: the web app, the daemon's native notifier, or neither."""
    return service.health()


__all__ = [
    "Channel",
    "Cleaned",
    "Delivered",
    "Installed",
    "NoticeList",
    "NotifyService",
    "NotifySettings",
    "Opened",
    "PushStatus",
    "Resolved",
    "SelfChatStatus",
    "Tested",
    "module",
]

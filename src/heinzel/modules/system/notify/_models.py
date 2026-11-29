"""Models of the notify module: its settings and what its operations return."""

from datetime import datetime
from typing import ClassVar, Literal

from pydantic import BaseModel, Field

from heinzel import ModuleSettings, Notice, NoticeKind


class NotifySettings(ModuleSettings):
    """When hz pops up a desktop notification: the `[system.notify]` table or `HZ_SYSTEM_NOTIFY__*` variables.

    Your user configuration only: a project's `hz.toml` can't decide what interrupts you.
    """

    section_title: ClassVar[str | None] = "Notifications"  # the heading in Settings

    enabled: bool = Field(
        default=True, title="Notifications", description="Keep a list of notices at all; off turns every kind off."
    )
    draft: bool = Field(
        default=True, title="Drafts to approve", description="Notify when a draft is ready to read and approve."
    )
    heinzel: bool = Field(
        default=True,
        title="Heinzel notifications",
        description="Notify when a personal Heinzel checks in.",
    )
    failed: bool = Field(
        default=True, title="Failed runs", description="Notify when a contract run on your daemon failed."
    )
    doctor: bool = Field(
        default=True,
        title="Health problems",
        description="Notify when a health check finds something degraded or down.",
    )
    release: bool = Field(
        default=False, title="New releases", description="Notify when a newer release of Heinzelmännchen is out."
    )
    plugin: bool = Field(
        default=True,
        title="Plugin notices",
        description="Notify when an installed plugin reports something that needs attention.",
    )
    calendar: bool = Field(
        default=False,
        title="Calendar reminders",
        description="Remind you before meetings start and end. The background service reads your calendar about "
        "every 30 seconds, also while the app is closed.",
    )
    sound: bool = Field(
        default=False,
        title="Notification sound",
        description="Play the system notification sound with Heinzel Notifier on macOS.",
    )
    quiet: bool = Field(
        default=False,
        title="Quiet mode",
        description="Keep notices in the list but never pop one up, not even an urgent one.",
    )
    working_hours: bool = Field(
        default=True,
        title="Only in working hours",
        description="Hold notices that aren't urgent until your working hours start, Monday to "
        "Friday, in your time zone (both under Your profile).",
    )
    per_hour: int = Field(
        default=6,
        ge=0,
        le=60,
        title="Pop-ups per hour",
        description="At most this many pop-ups an hour; the rest go to the list only.",
        json_schema_extra={"x-unit": "per hour"},
    )
    repeat_hours: int = Field(
        default=24,
        ge=0,
        le=24 * 30,
        title="Drop repeats within",
        description="The same notice again within this many hours is dropped.",
        json_schema_extra={"x-unit": "hours"},
    )
    native: bool = Field(
        default=True,
        title="System notifications",
        description="Let the daemon show system notifications (Heinzel Notifier on macOS, "
        "notify-send on Linux) when no web app is open.",
    )

    chat_notifications: bool = Field(
        default=False,
        title="Notices also in chat",
        description="Also send every notice that pops up to your own direct messages, through your chat connector, "
        "if it can. The app keeps showing them.",
        json_schema_extra={"x-hidden": True},
    )
    chat_questions: bool = Field(
        default=False,
        title="Questions also in chat",
        description="Also ask a Heinzel's questions in your own direct messages, through your chat connector, if it "
        "can: its whole message, which may quote what it read. The first answer counts, in the app or in chat.",
        json_schema_extra={"x-hidden": True, "x-live": True},
    )
    chat_wait_minutes: int = Field(
        default=5,
        ge=1,
        le=60,
        title="Wait for a chat answer",
        description="How long a question waits for your answer in chat; then it stays open in the app.",
        json_schema_extra={"x-unit": "minutes", "x-hidden": True, "x-live": True},
    )

    push: bool = Field(
        default=False,
        title="Push to your devices",
        description="Also push every notice that pops up to the iPhone, iPad and Mac apps you registered, end-to-end "
        "encrypted through the Heinzel push relay. Needs the preview feature push_notices.",
        json_schema_extra={"x-hidden": True, "x-live": True},
    )
    push_draft: bool = Field(
        default=True,
        title="Push drafts",
        description="Push drafts to approve to your devices too, when push is on.",
        json_schema_extra={"x-hidden": True, "x-live": True},
    )
    push_heinzel: bool = Field(
        default=True,
        title="Push Heinzel notifications",
        description="Push Heinzel notifications to your devices too, when push is on.",
        json_schema_extra={"x-hidden": True, "x-live": True},
    )
    push_failed: bool = Field(
        default=True,
        title="Push failed runs",
        description="Push failed runs to your devices too, when push is on.",
        json_schema_extra={"x-hidden": True, "x-live": True},
    )
    push_doctor: bool = Field(
        default=True,
        title="Push health problems",
        description="Push health problems to your devices too, when push is on.",
        json_schema_extra={"x-hidden": True, "x-live": True},
    )
    push_release: bool = Field(
        default=True,
        title="Push new releases",
        description="Push new releases to your devices too, when push is on.",
        json_schema_extra={"x-hidden": True, "x-live": True},
    )
    push_plugin: bool = Field(
        default=True,
        title="Push plugin notices",
        description="Push plugin notices to your devices too, when push is on.",
        json_schema_extra={"x-hidden": True, "x-live": True},
    )
    push_calendar: bool = Field(
        default=True,
        title="Push calendar reminders",
        description="Push calendar reminders to your devices too, when push is on.",
        json_schema_extra={"x-hidden": True, "x-live": True},
    )

    ignored_in_project: ClassVar[frozenset[str]] = frozenset(
        {
            "chat_notifications",
            "chat_questions",
            "push",
            "push_draft",
            "push_heinzel",
            "push_failed",
            "push_doctor",
            "push_release",
            "push_plugin",
            "push_calendar",
            "chat_wait_minutes",
            "enabled",
            "draft",
            "heinzel",
            "failed",
            "doctor",
            "release",
            "plugin",
            "calendar",
            "sound",
            "quiet",
            "working_hours",
            "per_hour",
            "repeat_hours",
            "native",
        }
    )

    def wants(self, kind: NoticeKind) -> bool:
        """Whether notices of `kind` are recorded at all; a test always is, unless everything is off."""
        if not self.enabled:
            return False
        return kind is NoticeKind.TEST or bool(getattr(self, kind.value))

    def pushes(self, kind: NoticeKind) -> bool:
        """Whether notices of `kind` that pop up are also pushed to your devices (ADR 0176)."""
        if not (self.enabled and self.push) or self.quiet:
            return False
        return kind is NoticeKind.TEST or bool(getattr(self, f"push_{kind.value}", False))


class NoticeList(BaseModel):
    """The latest notices, and how they reach you on this machine."""

    notices: list[Notice] = Field(description="The latest notices, newest first.")
    waiting: int = Field(description="How many of them wait to pop up: due, or held until your working hours.")
    native: str = Field(description="How the daemon pops them up when no web app is open, in words.")


class Delivered(BaseModel):
    """What `ack` marked as shown."""

    delivered: list[str] = Field(description="Ids of the notices that weren't marked as shown before.")


ChannelName = Literal["web", "native", "daemon"]
ChannelState = Literal["shown", "ready", "closed", "blocked", "missing", "off", "unknown"]
ChannelFix = Literal["open-settings", "install-notifier", "install-daemon", "turn-on"]


class Channel(BaseModel):
    """One way a notice can reach you, and whether it can now."""

    name: ChannelName = Field(
        description="`web`: the open web app; `native`: the system's pop-ups (Heinzel Notifier on macOS); `daemon`: "
        "the background ticks that hand due notices to the native notifier when no web app is open."
    )
    state: ChannelState = Field(
        description="`shown`: it popped the test up now; `ready`: it can; `closed`: no web app is open; `blocked`: the "
        "system refuses it; `missing`: not installed; `off`: turned off in the settings; `unknown`: can't tell."
    )
    detail: str = Field(description="Why, in words, with the system's own reason when it gave one.")
    fix: ChannelFix | None = Field(default=None, description="What fixes it, for a button; none when nothing must.")
    command: str | None = Field(default=None, description="The command that fixes it in a terminal, if one does.")


class Tested(BaseModel):
    """What `test` recorded, how each way of reaching you stands, and whether anything can pop it up."""

    notice: Notice = Field(description="The test notice.")
    native: str | None = Field(
        description="`shown` when the native notifier popped it up now, else why not; none when not asked to."
    )
    channels: list[Channel] = Field(
        default_factory=list[Channel], description="The web app, the native notifier, the daemon."
    )
    pops_up: bool = Field(
        default=True,
        description="Whether anything pops the test up: it was shown, a web app is open, or the daemon hands it to a "
        "native notifier that may show it. False means nothing will: see the channels' fixes.",
    )


class Cleaned(BaseModel):
    """What `clean` did to leftover Heinzel Notifier processes."""

    ended: int = Field(description="How many leftover Heinzel Notifier processes were ended.")
    running: int = Field(description="How many are still running; a notification being posted is seconds old.")
    unregistered: int = Field(
        description="How many other copies of the app macOS no longer lists in System Settings > Notifications."
    )


class Opened(BaseModel):
    """Whether the system's notification settings were opened."""

    opened: bool = Field(description="Whether they were opened on this machine.")
    message: str = Field(description="What happened, or what to open by hand.")


class Installed(BaseModel):
    """What `install` did: the notifier, where it lives, and how the test went."""

    notifier: str | None = Field(description="The native notifier: heinzel-notifier, osascript, notify-send, or none.")
    path: str | None = Field(default=None, description="Where Heinzel Notifier is installed; none elsewhere.")
    state: str | None = Field(default=None, description="current, installed, outdated or missing; none elsewhere.")
    previous: str | None = Field(default=None, description="What was installed before: current, outdated or missing.")
    detail: str | None = Field(default=None, description="Why Heinzel Notifier could not be updated, if it could not.")
    shown: bool = Field(description="Whether the test notification was handed to the system.")
    problem: str | None = Field(default=None, description="Why it wasn't, or why there is no notifier.")
    next: list[str] = Field(default_factory=list, description="What to do now, in words.")


class Archived(BaseModel):
    """One original file as archived."""

    name: str = Field(description="The file's name in the notification store.")
    sha256: str = Field(description="SHA-256 of its bytes.")
    size: int = Field(description="Its size in bytes.")
    mode: str = Field(description="Its permission bits, octal.")
    modified: datetime = Field(description="When it was last modified.")


class Recovered(BaseModel):
    """What `recover` found in the notification store and, with `--apply`, what it did."""

    state: Literal["healthy", "recoverable", "recovered", "refused"] = Field(
        description="`healthy`: nothing to do; `recoverable`: the legacy shape, run again with --apply; "
        "`recovered`: archived and restarted; `refused`: not a shape recovery may touch, nothing changed."
    )
    detail: str = Field(description="What was found or done, without notice content.")
    notices: int = Field(default=0, description="Legacy notices kept in the history, none of which pops up again.")
    keys: int = Field(default=0, description="Replay keys taken from the kept notices' own keys; none are invented.")
    resolved: int = Field(
        default=0,
        description="Notices whose condition holds, such as a stale release notice: resolved with --apply, else found.",
    )
    receipt: str | None = Field(default=None, description="The recovery's archive directory, with its receipt.")


class SelfChatUse(BaseModel):
    """One use of the self channel: whether the chat connector can carry it, and whether you switched it on."""

    supported: bool = Field(description="Whether the bound chat connector serves the method this use needs.")
    on: bool = Field(description="Whether it is switched on in `[system.notify]`.")


class SelfChatStatus(BaseModel):
    """Whether notices and questions also reach you in chat, and through which connector (ADR 0160)."""

    adapter: str | None = Field(
        description="The chat connector that would be used, such as `slack`; none when no bound one can message you."
    )
    notifications: SelfChatUse = Field(description="Notices also sent to your own direct messages.")
    questions: SelfChatUse = Field(description="A Heinzel's questions also asked in your own direct messages.")
    wait_minutes: int = Field(description="How long a question waits for an answer in chat.")
    detail: str = Field(description="How it stands, in words, with what to do when nothing can carry it.")

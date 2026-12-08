"""The countdown submodule of org: what hz does for others when you extend a running meeting (ADR 0185).

Both switches are off until you turn them on, and only your own files can: a project's hz.toml never decides that hz
messages people or changes meetings in your name. What they do runs in the background after the countdown's extend
and never holds it up or fails it.
"""

from typing import ClassVar

from pydantic import Field

from heinzel import Module, ModuleSettings


class MeetingSettings(ModuleSettings):
    """What extending a meeting also does: the `[org.countdown]` table or `HZ_ORG_COUNTDOWN__<KEY>`."""

    section_title: ClassVar[str | None] = "Meeting countdown"

    ignored_in_project: ClassVar[frozenset[str]] = frozenset({"extend_notify_slack", "extend_updates_calendar"})

    extend_notify_slack: bool = Field(
        default=False,
        title="Tell your next meeting on Slack when you extend",
        description="When an extension makes you late for your next meeting, Heinzel messages its organizer on Slack "
        '(or, if you organize it, its first guest who accepted): "I\'m stuck in X, will be N min late for Y." '
        "Needs the Slack connector with the users:read.email scope: reinstall the Slack app from `hz slack manifest` "
        "if it was installed before.",
    )
    extend_updates_calendar: bool = Field(
        default=False,
        title="Move meetings you organize when you extend",
        description="When you extend a meeting you organize, Heinzel moves its end in your calendar; when the "
        "extension runs into your next meeting and you organize that too, its start moves to the new end. Only that "
        "one occurrence changes, never one you don't organize, and the calendar sends its guests the usual update.",
    )


module = Module("countdown", "What extending a meeting in the countdown also does: a Slack message, calendar moves.")
module.settings(MeetingSettings)

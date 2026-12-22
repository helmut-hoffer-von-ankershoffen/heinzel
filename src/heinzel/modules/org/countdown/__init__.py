"""The countdown submodule of org: its switches.

What hz does for others when you extend a running meeting (ADR 0185), and whether the pop-up shows titles (ADR 0191).

Only the week's line is on until you turn it off, and only your own files can: a project's hz.toml never decides that hz
messages people or changes meetings in your name. What they do runs in the background after the countdown's extend
and never holds it up or fails it.
"""

from typing import ClassVar, Literal

from pydantic import Field

from heinzel import Module, ModuleSettings


class MeetingSettings(ModuleSettings):
    """The switches of the countdown: the `[org.countdown]` table or `HZ_ORG_COUNTDOWN__<KEY>`."""

    section_title: ClassVar[str | None] = "Meeting countdown"

    ignored_in_project: ClassVar[frozenset[str]] = frozenset(
        {"extend_notify_slack", "extend_updates_calendar", "hide_titles", "week_line", "invitations"}
    )

    extend_notify_slack: bool = Field(
        default=False,
        title="Tell your next meeting on Slack when you extend",
        description="If extending makes you late, Slack-message your next meeting's organizer (yours: its first "
        "accepted guest); needs the Slack app reinstalled from its current manifest, which reads people's email.",
        json_schema_extra={"x-live": True},  # read again with every extend
    )
    extend_updates_calendar: bool = Field(
        default=False,
        title="Move your own meetings when you extend",
        description="Move the end of a meeting you organize, and the start of your next one if you organize it, to "
        "the new end; only that occurrence, and its guests get the calendar's usual update.",
        json_schema_extra={"x-live": True},  # read again with every extend
    )
    hide_titles: bool = Field(
        default=False,
        title="Hide titles in the pop-up",
        description="For when you share your screen or show it on a second display: hz can't know about either. On a "
        "mirrored display they are hidden anyway.",
        json_schema_extra={"x-live": True},  # read again with every look at the countdown
    )
    invitations: Literal["pop-up", "menu", "off"] = Field(
        default="pop-up",
        title="Invitations",
        description="Where new invitations show, with Accept, Maybe and Decline: as a small silent card on your Mac "
        "when you are free, only in the calendar and its menu, or not at all.",
        json_schema_extra={"x-live": True},  # read again with every look at the countdown
    )
    week_line: bool = Field(
        default=True,
        title="Show how your week's meetings ended",
        description="One quiet line in your calendar, for you alone: how many meetings ended in time, as far as your "
        "clicks tell. Kept on this computer for a week, without titles or people; off deletes it.",
        json_schema_extra={"x-live": True},  # read again with every look at the countdown
    )


module = Module("countdown", "What extending a meeting in the countdown also does: a Slack message, calendar moves.")
module.settings(MeetingSettings)

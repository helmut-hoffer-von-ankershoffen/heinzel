"""The org module: who you are to hz and, later, whom you work with: your team, org and company (ADR 0024).

Your profile (handle, role, time zone, working hours, GitHub login, coding agent) is asked once by `hz setup` and kept
in your user configuration, `[org]`; nothing about you is written to a repository by this module. Other modules ask
for `ProfileService` by type to learn who is acting.
"""

from collections.abc import Mapping
from typing import Annotated, Any

from pydantic import BaseModel, Field, ValidationError
from rich.console import RenderableType

from heinzel import (
    ByArguments,
    Calendar,
    Check,
    ConfigEditor,
    HeinzelError,
    Kernel,
    Module,
    NoticeKind,
    Notifications,
    Prompter,
    Status,
)
from heinzel.kernel import CapabilityView
from heinzel.modules.org._agenda import (
    Agenda,
    CalendarSelection,
    CalendarWeek,
    local_now,
    read_agenda,
    read_week,
    status_item,
)
from heinzel.modules.org._models import ROLES, OrgSettings, Profile
from heinzel.modules.org._profile import ProfileService, ask_profile
from heinzel.modules.org._reminder_maintenance import CalendarMaintenance
from heinzel.modules.org._reminder_service import (
    UNVERIFIED,
    installed,
    lifecycle,
    manual_removal,
    unit_path,
    unit_problem,
    verify_binding,
)
from heinzel.modules.org._reminder_service import Profile as ReminderProfile
from heinzel.modules.org._reminder_service import install as install_reminders
from heinzel.modules.org._reminder_service import status as reminder_service_status
from heinzel.modules.org._reminder_service import uninstall as uninstall_reminders
from heinzel.modules.org._reminder_worker import WorkerReads
from heinzel.modules.org._reminder_worker import run as run_reminders
from heinzel.modules.org._sync import SyncItem, SyncReport, SyncService, render_sync


def render_agenda(agenda: Agenda) -> RenderableType:
    """The meeting now and the next one, one line each, or why they can't be read and what to run."""
    from heinzel.modules.org._render import render_agenda  # noqa: PLC0415 - CLI presentation is loaded only when rendered

    return render_agenda(agenda)


def render_profile(profile: Profile) -> RenderableType:
    """The profile as a table of settings, and what to run when something is missing."""
    from heinzel.modules.org._render import render_profile  # noqa: PLC0415 - CLI presentation is loaded only when rendered

    return render_profile(profile)


module = Module("org", "Your profile, and the team, org and company you work with.")
module.settings(OrgSettings)
module.service(ProfileService, ProfileService.from_config)
module.service(CalendarMaintenance)
module.service(SyncService)

CalendarOffset = Annotated[int, Field(ge=-52, le=52, description="Weeks before or after this week.")]
CALENDAR_QUERY_LIMIT = 32_768
# An ASCII-escaped supplementary Unicode code point can take 12 bytes; 100 full-length IDs plus the adapter
# and JSON framing fit in 2 MiB even when the ASCII adapter name is also escaped.
CALENDAR_BODY_LIMIT = 2 * 1024 * 1024


# Your name and email are in it; a web page can reach a local REST server, so the CLI, MCP and the web head (which
# needs its session token) get it, like drafts.
@module.operation(render=render_profile, heads={"cli", "mcp", "web"}, audience="everyday")
def show(service: ProfileService) -> Profile:
    """Show your profile: who you are, your role, time zone and working hours, and what is still missing."""
    return service.profile()


# Your meetings, with their attendees, are as private as your profile: the CLI, MCP and the web head (its footer, behind
# the session token) get it, never the unauthenticated REST head. Optional: without a calendar it says how to connect
# one instead of failing, and doctor stays green for everyone who has none.
@module.operation(render=render_agenda, heads={"cli", "mcp", "web"}, requires=["calendar:read"], optional=True)
def agenda(calendar: Calendar, view: CapabilityView, settings: OrgSettings) -> Agenda:
    """Show the meeting you are in now and your next one, from your calendar, or how to connect one."""
    return read_agenda(calendar, view, local_now(settings.timezone))


@module.operation(name="calendar-reminders-install", read_only=False, heads={"cli", "web"})
def calendar_reminders_install(
    confirm: Annotated[
        bool, Field(description="Confirm installing a persistent login worker for this profile.")
    ] = False,
) -> str:
    """Install a supervised worker; separately enable calendar reminders to consent to background reads.

    Raises:
        HeinzelError: If persistent setup has not been explicitly confirmed.
    """
    if not confirm:
        msg = "Confirm reminder setup to install a login worker. Calendar read consent remains a separate setting."
        raise HeinzelError(msg)
    return install_reminders()


@module.operation(name="calendar-reminders-uninstall", read_only=False, heads={"cli", "web"})
def calendar_reminders_uninstall(
    confirm: Annotated[bool, Field(description="Confirm removing this profile's reminder login worker.")] = False,
) -> str:
    """Stop and remove the supervised calendar reminder worker.

    Raises:
        HeinzelError: If removal has not been explicitly confirmed.
    """
    if not confirm:
        msg = "Confirm removing the reminder worker for this profile."
        raise HeinzelError(msg)
    return uninstall_reminders()


class CalendarReminderStatus(BaseModel):
    """Whether calendar reads are enabled and what the supervisor reports."""

    enabled: bool = Field(description="Whether this profile permits background calendar reads and reminders.")
    service: str = Field(
        description="The local supervisor state for the selected calendar reminder profile: `not installed`, "
        "`changed` (edited or replaced by a link outside Heinzel), `unverified` (written for another hz "
        "installation, or this one can't be verified), `loaded`, `running` or `unknown`."
    )
    unit: str | None = Field(
        default=None,
        description="This profile's service file relative to your home (`~/Library/LaunchAgents/….plist`); none "
        "where reminders are not supported.",
    )


@module.operation(name="calendar-reminders-status", heads={"cli", "web"})
def calendar_reminders_status(notifications: Notifications) -> CalendarReminderStatus:
    """Show calendar reminder consent and the supervised worker's state."""
    return CalendarReminderStatus(
        enabled=notifications.enabled(NoticeKind.CALENDAR), service=reminder_service_status(), unit=unit_path()
    )


REINSTALL = "`hz org calendar-reminders-install --confirm`"


def calendar_reminders() -> list[Check]:
    """The calendar reminder service file is the one Heinzel wrote; a changed one names its file and the way out."""
    if not installed():
        return []
    problem = unit_problem()
    if problem is None:
        return [Check(name="calendar reminders", status=Status.UP, detail="service file unchanged")]
    unit = unit_path()
    detail = (
        f"{unit} was written for another hz installation, or this one can't be verified; Heinzel leaves it alone."
        if problem == UNVERIFIED
        else f"{unit} was changed outside Heinzel; Heinzel leaves it alone."
    )
    try:
        removal = manual_removal()
    except HeinzelError:
        removal = f"remove {unit}"
    return [
        Check(
            name="calendar reminders",
            status=Status.DEGRADED,
            detail=detail,
            fix=f"To keep reminders, stop and remove it yourself with {removal}, then run {REINSTALL}.",
        )
    ]


@module.operation(name="calendar-reminder-worker", read_only=False, heads={"cli"})
def calendar_reminder_worker(kernel: Kernel) -> None:
    """Run the supervised calendar reminder worker until its periodic restart."""
    selected = ReminderProfile.selected()
    with lifecycle(selected):
        verify_binding()
        notifications = kernel.resolve(Notifications)
    run_reminders(WorkerReads(lambda: kernel.call(agenda), lambda: lifecycle(selected)), notifications)


@module.operation(heads={"cli", "mcp", "web"}, requires=["calendar:read"], optional=True)
def calendar(
    calendar: Calendar,
    view: CapabilityView,
    settings: OrgSettings,
    offset: CalendarOffset = 0,
    selection: Annotated[
        str, Field(max_length=CALENDAR_QUERY_LIMIT, description="Calendar exclusions and their adapter as JSON.")
    ] = "",
) -> CalendarWeek:
    """Show a week from your connected calendar.

    Raises:
        HeinzelError: If the calendar selection is invalid.
    """
    try:
        chosen = CalendarSelection.model_validate_json(selection) if selection else CalendarSelection()
    except ValidationError:
        msg = "The calendar selection is invalid."
        raise HeinzelError(msg) from None
    return read_week(calendar, view, local_now(settings.timezone), offset, chosen)


class CalendarWeekSelection(CalendarSelection):
    """Browser calendar exclusions for one week."""

    # Use the adapter slug grammar of Module.provides. An empty name still means no adapter selected.
    adapter: str = Field(default="", pattern=r"^(?:[a-z][a-z0-9-]*)?$", max_length=CALENDAR_QUERY_LIMIT)
    offset: CalendarOffset = 0


# The web stream accepts large selections in its authenticated JSON body without putting opaque IDs in the URL.
@module.operation(
    private=True, heads={"web"}, requires=["calendar:read"], optional=True, request_body_limit=CALENDAR_BODY_LIMIT
)
def calendar_selection(
    calendar: Calendar,
    view: CapabilityView,
    settings: OrgSettings,
    selection: CalendarWeekSelection,
) -> CalendarWeek:
    """Read a calendar week with the browser's current calendar exclusions."""
    return read_week(calendar, view, local_now(settings.timezone), selection.offset, selection)


# The web app's status bar shows it (ADR 0056): a view over `agenda`, so it is gated and private like the operation.
module.status(source="agenda", name="meeting", order=800)(status_item)


@module.health
def profile(service: ProfileService, recommendations: SyncService) -> list[Check]:
    """Your profile, drift from what your team recommends, and a reminder service file changed outside Heinzel."""
    found = service.profile()
    drift = [*recommendations.health(), *calendar_reminders()]
    if not found.complete:
        return [
            Check(
                name="profile",
                status=Status.DEGRADED,
                detail=f"missing {', '.join(found.missing)}",
                fix=f"Run `{found.fix}`",
            ),
            *drift,
        ]
    detail = f"{found.handle}, {found.role}, {found.timezone} {found.working_hours}"
    return [Check(name="profile", status=Status.UP, detail=detail), *drift]


def _accepts(arguments: Mapping[str, Any]) -> bool:
    """Whether `sync` applies recommendations to the user file: a settings change, so an agent's call waits."""
    return arguments.get("accept") is not None


# It writes your configuration on your say-so; a web page can reach a local REST server, so the CLI and MCP get it.
@module.operation(
    read_only=False,
    render=render_sync,
    heads={"cli", "mcp"},
    audience="everyday",
    agents=ByArguments("direct", "approve", _accepts, "when it applies recommendations"),
)
def sync(
    service: SyncService,
    accept: Annotated[
        str | None,
        Field(description="Recommendations to apply, by id and comma-separated (binding:documents), or all."),
    ] = None,
) -> SyncReport:
    """Show what your team recommends beside what you have; apply only what you accept, to your user file."""
    return service.sync(accept)


@module.setup(required=True, phase="identity")
def setup(settings: OrgSettings, prompter: Prompter, editor: ConfigEditor) -> None:
    """Tell hz who you are; what your gh and gws logins and this machine say is found, the rest is asked once."""
    prompter.say("Your profile is kept on this machine only; nothing goes into a repository.")
    path = ask_profile(settings, prompter, editor)
    prompter.say(
        f"Saved to {path}. `hz org show` shows it; correct one part with e.g. `hz system config set org.role engineer`."
    )


__all__ = [
    "ROLES",
    "Agenda",
    "OrgSettings",
    "Profile",
    "ProfileService",
    "SyncItem",
    "SyncReport",
    "SyncService",
    "module",
]

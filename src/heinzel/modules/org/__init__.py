"""The org module: who you are to hz and, later, whom you work with: your team, org and company (ADR 0024).

Your profile (handle, role, time zone, working hours, GitHub login, coding agent) is asked once by `hz setup` and kept
in your user configuration, `[org]`; nothing about you is written to a repository by this module. Other modules ask
for `ProfileService` by type to learn who is acting.
"""

__lazy_modules__ = [
    "heinzel.modules.org._attention_service",
    "heinzel.modules.org._extend_followup",
    "heinzel.modules.org._extend_run",
    "heinzel.modules.org._extend_settings",
    "heinzel.modules.org._meeting_beside",
    "heinzel.modules.org._reminder_looks",
    "heinzel.modules.org._reminder_reads",
    "heinzel.modules.org._reminder_service",
    "heinzel.modules.org._reminder_worker",
]

from collections.abc import Callable, Mapping
from datetime import date, datetime, time, timedelta
from http import HTTPStatus
from pathlib import Path
from typing import Annotated, Any, Literal

from pydantic import BaseModel, Field, ValidationError
from rich.console import RenderableType

from heinzel import (
    CALENDAR_CONTRACT,
    ByArguments,
    Calendar,
    CalendarHeinzel,
    Check,
    Config,
    ConfigEditor,
    Event,
    EventChange,
    HeinzelError,
    JobInactive,
    Kernel,
    Mail,
    MailDraft,
    Module,
    NoticeKind,
    Notifications,
    Prompter,
    Status,
    Window,
    WorkingLocation,
)
from heinzel.kernel import CapabilityView, DaemonAttestation, Requirement
from heinzel.modules.org._agenda import (
    CALENDAR,
    CALENDAR_WRITE,
    Agenda,
    CalendarSelection,
    CalendarWeek,
    local_now,
    location_editable,
    read_agenda,
    read_week,
    status_item,
)
from heinzel.modules.org._attention_drafts import Draft, Writes
from heinzel.modules.org._attention_service import (
    Via,
    answer_invitation,
    countdown_enabled,
    push_due,
    read_events,
    serve_act,
    serve_read,
)
from heinzel.modules.org._contract_check import (
    CalendarContractReport,
    check_events,
    contract_status,
    render_contract,
)
from heinzel.modules.org._extend_followup import Extension, LateNotice, in_background, sender
from heinzel.modules.org._extend_run import Ways, follow
from heinzel.modules.org._extend_settings import meeting_settings
from heinzel.modules.org._invitation_service import AHEAD as INVITED_AHEAD
from heinzel.modules.org._invitation_service import Around, InvitationReads, invited, pops_up, waiting
from heinzel.modules.org._invitation_service import answer as answer_invited
from heinzel.modules.org._meeting_beside import cards, marked
from heinzel.modules.org._meetings import MeetingCards, Now
from heinzel.modules.org._meetings_cache import Loaders, MeetingsCache
from heinzel.modules.org._models import ROLES, OrgSettings, Profile
from heinzel.modules.org._profile import ProfileService, ask_profile
from heinzel.modules.org._reminder_looks import LastLook, Outages
from heinzel.modules.org._reminder_maintenance import CalendarMaintenance
from heinzel.modules.org._reminder_reads import around
from heinzel.modules.org._reminder_service import Profile as ReminderProfile
from heinzel.modules.org._reminder_service import (
    home_relative,
    lifecycle,
    retire,
    unit_path,
    unit_state,
    verify_binding,
)
from heinzel.modules.org._reminder_service import install as install_reminders
from heinzel.modules.org._reminder_service import status as reminder_service_status
from heinzel.modules.org._reminder_service import uninstall as uninstall_reminders
from heinzel.modules.org._reminder_worker import WorkerReads
from heinzel.modules.org._reminder_worker import run as run_reminders
from heinzel.modules.org._selection import CalendarChoice
from heinzel.modules.org._steady import LastGood, unless_signed_out
from heinzel.modules.org._sync import SyncItem, SyncReport, SyncService, render_sync
from heinzel.services.core._attention import (
    AttentionAnswer,
    AttentionRead,
    CalendarEvents,
    Speaker,
    speaker_of,
)
from heinzel.services.core._calendar_reminders import say_unread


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
module.service(CalendarChoice)
module.service(SyncService)
module.service(MeetingsCache)
module.service(LastGood)
module.service(InvitationReads)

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
def agenda(calendar: Calendar, view: CapabilityView, settings: OrgSettings, choice: CalendarChoice) -> Agenda:
    """Show the meeting you are in now and your next one, from your selected calendars (all by default)."""
    return read_agenda(calendar, view, local_now(settings.timezone), choice)


# The separate login worker of ADR 0126, kept for the tick mode: with the resident background service reminders are its
# task, so the web app offers turning on the background service instead (ADR 0169).
@module.operation(name="calendar-reminders-install", read_only=False, heads={"cli"})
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
        description="running, paused (the background service is paused), not installed, loaded, unknown, changed "
        "(the separate reminder service was changed outside Heinzel) or unverified (it runs another hz)."
    )
    owner: str | None = Field(
        default=None, description="Who runs them: daemon (the background service) or worker (the separate service)."
    )
    unit: str | None = Field(
        default=None, description="The changed or unverified separate reminder service file, home as ~."
    )


REMINDER_TASK = "org:calendar-reminders"


@module.operation(name="calendar-reminders-status", heads={"cli", "web"})
def calendar_reminders_status(notifications: Notifications, kernel: Kernel) -> CalendarReminderStatus:
    """Show calendar reminder consent and who delivers them: the background service or the separate worker."""
    enabled = notifications.enabled(NoticeKind.CALENDAR)
    daemon = kernel.resolve(DaemonAttestation) if kernel.provides(DaemonAttestation) else None
    if daemon is not None and daemon.task_running(REMINDER_TASK):
        return CalendarReminderStatus(enabled=enabled, service="running", owner="daemon")
    service = reminder_service_status()
    if service in {"changed", "unverified"}:
        path = unit_path()
        return CalendarReminderStatus(
            enabled=enabled, service=service, unit=home_relative(path) if path is not None else None
        )
    if service == "not installed" and daemon is not None and daemon.paused():
        return CalendarReminderStatus(enabled=enabled, service="paused", owner="daemon")
    return CalendarReminderStatus(
        enabled=enabled, service=service, owner="worker" if service in {"running", "loaded"} else None
    )


# The meeting countdown. No head exposes these: the web head's own routes call them, behind the widget credential to
# read and a device's signed request to act. The events are a read of their own, so the calendar stays optional.
@module.operation(
    name="attention-events",
    private=True,
    heads=set(),
    requires=["calendar:read"],
    optional=True,
    health_feature="attention_countdown",
)
def attention_events(  # noqa: PLR0913, PLR0917 - the injected lets
    calendar: Calendar,
    kernel: Kernel,
    view: CapabilityView,
    settings: OrgSettings,
    choice: CalendarChoice,
    last: LastGood,
) -> CalendarEvents:
    """The events of your selected calendars around now, for the meeting countdown.

    Raises:
        HeinzelError: If no calendar can be read and none was read in the last 12 hours.
    """
    # The zone set in your profile, else this computer's: its city places a room on a day without a working location.
    home = getattr(local_now(settings.timezone).tzinfo, "key", None)
    found = unless_signed_out(kernel, view, last, lambda: read_events(calendar, view, choice, home, last))
    return found.model_copy(update={"me": settings.email or ""})


@module.operation(
    name="reminder-agenda",
    private=True,
    heads=set(),
    requires=["calendar:read"],
    optional=True,
    health_feature="attention_countdown",
)
def reminder_agenda(  # noqa: PLR0913, PLR0917 - the injected lets
    calendar: Calendar,
    kernel: Kernel,
    view: CapabilityView,
    settings: OrgSettings,
    choice: CalendarChoice,
    last: LastGood,
) -> Agenda:
    """The agenda the reminders and the cards go by: a calendar that can't be read is known from its last good read."""
    now = local_now(settings.timezone)
    return read_agenda(
        calendar,
        view,
        now,
        choice,
        lambda: around(kernel.call(attention_events), last, now, settings.working_hours, _outages()),
    )


def _going_on(kernel: Kernel) -> bool:
    """Whether last good reads are kept: while the countdown or the reminders are on."""
    if countdown_enabled():
        return True
    return kernel.provides(Notifications) and kernel.resolve(Notifications).enabled(NoticeKind.CALENDAR)


def _counted(kernel: Kernel, settings: OrgSettings, last: LastGood) -> CalendarEvents:
    """The countdown's events (by `kernel.call`); a longer outage is said once, as the reminders say it."""
    found, now = kernel.call(attention_events), local_now(settings.timezone)
    known = around(found, last, now, settings.working_hours, _outages())
    if known.blind is not None and kernel.provides(Notifications):
        say_unread(known, kernel.resolve(Notifications), now)
    return found


def _outages() -> Outages:
    return Outages(Path(ReminderProfile.selected().environment["HZ_STATE_DIR"]))


@module.operation(
    name="invitation-events",
    private=True,
    heads=set(),
    requires=["calendar:read"],
    optional=True,
    health_feature="attention_countdown",
)
def invitation_events(calendar: Calendar, view: CapabilityView, choice: CalendarChoice) -> CalendarEvents:
    """The events of the next days, for the invitations among them."""
    return read_events(calendar, view, choice, ahead=INVITED_AHEAD)


def _invited(kernel: Kernel, view: CapabilityView, *, counting: bool = False) -> tuple[CalendarEvents | None, Around]:
    """The invitations' last read, and what decides what shows."""
    return invited(kernel, view, lambda: kernel.call(invitation_events), counting=counting)


MAIL_WRITE = Requirement.parse("mail:write")


def _writes(kernel: Kernel, view: CapabilityView) -> Writes:
    """Which writes an approved countdown draft could use now; an act needing another one is not offered."""
    mail, calendar = (view.serves(need)[1] is None for need in (MAIL_WRITE, CALENDAR_WRITE))
    switches = meeting_settings()[0]
    notify = switches.extend_notify_slack and sender(kernel) is not None
    return Writes(mail=mail, calendar=calendar, notify=notify, move=switches.extend_updates_calendar)


def _speaker(kernel: Kernel) -> Speaker | None:
    """Who speaks the countdown: the Heinzel that keeps the owner's calendar; the generic one when none can be found."""
    if not kernel.provides(CalendarHeinzel):
        return None
    try:
        return speaker_of(kernel.resolve(CalendarHeinzel).speaker())
    except HeinzelError:
        return None


@module.operation(private=True, heads=set())
def attention(kernel: Kernel, view: CapabilityView, last: LastGood) -> AttentionRead:
    """The meeting countdown to show now, if any."""
    if not _going_on(kernel):
        last.forget()
    read = serve_read(lambda: kernel.call(_counted), _writes(kernel, view), _speaker(kernel))
    shown = meeting_settings()[0]
    counting = read.object is not None or (read.overlap is not None and read.overlap.ask == "now")
    asks = pops_up(*_invited(kernel, view, counting=counting)) if shown.invitations == "pop-up" else None
    return read.model_copy(update={"hide_titles": shown.hide_titles, "invitation": asks})


@module.operation(name="attention-act", read_only=False, private=True, heads=set(), agents="never")
def attention_act(
    kernel: Kernel,
    view: CapabilityView,
    body: Annotated[str, Field(max_length=2048, description="The signed request body, JSON.")],
) -> AttentionAnswer:
    """Answer the meeting countdown; a message or a decline only for a draft the person approved."""
    return _answer(kernel, view, body, "device")


def _answer(kernel: Kernel, view: CapabilityView, body: str, via: Via) -> AttentionAnswer:
    def respond(event: str, response: Literal["accepted", "tentative", "declined"]) -> str | None:
        return kernel.call(attention_respond, event=event, response=response).response

    def deliver(draft: Draft) -> bool:
        if draft.effect in {"decline", "answer"}:
            response = "declined" if draft.effect == "decline" else draft.text
            return kernel.call(attention_respond, event=draft.event, response=response).response == response
        if not draft.mail:
            return True  # a stay-longer that mails nobody: what it does for others follows once it stands
        if not draft.addresses:
            return False
        sent = kernel.call(attention_send, to=draft.addresses, subject=draft.subject, text=draft.text)
        return bool(sent)

    found, around = _invited(kernel, view)
    if (said := answer_invited(found, body, around, lambda: kernel.call(attention_events), respond)) is not None:
        if "answered" in said.body:
            _told(kernel, calendar=True)
        return said
    extended = _follow_up(kernel, view)
    answer = serve_act(
        lambda: kernel.call(attention_events), body, _writes(kernel, view), deliver, _speaker(kernel), via, extended
    )
    if answer.status == HTTPStatus.OK and "draft" not in answer.body:
        _told(kernel, calendar=bool({"answered", "declined"} & answer.body.keys()))
    return answer


def _told(kernel: Kernel, *, calendar: bool) -> None:
    """After an act: every iPhone reads the countdown again, the cards a changed `calendar`."""
    if calendar:
        kernel.resolve(MeetingsCache).forget()
    if kernel.provides(Notifications):
        in_background(kernel.resolve(Notifications).refresh_countdown)


def _follow_up(kernel: Kernel, view: CapabilityView) -> Callable[[Extension], None]:
    """What an extend also does for others, started in the background; returns at once (ADR 0185)."""

    def mail(notice: LateNotice) -> bool:
        return bool(kernel.call(attention_send, to=[notice.to], subject="Running late", text=notice.text))

    def move(event: str, change: EventChange) -> object:
        return kernel.call(attention_move, event=event, start=change.start, end=change.end)

    can = _writes(kernel, view)
    ways = Ways(mail=mail if can.mail else None, move=move if can.calendar else None)

    def start(extension: Extension) -> None:
        in_background(lambda: follow(kernel, extension, ways))

    return start


# The web app does what the native apps do (owner decision of 2026-12-06, ADR 0181): the same actions for a signed-in
# web session, behind the web head's own authentication, origin and host checks that every write operation of the web
# head has. The answer carries the HTTP status and body the signed route would serve.
@module.operation(name="attention-web-act", read_only=False, private=True, heads={"web"}, agents="never")
def attention_web_act(
    kernel: Kernel,
    view: CapabilityView,
    body: Annotated[str, Field(max_length=2048, description="The action, JSON, as the signed route takes it.")],
) -> AttentionAnswer:
    """Answer the meeting countdown from a signed-in web session, under a paired device's rules."""
    return _answer(kernel, view, body, "web")


# What an approved countdown draft does, each with only the write it needs. Only `attention-act` calls them, after
# the person's signed approval of the exact draft; no head or agent reaches them.
@module.operation(
    name="attention-send",
    read_only=False,
    private=True,
    heads=set(),
    agents="never",
    requires=["mail:write"],
    health_feature="attention_countdown",
)
def attention_send(mail: Mail, to: list[str], subject: str, text: str) -> str:
    """Send the approved countdown message to the meeting's organiser or guests; the sent message's id."""
    drafted = mail.create_draft(MailDraft(to=to, subject=subject, text=text))
    return mail.send_draft(drafted.id, drafted.content.message.id).id


# What an extend does to the calendar when `org.countdown.extend_updates_calendar` is on (ADR 0185): only the follow-up
# of a countdown extend calls it, for an occurrence the person organizes; no head or agent reaches it.
@module.operation(
    name="attention-move",
    read_only=False,
    private=True,
    heads=set(),
    agents="never",
    requires=["calendar:write"],
    health_feature="attention_countdown",
)
def attention_move(calendar: Calendar, event: str, start: datetime | None = None, end: datetime | None = None) -> Event:
    """Move one occurrence of a meeting you organize; its guests get the calendar's usual update."""
    return calendar.update_event(event, EventChange(start=start, end=end))


@module.operation(
    name="attention-respond",
    read_only=False,
    private=True,
    heads=set(),
    agents="never",
    requires=["calendar:write"],
    health_feature="attention_countdown",
)
def attention_respond(calendar: Calendar, event: str, response: Literal["accepted", "tentative", "declined"]) -> Event:
    """Answer the invitation the person clicked an answer for; its organiser hears from the calendar."""
    return calendar.respond(event, response)


# Reminders as a task of the resident background service (ADR 0169): it runs 0126's worker cycle under the same
# consent and maintenance locks, and retires the separate worker unit for this profile when that is unchanged.
@module.job(resident=True, name="calendar-reminders")
def calendar_reminders(
    kernel: Kernel, notifications: Notifications, view: CapabilityView, last: LastGood
) -> JobInactive | None:
    """Deliver meeting reminders on time, refreshing your calendar about every 30 seconds.

    With the meeting countdown and pushes to an iPhone on, it pushes the countdown's steps instead.
    """
    counting = countdown_enabled()
    going_on = counting or notifications.enabled(NoticeKind.CALENDAR)
    last.look_after(local_now(None), needed=going_on and view.serves(CALENDAR)[0] is not None, counting=counting)
    pushing = countdown_enabled() and notifications.countdown_push_ready()
    selected = ReminderProfile.selected()
    looks = LastLook(Path(selected.environment["HZ_STATE_DIR"]))
    if not pushing and not notifications.enabled(NoticeKind.CALENDAR):
        looks.forget()
        return JobInactive(reason="Calendar reminders are off.")
    if view.serves(CALENDAR)[0] is None:
        return JobInactive(reason="No calendar is connected.")
    if retire(selected) in {"changed", "unverified", "kept"}:
        return JobInactive(
            reason="The separate reminder service was changed outside Heinzel and still runs; doctor names it."
        )
    reads = WorkerReads(
        lambda: kernel.call(reminder_agenda),
        lambda: lifecycle(selected),
        countdown_enabled,
        lambda: push_due(lambda: kernel.call(_counted), notifications, _writes(kernel, view), _speaker(kernel)),
        looks,
    )
    run_reminders(reads, notifications)
    return None


@module.operation(name="calendar-reminder-worker", read_only=False, heads={"cli"})
def calendar_reminder_worker(kernel: Kernel) -> None:
    """Run the supervised calendar reminder worker until its periodic restart."""
    selected = ReminderProfile.selected()
    with lifecycle(selected):
        verify_binding()
        notifications = kernel.resolve(Notifications)
    looks = LastLook(Path(selected.environment["HZ_STATE_DIR"]))
    run_reminders(
        WorkerReads(lambda: kernel.call(reminder_agenda), lambda: lifecycle(selected), countdown_enabled, looks=looks),
        notifications,
    )


@module.operation(heads={"cli", "mcp", "web"}, requires=["calendar:read"], optional=True)
def calendar(  # noqa: PLR0913, PLR0917 - the injected lets and the two request fields
    calendar: Calendar,
    view: CapabilityView,
    settings: OrgSettings,
    choice: CalendarChoice,
    offset: CalendarOffset = 0,
    selection: Annotated[
        str, Field(max_length=CALENDAR_QUERY_LIMIT, description="Calendar exclusions and their adapter as JSON.")
    ] = "",
) -> CalendarWeek:
    """Show a week from your selected calendars (all by default; `selection` overrides for this read).

    Raises:
        HeinzelError: If the calendar selection is invalid.
    """
    try:
        chosen = CalendarSelection.model_validate_json(selection) if selection else CalendarSelection()
    except ValidationError:
        msg = "The calendar selection is invalid."
        raise HeinzelError(msg) from None
    now = local_now(settings.timezone)
    return _editable(marked(read_week(calendar, view, now, offset, chosen, choice), now), view)


def _editable(week: CalendarWeek, view: CapabilityView) -> CalendarWeek:
    """`week`, saying whether its working locations can be set here (the adapter's optional `set_working_location`)."""
    if week.problem is not None:
        return week
    return week.model_copy(
        update={
            "working_location_editable": location_editable(view, week.adapter),
            "answerable": view.serves(CALENDAR_WRITE)[1] is None,
        }
    )


# The one answer every surface draws its meeting cards from (the menu bar window, the app's calendar sidebar, the footer
# and Today): the finished decision, so no client works out "late" or "back to back" itself. The countdown is asked
# only while its feature is on; without it no card is late and none offers an action.
@module.operation(private=True, heads={"web"}, requires=["calendar:read"], optional=True)
def meetings(  # noqa: PLR0913, PLR0917 - the injected lets
    calendar: Calendar,
    view: CapabilityView,
    settings: OrgSettings,
    choice: CalendarChoice,
    kernel: Kernel,
    cache: MeetingsCache,
    last: LastGood,
) -> MeetingCards:
    """Show the meeting cards: what runs now or comes next, what follows, and what may be done."""
    now = local_now(settings.timezone)
    counting, going_on = countdown_enabled(), _going_on(kernel)
    adapter = view.serves(CALENDAR)[0]
    key = (settings.timezone, adapter, tuple(choice.excluded(adapter)) if adapter else (), counting, going_on)
    loaders = Loaders(
        agenda=(
            (lambda: kernel.call(reminder_agenda))
            if going_on
            else (lambda: read_agenda(calendar, view, local_now(settings.timezone), choice))
        ),
        week=lambda: read_week(calendar, view, local_now(settings.timezone), 0, None, choice),
        events=(lambda: read_events(calendar, view, choice, None, last)) if counting else None,
        speaker=lambda: _speaker(kernel),
    )
    reads = cache.reads(key, loaders)
    shown = cards(reads, Now(now, settings.email), _writes(kernel, view))
    return shown.model_copy(update={"invitations": waiting(*_invited(kernel, view))})


@module.operation(
    name="calendar-contract",
    render=render_contract,
    exit_code=contract_status,
    heads={"cli"},
    requires=["calendar:read"],
    optional=True,
)
def calendar_contract(calendar: Calendar, view: CapabilityView, settings: OrgSettings) -> CalendarContractReport:
    """Read this week through your calendar connector; report what fills contract 2 and what is wrong."""
    adapter, problem = view.serves(CALENDAR)
    if adapter is None or problem is not None:
        return CalendarContractReport(
            contract=CALENDAR_CONTRACT,
            problems=[f"No calendar connector can be read: {problem or 'none is bound'}. {view.fix('calendar')}"],
        )
    now = local_now(settings.timezone)
    monday = now.date() - timedelta(days=now.weekday())
    window = Window(
        since=datetime.combine(monday, time(), tzinfo=now.tzinfo),
        until=datetime.combine(monday + timedelta(days=7), time(), tzinfo=now.tzinfo),
    )
    try:
        events = calendar.events(window)
    except Exception as exc:  # noqa: BLE001 - a connector that breaks the contract is the finding
        return CalendarContractReport(
            contract=CALENDAR_CONTRACT, adapter=adapter, problems=[f"Reading the week failed: {exc}"[:300]]
        )
    return check_events(events).model_copy(update={"adapter": adapter})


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
    choice: CalendarChoice,
    selection: CalendarWeekSelection,
) -> CalendarWeek:
    """Read a calendar week; exclusions in the request win, else the selection kept on the server applies."""
    now = local_now(settings.timezone)
    return _editable(marked(read_week(calendar, view, now, selection.offset, selection, choice), now), view)


# The person picks the place in the calendar sidebar and saves it; that choice is the confirmation. Your colleagues
# see your working location, so only the web head, behind its session token, offers it, and never an agent.
@module.operation(
    name="calendar-working-location",
    read_only=False,
    private=True,
    heads={"web"},
    agents="never",
    requires=["calendar:write"],
    # Most calendars are read-only: a calendar that can't write is no Doctor finding; the sidebar offers no edit then.
    health_feature="working_location_edit",
)
def calendar_working_location(
    calendar: Calendar,
    day: Annotated[date, Field(description="The day, in your time zone.")],
    type: Annotated[  # noqa: A002 - the field's name in the contract
        Literal["home", "office", "custom"], Field(description="Home, an office, or a place you name.")
    ],
    label: Annotated[
        str | None, Field(max_length=200, description="The office's or the place's name; none for home.")
    ] = None,
) -> Event:
    """Set where you work on one day: at home, in an office or at a place you name.

    Raises:
        HeinzelError: If a custom place has no name.
    """
    try:
        location = WorkingLocation(type=type, label=label)
    except ValidationError:
        msg = "Name the place you work from."
        raise HeinzelError(msg) from None
    return calendar.set_working_location(day, location)


class CalendarAnswered(BaseModel):
    """The answer an invitation has now."""

    event: str = Field(description="The invitation's id.")
    response: Literal["accepted", "tentative", "declined"] = Field(description="Your answer.")
    written: bool = Field(description="Whether the calendar was written; false when it had this answer already.")


# The person's own click on Accept, Maybe or, after a preview, Decline confirms it (ADR 0059); never an agent.
@module.operation(
    name="calendar-answer",
    read_only=False,
    private=True,
    heads={"web"},
    agents="never",
    requires=["calendar:write"],
    health_feature="attention_countdown",
)
def calendar_answer(  # noqa: PLR0913, PLR0917 - the injected lets and the answer
    calendar: Calendar,
    kernel: Kernel,
    view: CapabilityView,
    event: Annotated[str, Field(min_length=1, max_length=1024, description="The invitation's id, one occurrence.")],
    response: Annotated[Literal["accepted", "tentative", "declined"], Field(description="Your answer.")],
    confirmed: Annotated[
        bool, Field(description="Needed to decline: the person saw what the organiser will get, and confirmed it.")
    ] = False,
) -> CalendarAnswered:
    """Answer one invitation; its organiser hears from the calendar.

    Raises:
        HeinzelError: If declining was not confirmed, another answer is on its way, or the calendar refused this one.
    """
    if response == "declined" and not confirmed:
        msg = "Confirm first that you decline: the organiser gets your answer."
        raise HeinzelError(msg)
    provider = view.serves(CALENDAR)[0] or ""
    written = answer_invitation(
        lambda: kernel.call(attention_events),
        provider,
        event,
        response,
        lambda: calendar.respond(event, response).response,
    )
    _told(kernel, calendar=True)
    return CalendarAnswered(event=event, response=response, written=written)


class CalendarChosen(BaseModel):
    """The calendars switched off for one adapter, as now kept."""

    adapter: str = Field(description="The adapter whose calendar ids these are.")
    excluded: list[str] = Field(description="Ids of the calendars that are not read; all others are.")


# One selection for every surface (sidebar, footer, menu bar, Today, countdown): kept on the server, not per browser.
@module.operation(name="calendar-choose", private=True, read_only=False, heads={"web"}, agents="never")
def calendar_choose(
    choice: CalendarChoice,
    adapter: Annotated[str, Field(pattern=r"^[a-z][a-z0-9-]*$", max_length=100, description="The calendar adapter.")],
    excluded: Annotated[
        list[Annotated[str, Field(min_length=1, max_length=1024)]],
        Field(max_length=100, description="Ids of the calendars to leave out; an empty list reads every calendar."),
    ],
) -> CalendarChosen:
    """Choose which calendars every surface reads; calendars not listed, also later ones, are read."""
    return CalendarChosen(adapter=adapter, excluded=choice.choose(adapter, excluded))


# The web app's status bar shows it (ADR 0056): a view over `agenda`, so it is gated and private like the operation.
module.status(source="agenda", name="meeting", order=800)(status_item)


@module.health
def profile(service: ProfileService, recommendations: SyncService) -> list[Check]:
    """Your profile names your handle, role and time zone; and drift from what your team recommends."""
    found = service.profile()
    drift = recommendations.health()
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
    return [Check(name="profile", status=Status.UP, detail=detail), *drift, *_reminder_unit_checks()]


def _reminder_unit_checks() -> list[Check]:
    """A separate reminder service changed outside Heinzel: name it and how to remove it (isjn, ADR 0133)."""
    state, path = unit_state(), unit_path()
    if state not in {"changed", "unverified"} or path is None:
        return []
    shown = home_relative(path)
    stop = (
        f"launchctl bootout gui/$(id -u) {shown}"
        if path.suffix == ".plist"
        else f"systemctl --user disable --now {path.name}"
    )
    reason = "was changed outside Heinzel" if state == "changed" else "runs another hz than this one"
    return [
        Check(
            name="calendar reminder service",
            status=Status.DEGRADED,
            detail=f"{shown} {reason}, so Heinzel leaves it alone",
            fix=f"Stop it with `{stop}` and delete {shown}; the background service then delivers reminders",
        )
    ]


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
    "Config",
    "OrgSettings",
    "Profile",
    "ProfileService",
    "SyncItem",
    "SyncReport",
    "SyncService",
    "module",
]

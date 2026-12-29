"""The daemon jobs of chats and drafts: a Heinzel's jobs, check-in notices, older schedules, release draft workflows."""

__lazy_modules__ = [
    "heinzel.modules.heinzel._artifact_refresh",
    "heinzel.modules.heinzel._autonomous_schedule",
    "heinzel.modules.heinzel._command_operations",
    "heinzel.modules.heinzel._draft_workflow_operations",
    "heinzel.modules.heinzel._draft_workflow_publication",
    "heinzel.modules.heinzel._job_runs",
    "heinzel.modules.heinzel._own_runs",
    "heinzel.modules.heinzel._rule_runs",
    "heinzel.modules.heinzel._self_chat_questions",
    "heinzel.modules.heinzel._session_crud",
]

import asyncio
import hashlib
from datetime import datetime, timedelta

from pydantic import JsonValue

from heinzel import CatchUp, CurrentUser, HeinzelError, JobInactive, JobLet, Kernel, Notifications
from heinzel.modules.heinzel._artifact_refresh import page_lets
from heinzel.modules.heinzel._autonomous_schedule import AutonomousSchedules, ScheduleBinding
from heinzel.modules.heinzel._command_operations import command_jobs
from heinzel.modules.heinzel._draft_workflow_operations import run_workflow, workflow_jobs
from heinzel.modules.heinzel._draft_workflow_publication import DraftWorkflowPublication
from heinzel.modules.heinzel._job_runs import JobRuns, job_lets
from heinzel.modules.heinzel._own_runs import own_lets
from heinzel.modules.heinzel._rule_runs import RuleRuns
from heinzel.modules.heinzel._self_chat_questions import short_lived_process
from heinzel.modules.heinzel._session_crud import SessionCrud, is_retired


def session_jobs(kernel: Kernel, sessions: SessionCrud | None, schedules: AutonomousSchedules | None) -> list[JobLet]:
    """Check-ins, older schedules and jobs of the owner's Heinzels, then the published release draft workflows."""
    jobs: list[JobLet] = []
    if sessions is not None:
        jobs.extend(check_in_jobs(kernel, sessions))
        jobs.extend(command_jobs(kernel, sessions))
        jobs.extend(page_lets(kernel, sessions))
        if schedules is not None:
            jobs.extend(autonomous_jobs(kernel, sessions, schedules))
            jobs.extend(job_lets(kernel, sessions, JobRuns(kernel, sessions, schedules.chat)))
            jobs.extend(own_lets(kernel, sessions, RuleRuns(kernel, sessions, schedules.chat)))
    if kernel.provides(DraftWorkflowPublication):
        host = kernel.resolve(DraftWorkflowPublication)
        jobs.extend(draft_job(host, session, request) for session, request in workflow_jobs(host))
    return jobs


def draft_job(host: DraftWorkflowPublication, session: str, request: str) -> JobLet:
    def run(slot: datetime) -> JsonValue:
        return run_workflow(host, session, request, slot)

    def unavailable() -> JsonValue:
        msg = "A release workflow requires a daemon schedule slot"
        raise HeinzelError(msg)

    return JobLet(
        name="draft-" + session.lower(),
        func=unavailable,
        run_for_slot=run,
        scheduled_only=True,
        max_tick_interval=timedelta(seconds=300),
        summary="Owner-published recurring release draft",
        schedule="*/5 * * * *",
        timeout=timedelta(seconds=120),
        retries=0,
        catch_up=CatchUp.LATEST,
    )


def autonomous_jobs(kernel: Kernel, sessions: SessionCrud, schedules: AutonomousSchedules) -> list[JobLet]:
    """Compile only exact approved generic schedules; old notices remain separate."""
    if not kernel.provides(CurrentUser):
        return []
    try:
        kernel.resolve(CurrentUser).context()
        heads = sessions.repository.heads()
    except HeinzelError:
        return []
    jobs: list[JobLet] = []
    for head in heads:
        if head.problem:
            continue
        try:
            events = sessions.repository.control_read(head.session).events
            if is_retired(events):
                continue
            requests = [event.key for event in events if event.kind == "agent.schedule-proposed" and event.key]
            for request in requests:
                try:
                    binding = schedules.approved(head.session, request)
                except HeinzelError:
                    continue
                jobs.append(autonomous_job(schedules, binding))
        except HeinzelError:
            continue
    return jobs


def autonomous_job(schedules: AutonomousSchedules, binding: ScheduleBinding) -> JobLet:
    """A daemon tick uses its real slot; the user-approved binding is rechecked at launch.

    The tick ends soon after the turn, so a question the turn asks goes to chat through a detached helper.
    """

    def run(slot: datetime) -> JsonValue:
        with short_lived_process():
            result = asyncio.run(schedules.tick(binding.session_id, binding.request_id, slot))
        return {"status": "quiet-hours" if result is None else "completed"}

    def unavailable() -> JsonValue:
        msg = "An agent schedule requires a daemon schedule slot"
        raise HeinzelError(msg)

    return JobLet(
        name=f"agent-{binding.session_id.lower()}-{hashlib.sha256(binding.request_id.encode()).hexdigest()[:12]}",
        func=unavailable,
        run_for_slot=run,
        scheduled_only=True,
        max_tick_interval=timedelta(seconds=binding.cadence_seconds),
        summary="Approved private agent schedule",
        schedule="* * * * *",
        timeout=timedelta(seconds=binding.timeout_seconds + 30),
        retries=0,
        catch_up=CatchUp.LATEST,
    )


def check_in_jobs(kernel: Kernel, sessions: SessionCrud) -> list[JobLet]:
    """Compile only the current owner's approved five-minute notification records."""
    if not kernel.provides(CurrentUser):
        return []
    try:
        kernel.resolve(CurrentUser).context()
        heads = sessions.repository.heads()
    except HeinzelError:
        return []
    jobs: list[JobLet] = []
    for head in heads:
        if head.problem:
            continue
        try:
            snapshot = sessions.snapshot(head.session)
        except HeinzelError:
            continue
        schedule = snapshot.schedule
        if snapshot.state == "retired" or schedule is None:
            continue
        if schedule.status != "active" or schedule.cron != "*/5 * * * *":
            continue
        jobs.append(
            check_in_job(
                kernel,
                sessions,
                snapshot.session_id,
                snapshot.name,
                schedule.contract_version,
                schedule.revision,
            )
        )
    return jobs


def check_in_job(  # noqa: PLR0913, PLR0917 - the notice names its chat, contract and schedule revision
    kernel: Kernel, sessions: SessionCrud, session_id: str, name: str, contract_version: int, schedule_revision: int
) -> JobLet:
    """Create a deduplicated local check-in notice; this job has no model or external capability."""

    def notify(slot: datetime) -> JsonValue | JobInactive:
        if not kernel.provides(Notifications):
            return JobInactive(reason="local notifications are unavailable")
        return sessions.emit_check_in(
            session_id,
            contract_version,
            schedule_revision,
            slot,
            kernel.resolve(Notifications),
        )

    def unavailable() -> JsonValue | JobInactive:
        msg = "A check-in requires a daemon schedule slot"
        raise HeinzelError(msg)

    unavailable.__qualname__ = f"heinzel:check-in-{session_id}"
    unavailable.__doc__ = f"Send a local scheduled check-in notice for {session_id}."
    return JobLet(
        name=f"check-in-{session_id.lower()}",
        func=unavailable,
        run_for_slot=notify,
        scheduled_only=True,
        max_tick_interval=timedelta(minutes=5),
        summary=f"Scheduled check-in for {name}",
        schedule="*/5 * * * *",
        timeout=timedelta(seconds=10),
        retries=1,
        catch_up=CatchUp.LATEST,
    )

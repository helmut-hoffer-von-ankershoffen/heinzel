"""A Heinzel's role and jobs, what it asks for, and the person's answer (ADR 0194).

What lets a job run, a yes, going on after a pause and *Try it now*, is a press in the signed-in app or a person at a
real terminal. Everything that asks, pauses or takes away can also come from a script or an API token.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._job_commands",
    "heinzel.modules.heinzel._job_journal",
    "heinzel.modules.heinzel._job_left",
    "heinzel.modules.heinzel._job_reads",
    "heinzel.modules.heinzel._job_records",
    "heinzel.modules.heinzel._job_runs",
    "heinzel.modules.heinzel._job_times",
    "heinzel.modules.heinzel._session_crud",
    "heinzel.modules.heinzel._user_chat",
]

from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Any, Final

from pydantic import Field, JsonValue
from rich.console import RenderableType

from heinzel import CurrentUser, HeinzelError, Kernel, Module, NothingDue
from heinzel.kernel import PRIVATE_WRITE, DaemonAttestation, Prompter
from heinzel.kernel.ai._agent_writes import caller_or_none
from heinzel.modules.heinzel._job_commands import TOGETHER, folder_problem, program_problem
from heinzel.modules.heinzel._job_journal import MAX_ROLE, JobJournal, StandingJob
from heinzel.modules.heinzel._job_left import FOLDER
from heinzel.modules.heinzel._job_models import (
    HeinzelAsk,
    HeinzelJob,
    HeinzelJobs,
    JobRun,
    JobView,
    MayCommands,
    TakesOver,
)
from heinzel.modules.heinzel._job_reads import readable, refuse_unreadable
from heinzel.modules.heinzel._job_records import PAUSED, REMOVED, RESUMED
from heinzel.modules.heinzel._job_runs import JobRuns
from heinzel.modules.heinzel._job_times import next_time, zone_name
from heinzel.modules.heinzel._session_crud import SessionCrud
from heinzel.modules.heinzel._session_models import RequestId, SessionId
from heinzel.modules.heinzel._user_chat import UserChatService
from heinzel.services.core import _jobs_changed

Identity = Annotated[SessionId, Field(description="The stable personal session id returned by new-chat or sessions.")]
JobId = Annotated[RequestId, Field(description="The job, as `jobs` names it.")]
AT_THE_APP: Final = frozenset({"web-session", "web-device"})
"""Where a press comes from: the app, signed in on this computer or on a paired device."""
HEADS: Final = frozenset({"cli", "web", "api-private"})
"""Not MCP: an outside agent has no jobs to give a Heinzel."""


def _owner(current: CurrentUser) -> str:
    """The way the owner comes in, for a change; no agent, and nobody else.

    Raises:
        HeinzelError: If the caller is not the owner, may not write their private data, or is an agent.
    """
    context, caller = current.context(), caller_or_none()
    if (
        context.principal != current.owner()
        or PRIVATE_WRITE not in context.permissions
        or (caller is not None and caller.kind != "person")
    ):
        msg = "Only you change a Heinzel's jobs, and no agent does it for you"
        raise HeinzelError(msg)
    return context.authentication


def _pressed(current: CurrentUser, kernel: Kernel) -> Prompter | None:
    """Hold what lets a job run to a press in the signed-in app, None, or a person at a real terminal, who can be asked.

    Raises:
        HeinzelError: If it comes from anywhere else.
    """
    way = _owner(current)
    if way in AT_THE_APP:
        return None
    if way == "cli" and kernel.provides(Prompter) and (prompter := kernel.resolve(Prompter)).interactive:
        return prompter
    msg = "Only a press in the app or a person at a terminal can do this; a script, a token or a message can't"
    raise HeinzelError(msg)


def _service_runs(kernel: Kernel) -> bool:
    """Whether the background service is there and not paused; False when hz can't tell."""
    if not kernel.provides(DaemonAttestation):
        return False
    try:
        status = kernel.resolve(DaemonAttestation).status()
    except (HeinzelError, OSError):
        return False
    return status.installed and getattr(status, "loaded", True) and not getattr(status, "paused", False)


def _problem(job: HeinzelJob) -> str:
    """The first thing that keeps its commands from running now; the same look as before every run."""
    for may in job.may:
        if isinstance(may, MayCommands):
            found = [folder_problem(may.folder), *(program_problem(command) for command in may.commands)]
            if problem := next(filter(None, found), ""):
                return problem
    return ""


def _changed(service: SessionCrud, kernel: Kernel, session: str) -> HeinzelJobs:
    """Tell the background service that the jobs are others now, and answer how they stand."""
    _jobs_changed.tell(kernel.settings.state_dir)
    return jobs_view(service, kernel, session)


def _view(journal: JobJournal, session: str, job: StandingJob, *, retired: bool) -> JobView | None:
    text = job.approved or (job.ask.job if job.ask is not None else None)
    if text is None:
        return None
    runs = job.runs and not retired
    return JobView(
        job=text,
        state="waiting" if job.approved is None else "paused" if job.paused else "on",
        problem="This Heinzel is retired." if retired else _problem(text),
        next_run=next_time(text.when, datetime.now(UTC)) if runs else None,
        last_run=next(iter(journal.runs(session, job.job_id)), None),
        open_ask=job.ask,
    )


def jobs_view(crud: SessionCrud, kernel: Kernel, session: str) -> HeinzelJobs:
    """The Heinzel's role, jobs and open questions as they stand now."""
    journal = JobJournal(crud)
    now = journal.standing(session)
    views = [_view(journal, session, job, retired=now.retired) for job in now.jobs]
    return HeinzelJobs(
        session_id=session,
        role=now.role,
        jobs=[view for view in views if view is not None],
        asks=now.asks,
        zone=zone_name(),
        home=str(Path.home()),
        service=_service_runs(kernel),
        readable=sorted(readable(kernel)),
        together_minutes=int(TOGETHER.total_seconds() // 60),
    )


def _render(name: str) -> Any:  # noqa: ANN401 - one lazy renderer for each kind of result
    def render(result: object) -> RenderableType:
        from heinzel.modules.heinzel import _job_render  # noqa: PLC0415 - CLI presentation is loaded only when rendered

        shown: RenderableType = getattr(_job_render, name)(result)
        return shown

    return render


def _job_runs(kernel: Kernel, crud: SessionCrud, chat: UserChatService) -> JobRuns:
    return JobRuns(kernel, crud, chat)


def register_job_operations(module: Module) -> None:
    """Declare what a person sees and decides about a Heinzel's jobs, and who tidies up after a run that was cut off."""
    module.service(JobRuns, _job_runs)
    _register_asking(module)
    _register_deciding(module)
    _register_runs(module)


def _register_asking(module: Module) -> None:
    @module.operation(private=True, heads=HEADS, audience="everyday", render=_render("render_jobs"))
    def jobs(service: SessionCrud, kernel: Kernel, session_id: Identity) -> HeinzelJobs:
        """Show a Heinzel's role, its jobs with their times, and what it asks you now."""
        return jobs_view(service, kernel, session_id)

    @module.operation(
        private=True,
        read_only=False,
        heads=HEADS,
        audience="everyday",
        agents="approve",
        render=_render("render_jobs"),
    )
    def set_role(
        service: SessionCrud,
        kernel: Kernel,
        current: CurrentUser,
        session_id: Identity,
        role: Annotated[str, Field(max_length=MAX_ROLE, description="What it is there for, in plain words.")],
    ) -> HeinzelJobs:
        """Say what a Heinzel is there for; a role alone lets it do nothing."""
        _owner(current)
        JobJournal(service).set_role(session_id, role)
        return jobs_view(service, kernel, session_id)

    @module.operation(
        private=True,
        read_only=False,
        heads=HEADS,
        audience="everyday",
        agents="approve",
        render=_render("render_ask"),
    )
    def ask_job(  # noqa: PLR0913, PLR0917 - the job, its reason and what it takes over
        service: SessionCrud,
        kernel: Kernel,
        current: CurrentUser,
        session_id: Identity,
        job: Annotated[HeinzelJob, Field(description="The whole job, new or changed; the same job_id changes it.")],
        why: Annotated[str, Field(max_length=600, description="Why, in a sentence or two.")] = "",
        takes_over: Annotated[
            TakesOver | None, Field(description="What does this task today, if something does.")
        ] = None,
    ) -> HeinzelAsk:
        """Ask for a new or a changed job; nothing of it runs before a person says yes to it."""
        _owner(current)
        refuse_unreadable(kernel, job)
        return JobJournal(service).ask(session_id, job, by="person", why=why, takes_over=takes_over)


def _register_deciding(module: Module) -> None:
    @module.operation(
        private=True, read_only=False, heads=HEADS, audience="everyday", agents="never", render=_render("render_jobs")
    )
    def answer_ask(  # noqa: PLR0913, PLR0917 - the question, the text that was seen, and the answer
        service: SessionCrud,
        kernel: Kernel,
        current: CurrentUser,
        session_id: Identity,
        ask_id: Annotated[RequestId, Field(description="The question you answer.")],
        digest: Annotated[str, Field(pattern=r"^[a-f0-9]{64}$", description="The digest of the text you saw.")],
        yes: Annotated[bool, Field(description="Yes, it may do exactly this; or no.")],
    ) -> HeinzelJobs:
        """Answer a Heinzel's question; only your own press in the app or your word at a terminal counts.

        Raises:
            HeinzelError: If it isn't you, the question is closed or changed, or you don't confirm at the terminal.
        """
        journal, prompter = JobJournal(service), _pressed(current, kernel)
        if yes and prompter is not None:
            prompter.show(_render("render_ask")(journal.open_ask(session_id, ask_id, digest)))
            if not prompter.confirm("Say yes to exactly this?", default=False):
                msg = "Nothing was approved; the question stays open"
                raise HeinzelError(msg)
        journal.answer(session_id, ask_id, digest, yes=yes)
        return _changed(service, kernel, session_id)

    @module.operation(
        private=True, read_only=False, heads=HEADS, audience="everyday", agents="approve", render=_render("render_jobs")
    )
    def pause_job(
        service: SessionCrud, kernel: Kernel, current: CurrentUser, session_id: Identity, job_id: JobId
    ) -> HeinzelJobs:
        """Pause a job; it keeps your yes and runs at none of its times."""
        _owner(current)
        JobJournal(service).change(session_id, job_id, PAUSED)
        return _changed(service, kernel, session_id)

    @module.operation(
        private=True, read_only=False, heads=HEADS, audience="everyday", agents="never", render=_render("render_jobs")
    )
    def resume_job(
        service: SessionCrud, kernel: Kernel, current: CurrentUser, session_id: Identity, job_id: JobId
    ) -> HeinzelJobs:
        """Let a paused job run again as you approved it; it needs no new yes."""
        journal, prompter = JobJournal(service), _pressed(current, kernel)
        job = next((each.approved for each in journal.standing(session_id).jobs if each.job_id == job_id), None)
        if job is not None and prompter is not None:
            prompter.show(_render("render_job")(job))
            if not prompter.confirm("Let exactly this run again?", default=False):
                return jobs_view(service, kernel, session_id)
        journal.change(session_id, job_id, RESUMED)
        return _changed(service, kernel, session_id)

    @module.operation(
        private=True, read_only=False, heads=HEADS, audience="everyday", agents="approve", render=_render("render_jobs")
    )
    def remove_job(
        service: SessionCrud, kernel: Kernel, current: CurrentUser, session_id: Identity, job_id: JobId
    ) -> HeinzelJobs:
        """Remove a job and take back your yes; its reports stay in the chat."""
        _owner(current)
        JobJournal(service).change(session_id, job_id, REMOVED)
        return _changed(service, kernel, session_id)


def _register_runs(module: Module) -> None:
    @module.job(schedule="* * * * *", name="job-runs-left", timeout="1m")
    def job_runs_left(kernel: Kernel, runs: JobRuns) -> NothingDue | JsonValue:
        """Say so in a Heinzel's chat when hz was ended in the middle of a run, and end the command it left."""
        ended = runs.tidy()
        folder = kernel.settings.state_dir.absolute() / FOLDER
        if ended or (folder.is_dir() and any(folder.glob("*.json"))):
            return {"ended": ended}
        return NothingDue(result={"ended": 0}, unless=(folder,))

    @module.operation(
        private=True, read_only=False, heads=HEADS, audience="everyday", agents="never", render=_render("render_run")
    )
    def run_job_now(runs: JobRuns, kernel: Kernel, current: CurrentUser, session_id: Identity, job_id: JobId) -> JobRun:
        """Try an approved job now; the app then asks `job-run` how it goes, a terminal waits for the end.

        Raises:
            HeinzelError: If it isn't you, or the job can't run now.
        """
        prompter = _pressed(current, kernel)
        return runs.now(session_id, job_id, wait=prompter is not None)

    @module.operation(private=True, heads=HEADS, audience="everyday", render=_render("render_runs"))
    def job_runs(
        service: SessionCrud,
        session_id: Identity,
        job_id: JobId,
        limit: Annotated[int, Field(ge=1, le=50, description="How many, newest first.")] = 10,
    ) -> list[JobRun]:
        """List the latest runs of a job with their reports, without the commands' raw answers."""
        return JobJournal(service).runs(session_id, job_id, limit)

    @module.operation(private=True, heads=HEADS, audience="everyday", render=_render("render_run"))
    def job_run(
        service: SessionCrud,
        session_id: Identity,
        run_id: Annotated[RequestId, Field(description="The run, as `job-runs` names it.")],
    ) -> JobRun:
        """Show one run with every command's raw answer, to check the report against."""
        return JobJournal(service).run(session_id, run_id)

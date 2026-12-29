"""What a Heinzel is there for, its jobs, what it asks for, and the person's answer (ADR 0194).

Words and times are the person's, from the app, a terminal, a script or a token, and count at once. A yes to another
Heinzel or to what one may use is a press in the signed-in app, and nothing else is. A yes to a folder also needs the
person themself, whom their Mac asks for a finger or the password (ADR 0199).

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._card_done",
    "heinzel.modules.heinzel._heard_before",
    "heinzel.modules.heinzel._job_day",
    "heinzel.modules.heinzel._job_journal",
    "heinzel.modules.heinzel._job_limit",
    "heinzel.modules.heinzel._job_looked",
    "heinzel.modules.heinzel._job_model_operations",
    "heinzel.modules.heinzel._job_person",
    "heinzel.modules.heinzel._job_place_models",
    "heinzel.modules.heinzel._job_places",
    "heinzel.modules.heinzel._job_reader",
    "heinzel.modules.heinzel._job_reads",
    "heinzel.modules.heinzel._job_records",
    "heinzel.modules.heinzel._job_runs",
    "heinzel.modules.heinzel._job_setup",
    "heinzel.modules.heinzel._job_sources",
    "heinzel.modules.heinzel._job_times",
    "heinzel.modules.heinzel._job_today",
    "heinzel.modules.heinzel._job_tools",
    "heinzel.modules.heinzel._other_models",
    "heinzel.modules.heinzel._outside_ask",
    "heinzel.modules.heinzel._own_ask",
    "heinzel.modules.heinzel._own_reach",
    "heinzel.modules.heinzel._press_news",
    "heinzel.modules.heinzel._profile_ask",
    "heinzel.modules.heinzel._rule_sides",
    "heinzel.modules.heinzel._session_crud",
    "heinzel.modules.heinzel._skill_ask",
    "heinzel.modules.heinzel._skill_tools",
    "heinzel.modules.heinzel._talk_ask",
    "heinzel.modules.heinzel._user_chat",
]

import contextlib
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Annotated, Any, Final

from pydantic import Field, JsonValue, ValidationError
from rich.console import RenderableType

from heinzel import CurrentUser, HeinzelError, Kernel, Module, NothingDue, TextWidget, WidgetViews
from heinzel.kernel import PRIVATE_WRITE
from heinzel.modules.heinzel._card_done import cards_done
from heinzel.modules.heinzel._heard_before import with_what_was_heard
from heinzel.modules.heinzel._job_day import Thinking
from heinzel.modules.heinzel._job_journal import JobJournal, StandingJob
from heinzel.modules.heinzel._job_limit import LEAST, answer_day, limit_of, open_day_ask, set_limit
from heinzel.modules.heinzel._job_limit import go_on as let_go_on
from heinzel.modules.heinzel._job_looked import without_things
from heinzel.modules.heinzel._job_model_operations import JobEffort, ModelName, chosen_for
from heinzel.modules.heinzel._job_models import (
    MAX_TASK,
    Access,
    Answered,
    HeinzelAsk,
    HeinzelJob,
    HeinzelJobs,
    JobReports,
    JobRun,
    JobView,
    JobWhen,
    Tell,
)
from heinzel.modules.heinzel._job_person import ask_yourself, folders_here, problem_of
from heinzel.modules.heinzel._job_place_models import JobPlace
from heinzel.modules.heinzel._job_places import looked_up, places
from heinzel.modules.heinzel._job_reader import is_the_owner
from heinzel.modules.heinzel._job_reads import readable, refuse_unable
from heinzel.modules.heinzel._job_records import PAUSED, PRESSES, REMOVED, RESUMED
from heinzel.modules.heinzel._job_runs import JobRuns
from heinzel.modules.heinzel._job_runs_on import RunsOn
from heinzel.modules.heinzel._job_setup import changed_setup, setup_of
from heinzel.modules.heinzel._job_sources import kinds_in, sources
from heinzel.modules.heinzel._job_times import next_time, zone_name
from heinzel.modules.heinzel._job_today import reports_for_today, today_card
from heinzel.modules.heinzel._job_tools import job_id_for
from heinzel.modules.heinzel._other_models import MAX_ROLE
from heinzel.modules.heinzel._outside_ask import answer_outside, open_outside_asks, wanted_by
from heinzel.modules.heinzel._own_ask import answer_own, open_own_asks
from heinzel.modules.heinzel._own_reach import service_runs
from heinzel.modules.heinzel._press_news import changed_by_this
from heinzel.modules.heinzel._profile_ask import answer_profile, open_profile_asks
from heinzel.modules.heinzel._rule_sides import with_rule_beside, without_rules
from heinzel.modules.heinzel._session_crud import SessionCrud
from heinzel.modules.heinzel._session_models import RequestId, SessionId
from heinzel.modules.heinzel._skill_ask import answer_skill, open_skill_asks
from heinzel.modules.heinzel._skill_tools import real_name
from heinzel.modules.heinzel._talk_ask import answer_talk, open_talk_ask
from heinzel.modules.heinzel._user_chat import UserChatService
from heinzel.services.core import _jobs_changed
from heinzel.services.core._person_here import PersonHere
from heinzel.services.core._runs_at_work import FOLDER

Identity = Annotated[SessionId, Field(description="The stable personal session id returned by new-chat or sessions.")]
JobId = Annotated[RequestId, Field(description="The job, as `jobs` names it.")]
HEADS: Final = frozenset({"cli", "web", "api-private"})
"""Not MCP: an outside agent has no jobs to give a Heinzel."""
TODAY_ORDER: Final = 10
"""A report the person asked for stands above what hz shows by itself."""


def _owner(current: CurrentUser) -> str:
    """The way the owner comes in, for a change; no agent, and nobody else.

    Raises:
        HeinzelError: If the caller is not the owner, may not write their private data, or is an agent.
    """
    context = current.context()
    if PRIVATE_WRITE not in context.permissions or not is_the_owner(current):
        msg = "Only you change a Heinzel's jobs, and no agent does it for you"
        raise HeinzelError(msg)
    return context.authentication


owner_only = _owner
"""The same, for the operations beside these."""


def _pressed(current: CurrentUser) -> None:
    """Hold a yes to a press in the signed-in app; a script can press at a terminal, too.

    Raises:
        HeinzelError: If it comes from anywhere else.
    """
    if _owner(current) not in PRESSES:
        msg = "Only a press on the card in the app is a yes; a terminal, a script, a token or a message is none"
        raise HeinzelError(msg)


pressed = _pressed
"""The same for the operations beside these."""
press_only = _pressed
"""The same, for the operations beside these."""


def _reads_reports(current: CurrentUser) -> None:
    """Keep reports from agents: one may hold what a Heinzel read of the person's data, or a stranger's words.

    No agent has this operation as a tool, but the list of Today's cards is one, and it runs this for its card.

    Raises:
        HeinzelError: If anybody but the person asks.
    """
    if not is_the_owner(current):
        msg = "Only you see the reports of your Heinzels' jobs, in the app or at a terminal"
        raise HeinzelError(msg)


def _service_runs(kernel: Kernel) -> bool:
    """Whether the background service starts jobs now; False when hz can't tell."""
    return service_runs(kernel) is True


def _skill_of(kernel: Kernel, crud: SessionCrud, session: str, job_id: str, skill: str | None) -> str | None:
    """The skill a saved job goes by, as it is really called; left out, it stays the one the job has.

    So does the one it has already, also when that is in the trash: this press is about something else then.

    Raises:
        HeinzelError: If there is no such skill for this Heinzel.
    """
    there = next((each.job for each in JobJournal(crud).standing(session).jobs if each.job.job_id == job_id), None)
    stands = getattr(there, "skill", None)
    if skill is None or skill == stands:
        return stands
    return real_name(kernel, session, skill) if skill.strip() else None


def _of_month(before: JobWhen, said: list[str] | None, *, named: bool, timed: bool) -> list[str] | None:
    """The days of the month of a saved job; left out, they stay where it still has times and no weekdays."""
    if said is not None:
        return None if said in ([], ["none"]) else said
    return before.of_month if timed and not named else None


def _changed(service: SessionCrud, kernel: Kernel, session: str) -> HeinzelJobs:
    """Tell the background service that the jobs are others now, and answer how they stand."""
    _jobs_changed.tell(kernel.settings.state_dir)
    return jobs_view(service, kernel, session)


def _view(  # noqa: PLR0913 - the job, and what says how it stands
    journal: JobJournal,
    session: str,
    job: StandingJob,
    on: RunsOn,
    *,
    retired: bool,
    held_until: datetime | None = None,
) -> JobView:
    runs = not (job.paused or retired)
    before = held_until - timedelta(microseconds=1) if held_until is not None else datetime.now(UTC)
    return JobView(
        job=job.job,
        saved=job.saved,
        state="paused" if job.paused else "on",
        paused_until=job.until if job.paused else None,
        runs_on=on.of(job.job),
        next_run=next_time(job.job.when, before) if runs else None,
        last_run=next(map(without_things, journal.runs(session, job.job.job_id)), None),
    )


def _asked_beside(crud: SessionCrud, session: str) -> list[HeinzelAsk]:
    """The questions with a record of their own kind, such as about its schedule, a skill, or its person's profile."""
    beside = [ask for each in (open_day_ask, open_talk_ask) if (ask := each(crud, session)) is not None]
    outside, skills = open_outside_asks(crud, session), open_skill_asks(crud, session)
    return [*open_own_asks(crud, session), *outside, *beside, *skills, *open_profile_asks(crud, session)]


def _with_problem(ask: HeinzelAsk, problem: str | None, person: PersonHere, agent: str | None) -> HeinzelAsk:
    """The question with why a yes could do nothing here now, and which outside `agent` asked for it."""
    why, wanted = problem or problem_of(ask, person), ask.model_copy(update={"wanted_by": agent})
    return wanted if ask.heinzel is None and why is None else wanted.model_copy(update={"problem": why})


def jobs_view(crud: SessionCrud, kernel: Kernel, session: str) -> HeinzelJobs:
    """What the Heinzel is there for, its jobs, what it may use and what it asks, as it stands now."""
    journal, chat, person = JobJournal(crud), kernel.resolve(UserChatService), kernel.resolve(PersonHere)
    events = crud.repository.control_read(session).events
    now, new, limit = journal.standing(session), chat.access_problem(), limit_of(crud, session)
    agents = wanted_by(events)
    # An agent may ask here, too, and must not hear words again that were taken back; and an older class has no place.
    mine = "done" in HeinzelJobs.model_fields and is_the_owner(kernel.resolve(CurrentUser))
    on = RunsOn(chat, crud, session, now.access)
    return HeinzelJobs(
        session_id=session,
        role=now.role,
        jobs=[_view(journal, session, job, on, retired=now.retired, held_until=limit.until) for job in now.jobs],
        access=now.access,
        asks=[
            with_what_was_heard(
                _with_problem(ask, new if ask.heinzel is not None else None, person, agents.get(ask.ask_id)), events
            )
            for ask in [*now.asks, *([] if now.retired else _asked_beside(crud, session))]
        ],
        problem=chat.access_problem(session),
        zone=zone_name(),
        home=str(Path.home()),
        limit=limit,
        service=_service_runs(kernel),
        readable=sorted(can := readable(kernel)),
        folders=folders_here(kernel),
        sources=sources(kernel, can | kinds_in(now.access)),
        **({"done": cards_done(crud, session, events)} if mine else {}),
    )


def _render(name: str) -> Any:  # noqa: ANN401 - one lazy renderer for each kind of result
    def render(result: object) -> RenderableType:
        from heinzel.modules.heinzel import _job_render  # noqa: PLC0415 - CLI presentation is loaded only when rendered

        shown: RenderableType = getattr(_job_render, name)(result)
        return shown

    return render


def _person_here() -> PersonHere:
    return PersonHere()


def _job_runs(kernel: Kernel, crud: SessionCrud, chat: UserChatService) -> JobRuns:
    return JobRuns(kernel, crud, chat)


def register_job_operations(module: Module) -> None:
    """Declare what a person sees and decides about a Heinzel's jobs, and who tidies up after a run that was cut off."""
    module.service(JobRuns, _job_runs)
    module.service(PersonHere, _person_here)
    _register_jobs(module)
    _register_limit(module)
    _register_access(module)
    _register_runs(module)


def _on_top_of(before: JobWhen, when: JobWhen) -> JobWhen:
    """What the form names, with what it knows nothing of: the trigger, and the days that are different."""
    if before.rule is not None and not when.schedule:
        return before  # it runs on a trigger, and this form names no times instead
    return with_rule_beside(before, when.model_copy(update={"but": before.but}))


def _register_jobs(module: Module) -> None:
    @module.operation(private=True, heads=HEADS, audience="everyday", render=_render("render_jobs"))
    def jobs(service: SessionCrud, kernel: Kernel, current: CurrentUser, session_id: Identity) -> HeinzelJobs:
        """Show a Heinzel's jobs with their times, what it may use, and what it asks you now."""
        shown = jobs_view(service, kernel, session_id)
        return shown if is_the_owner(current) else without_rules(shown)

    @module.operation(
        private=True, read_only=False, heads=HEADS, audience="everyday", agents="never", render=_render("render_jobs")
    )
    def set_role(  # noqa: PLR0913, PLR0917 - the words, and what they are written over
        service: SessionCrud,
        kernel: Kernel,
        current: CurrentUser,
        session_id: Identity,
        role: Annotated[str, Field(max_length=MAX_ROLE, description="What it is there for, in plain words.")],
        saw: Annotated[
            str | None, Field(max_length=MAX_ROLE, description="The words you write this over; others by now: refused.")
        ] = None,
    ) -> HeinzelJobs:
        """Say what a Heinzel is there for; it hears that in every run."""
        _owner(current)
        JobJournal(service).set_role(session_id, role, saw=saw)
        return jobs_view(service, kernel, session_id)

    @module.operation(
        private=True, read_only=False, heads=HEADS, audience="everyday", agents="never", render=_render("render_jobs")
    )
    def save_job(  # noqa: PLR0913, PLR0917 - a job in plain fields, so that nobody writes JSON for it
        service: SessionCrud,
        kernel: Kernel,
        current: CurrentUser,
        session_id: Identity,
        task: Annotated[str, Field(min_length=1, max_length=MAX_TASK, description="What to do, in plain words.")],
        title: Annotated[str, Field(max_length=80, description="Its name; empty: the first words of the task.")] = "",
        every_minutes: Annotated[
            int | None, Field(ge=5, le=1440, description="Every so many minutes; 60 is every full hour.")
        ] = None,
        first: Annotated[str, Field(description="With every so many minutes: not before this time, like 08:00.")] = "",
        last: Annotated[str, Field(description="And not after this one, like 22:00.")] = "",
        at: Annotated[list[str] | None, Field(description="Or clock times, like 07:00.")] = None,
        days: Annotated[list[str] | None, Field(description="With clock times, like mon; empty: every day.")] = None,
        tell: Annotated[Tell, Field(description="When it sends a notification.")] = "needs-you",
        today: Annotated[bool, Field(description="Whether its latest report stands on Today.")] = False,
        job_id: Annotated[str, Field(max_length=128, description="The job this replaces; empty: a new one.")] = "",
        thinking: Annotated[
            Thinking | None, Field(description="How hard it thinks in each run; empty: hz chooses by the job.")
        ] = None,
        skill: Annotated[
            str | None,
            Field(max_length=64, description="The skill whose steps it goes by; empty: none. Left out: as before."),
        ] = None,
        model: ModelName = None,
        effort: JobEffort = None,
        of_month: Annotated[
            list[str] | None,
            Field(
                description="Instead of days: days of each month, like 1, 15, last, last fri or first workday; `none`: "
                "every day. Left out: as before, unless you name days."
            ),
        ] = None,
        not_after: Annotated[
            str | None,
            Field(
                description="The latest start of a missed run, like 05:00: later it is left out. Empty: it is made up "
                "for whenever it can be. Left out: as before."
            ),
        ] = None,
        fixed: Annotated[
            list[str] | None,
            Field(
                description="Words every command of each run finds in its environment, like REHEARSAL=1; `none`: none. "
                "Left out: as before. Another value waits for a press in the app."
            ),
        ] = None,
        ask_first: Annotated[
            str | None,
            Field(
                max_length=1000,
                description="A command that is asked before each run and can say no; empty: none. Left out: as before.",
            ),
        ] = None,
        with_sound: Annotated[
            bool | None, Field(description="Whether its notifications come with a sound. Left out: as before.")
        ] = None,
        saw: Annotated[
            int, Field(ge=0, description="Its `saved` as you saw it: only what you changed since counts. 0: all of it.")
        ] = 0,
    ) -> HeinzelJobs:
        """Give a Heinzel a job, or write one anew; all but fixed words from a terminal counts at once.

        Raises:
            HeinzelError: If it isn't you, or the times don't fit together.
        """
        way = _owner(current)
        named = title.strip() or " ".join(task.split())[:60].strip()
        try:
            jobs = {each.job.job_id: each.job for each in JobJournal(service).jobs(session_id)} if job_id else {}
            there = jobs.get(job_id)
            before = there.when if there is not None else JobWhen()
            timed = bool(at) or bool(first)
            when = JobWhen.model_validate(
                {
                    "every_minutes": every_minutes,
                    "first": first or None,
                    "last": last or None,
                    "times": at or [],
                    "days": days or [],
                    "of_month": _of_month(before, of_month, named=bool(days), timed=timed),
                    "not_after": (not_after or None) if not_after is not None else before.not_after if timed else None,
                }
            )
            when = _on_top_of(before, when)
            chat = kernel.resolve(UserChatService)
            runs_on = chosen_for(chat, service, session_id, model, effort, there, thinking)
            job = HeinzelJob(
                job_id=job_id or job_id_for(named),
                title=named,
                task=task,
                when=when,
                tell=tell,
                today=today,
                thinking=thinking if runs_on is None else None,
                runs_on=runs_on,
                skill=_skill_of(kernel, service, session_id, job_id, skill),
                setup=changed_setup(setup_of(there), [] if fixed == ["none"] else fixed, ask_first),
                with_sound=with_sound if with_sound is not None else getattr(there, "with_sound", False) is True,
            )
        except ValidationError as exc:
            raise HeinzelError(exc.errors()[0]["msg"].removeprefix("Value error, ")) from None
        journal = JobJournal(service)
        if way not in PRESSES and job.setup != setup_of(there):
            if there is None:
                msg = "Save the job first; then its fixed words, which wait for your press on a card in the app"
                raise HeinzelError(msg)
            journal.ask(session_id, job, by="person")
            return jobs_view(service, kernel, session_id)
        journal.save_over(session_id, job, saw) if saw else journal.save(session_id, job)
        return _changed(service, kernel, session_id)

    @module.operation(
        private=True, read_only=False, heads=HEADS, audience="everyday", agents="never", render=_render("render_jobs")
    )
    def pause_job(
        service: SessionCrud, kernel: Kernel, current: CurrentUser, session_id: Identity, job_id: JobId
    ) -> HeinzelJobs:
        """Pause a job; it runs at none of its times until you let it go on."""
        _owner(current)
        JobJournal(service).change(session_id, job_id, PAUSED)
        return _changed(service, kernel, session_id)

    @module.operation(
        private=True, read_only=False, heads=HEADS, audience="everyday", agents="never", render=_render("render_jobs")
    )
    def resume_job(
        service: SessionCrud, kernel: Kernel, current: CurrentUser, session_id: Identity, job_id: JobId
    ) -> HeinzelJobs:
        """Let a paused job run again at its times."""
        _owner(current)
        JobJournal(service).change(session_id, job_id, RESUMED)
        return _changed(service, kernel, session_id)

    @module.operation(
        private=True, read_only=False, heads=HEADS, audience="everyday", agents="never", render=_render("render_jobs")
    )
    def remove_job(
        service: SessionCrud, kernel: Kernel, current: CurrentUser, session_id: Identity, job_id: JobId
    ) -> HeinzelJobs:
        """Remove a job; its reports stay in the chat."""
        _owner(current)
        JobJournal(service).change(session_id, job_id, REMOVED)
        return _changed(service, kernel, session_id)


def _register_limit(module: Module) -> None:
    @module.operation(
        private=True, read_only=False, heads=HEADS, audience="everyday", agents="never", render=_render("render_jobs")
    )
    def limit_jobs(
        service: SessionCrud,
        kernel: Kernel,
        current: CurrentUser,
        session_id: Identity,
        usd: Annotated[
            str,
            Field(
                pattern=r"^(?:none|\d{1,4}(?:\.\d{1,2})?)$",
                description="US dollars a day at list prices, like 2.50; none: no limit.",
            ),
        ],
    ) -> HeinzelJobs:
        """Say how much a Heinzel's jobs may use in a day; then they pause until tomorrow.

        Raises:
            HeinzelError: If it isn't you, or the amount is less than a cent.
        """
        _owner(current)
        limit = None if usd == "none" else float(usd)
        if limit is not None and limit < LEAST:
            msg = "A cent is the least; to let its jobs use nothing, pause them"
            raise HeinzelError(msg)
        set_limit(service, session_id, limit)
        return _changed(service, kernel, session_id)

    @module.operation(
        private=True, read_only=False, heads=HEADS, audience="everyday", agents="never", render=_render("render_jobs")
    )
    def go_on(service: SessionCrud, kernel: Kernel, current: CurrentUser, session_id: Identity) -> HeinzelJobs:
        """Let jobs that have used up their day go on today, for as much once more."""
        _owner(current)
        let_go_on(service, session_id)
        return _changed(service, kernel, session_id)


def _register_access(module: Module) -> None:
    @module.operation(private=True, heads=HEADS, audience="everyday", render=_render("render_places"))
    def job_places(kernel: Kernel, current: CurrentUser) -> list[JobPlace]:
        """List the places whose tools a Heinzel can use in its jobs: hz, plugins and MCP servers."""
        _owner(current)
        return places(kernel)

    @module.operation(
        private=True, read_only=False, heads=HEADS, audience="everyday", agents="never", render=_render("render_ask")
    )
    def ask_access(
        service: SessionCrud,
        kernel: Kernel,
        current: CurrentUser,
        session_id: Identity,
        access: Annotated[Access, Field(description="All it may use then, not only what is new.")],
    ) -> HeinzelAsk:
        """Ask for what a Heinzel may use in its jobs; it counts after your press in the app.

        Of a place name `place` and `changes`; hz fills in the rest from what is there now.
        """
        _owner(current)
        journal = JobJournal(service)
        access = looked_up(kernel, access, journal.access(session_id))
        refuse_unable(kernel, access)
        return journal.ask(session_id, access, by="person")

    @module.operation(
        private=True, read_only=False, heads=HEADS, audience="everyday", agents="never", render=_render("render_jobs")
    )
    def take_access(service: SessionCrud, kernel: Kernel, current: CurrentUser, session_id: Identity) -> HeinzelJobs:
        """Take back all a Heinzel may use; its jobs go on without it."""
        _owner(current)
        JobJournal(service).take_access(session_id)
        return jobs_view(service, kernel, session_id)

    @module.operation(
        private=True, read_only=False, heads=HEADS, audience="everyday", agents="never", render=_render("render_jobs")
    )
    def answer_ask(  # noqa: PLR0913, PLR0917 - the question, the text that was seen, and the answer
        service: SessionCrud,
        kernel: Kernel,
        current: CurrentUser,
        runs: JobRuns,
        person: PersonHere,
        session_id: Identity,
        ask_id: Annotated[RequestId, Field(description="The question you answer.")],
        digest: Annotated[str, Field(pattern=r"^[a-f0-9]{64}$", description="The digest of the text you saw.")],
        yes: Annotated[bool, Field(description="Yes, exactly this; or no.")],
    ) -> Answered:
        """Answer a Heinzel's question with a press in the app; a new Heinzel starts at once.

        A yes to a folder waits up to a minute, while the Mac hz runs on asks for your finger or password.

        Raises:
            HeinzelError: If it isn't you in the app, you did not confirm it, or the question is closed or changed.
        """
        _pressed(current)
        done = None
        with changed_by_this(kernel, service) as news:
            beside = (answer_day, answer_talk, answer_own, answer_outside)
            if not (
                any(each(service, session_id, ask_id, digest, yes=yes) for each in beside)
                or answer_skill(kernel, service, session_id, ask_id, digest, yes=yes)
                or answer_profile(kernel, service, session_id, ask_id, digest, yes=yes)
            ):
                how = ask_yourself(service, person, session_id, ask_id, digest) if yes else ""
                done = JobJournal(service).answer(session_id, ask_id, digest, yes=yes, person=how)
        _jobs_changed.tell(kernel.settings.state_dir)  # a yes may also have changed a job's times, or the day's limit
        if done is not None and done.made is not None and done.new is not None:
            for job in done.new.jobs:
                with contextlib.suppress(HeinzelError):  # the Heinzel is there all the same, and runs at its times
                    runs.first(done.made, job.job_id)
        stands = jobs_view(service, kernel, session_id).model_dump()
        made, changed = (done.made, done.changed) if done is not None else (None, None)
        if "news" in Answered.model_fields:  # an older class has no place for it
            stands["news"] = news(session_id, made, changed.session_id if changed is not None else None)
        return Answered.model_validate(stands | {"created": made, "changed": changed})


def _register_runs(module: Module) -> None:
    @module.operation(private=True, heads=HEADS, audience="everyday", render=_render("render_reports"))
    def job_reports(service: SessionCrud, kernel: Kernel, current: CurrentUser) -> JobReports:
        """Show the latest reports of the jobs that stand on Today.

        Raises:
            HeinzelError: If an agent asks.
        """
        _reads_reports(current)
        return reports_for_today(service, lambda: _service_runs(kernel))

    @module.widget(source="job-reports", name="job-reports", order=TODAY_ORDER, refresh="1m")
    def job_reports_card(result: JobReports) -> TextWidget | WidgetViews | None:
        """The reports that stand on Today."""
        return today_card(result)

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
    def run_job_now(runs: JobRuns, current: CurrentUser, session_id: Identity, job_id: JobId) -> JobRun:
        """Run a job now; the app then asks `job-run` how it goes, a terminal waits for the end.

        Raises:
            HeinzelError: If it isn't you, or the job can't run now.
        """
        return runs.now(session_id, job_id, wait=_owner(current) == "cli")

    @module.operation(private=True, heads=HEADS, audience="everyday", render=_render("render_runs"))
    def job_runs(
        service: SessionCrud,
        session_id: Identity,
        job_id: JobId,
        limit: Annotated[int, Field(ge=1, le=50, description="How many, newest first.")] = 10,
    ) -> list[JobRun]:
        """List the latest runs of a job with their reports."""
        return [without_things(run) for run in JobJournal(service).runs(session_id, job_id, limit)]

    @module.operation(private=True, heads=HEADS, audience="everyday", render=_render("render_run"))
    def job_run(
        service: SessionCrud,
        session_id: Identity,
        run_id: Annotated[RequestId, Field(description="The run, as `job-runs` names it.")],
    ) -> JobRun:
        """Show one run with its report."""
        return JobJournal(service).run(session_id, run_id)

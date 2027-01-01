"""Internal owner-bound model turns with a host-controlled, fail-closed tool boundary.

This is not a registered operation: selecting a model and granting external tools need trusted application policy.
Only the deterministic local tool below can execute. Other requests become private proposals, never effects.
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._about_itself",
    "heinzel.modules.heinzel._alert_timer",
    "heinzel.modules.heinzel._answer_said",
    "heinzel.modules.heinzel._artifact_told",
    "heinzel.modules.heinzel._budget_reservation",
    "heinzel.modules.heinzel._call_groups",
    "heinzel.modules.heinzel._came_through",
    "heinzel.modules.heinzel._chat_rules",
    "heinzel.modules.heinzel._claude_subscription_model",
    "heinzel.modules.heinzel._connected_heard",
    "heinzel.modules.heinzel._context_had",
    "heinzel.modules.heinzel._crew_tools",
    "heinzel.modules.heinzel._data_journal",
    "heinzel.modules.heinzel._deed_check",
    "heinzel.modules.heinzel._few_tools",
    "heinzel.modules.heinzel._file_tools",
    "heinzel.modules.heinzel._first_word",
    "heinzel.modules.heinzel._go_on",
    "heinzel.modules.heinzel._instruction_kept",
    "heinzel.modules.heinzel._instruction_reads",
    "heinzel.modules.heinzel._instruction_turn",
    "heinzel.modules.heinzel._long_turn",
    "heinzel.modules.heinzel._look_now",
    "heinzel.modules.heinzel._never_answered",
    "heinzel.modules.heinzel._note_tools",
    "heinzel.modules.heinzel._person_profile",
    "heinzel.modules.heinzel._plain_order",
    "heinzel.modules.heinzel._priced_model",
    "heinzel.modules.heinzel._rewind",
    "heinzel.modules.heinzel._runs_on",
    "heinzel.modules.heinzel._senses_at_work",
    "heinzel.modules.heinzel._session_bodies",
    "heinzel.modules.heinzel._session_crud",
    "heinzel.modules.heinzel._skill_moment",
    "heinzel.modules.heinzel._skill_tools",
    "heinzel.modules.heinzel._stop_now",
    "heinzel.modules.heinzel._tool_words",
    "heinzel.modules.heinzel._turn_authority_fence",
    "heinzel.modules.heinzel._turn_dispatch",
    "heinzel.modules.heinzel._turn_done",
    "heinzel.modules.heinzel._turn_history",
    "heinzel.modules.heinzel._turn_progress",
    "heinzel.modules.heinzel._turn_said",
    "heinzel.modules.heinzel._turn_summary",
    "heinzel.modules.heinzel._turn_talk",
    "heinzel.modules.heinzel._turn_tracked",
    "heinzel.modules.heinzel._turn_words",
    "heinzel.modules.heinzel._turns_compared",
    "heinzel.modules.heinzel._two_places",
    "heinzel.modules.heinzel._web_tools",
    "heinzel.modules.heinzel._who_it_is",
    "heinzel.modules.heinzel._yes_order",
]

import contextlib
import hashlib
import json
from collections.abc import Callable, Sequence
from dataclasses import replace
from datetime import UTC, datetime
from decimal import Decimal
from functools import partial
from itertools import count
from typing import Any

from pydantic import JsonValue
from pydantic_ai.capabilities import AbstractCapability
from pydantic_ai.models import Model

from heinzel import ConfiguredApiAccess, CurrentUser, HeinzelError, Kernel, __version__
from heinzel.modules.heinzel._about_itself import about_itself
from heinzel.modules.heinzel._alert_timer import timer_reply
from heinzel.modules.heinzel._answer_said import answer_of
from heinzel.modules.heinzel._artifact_told import pages_here
from heinzel.modules.heinzel._budget_reservation import initialize_budget
from heinzel.modules.heinzel._call_groups import group_of
from heinzel.modules.heinzel._came_through import came_through, heard_from_elsewhere, told_from_elsewhere
from heinzel.modules.heinzel._chat_rules import said_in_a_chat
from heinzel.modules.heinzel._claude_subscription_model import ClaudeSubscriptionModel
from heinzel.modules.heinzel._connected_grants import ConnectedReadGrants
from heinzel.modules.heinzel._connected_heard import note_connected, passed_on
from heinzel.modules.heinzel._connected_read_set_approvals import ConnectedReadSetApprovals
from heinzel.modules.heinzel._context_had import note_heard, without_unkept
from heinzel.modules.heinzel._crew_tools import CREW_SAYS, CrewTools, own_words
from heinzel.modules.heinzel._data_journal import turns_that_heard_a_stranger, turns_that_read
from heinzel.modules.heinzel._data_rights import TurnDataRights
from heinzel.modules.heinzel._deed_check import checks_of
from heinzel.modules.heinzel._direct_tools import ENDING, TurnToolbox, before_it_answers, what_it_did
from heinzel.modules.heinzel._engine import EngineCheckpoint, TurnAuthority, TurnDeps, TurnLimits, run_turn
from heinzel.modules.heinzel._few_tools import as_wanted
from heinzel.modules.heinzel._file_tools import FileTools
from heinzel.modules.heinzel._first_word import first_word_after
from heinzel.modules.heinzel._go_on import WENT_ON, begins, kept, know_again, said_again, waits_for_hz
from heinzel.modules.heinzel._host_tools import HostToolCatalog
from heinzel.modules.heinzel._instruction_kept import noticed_in
from heinzel.modules.heinzel._instruction_reads import reads
from heinzel.modules.heinzel._instruction_turn import folders_line
from heinzel.modules.heinzel._job_turn import JobTurn
from heinzel.modules.heinzel._long_turn import answer_text, run_long_turn
from heinzel.modules.heinzel._look_now import dress_of
from heinzel.modules.heinzel._model_admission import ConnectedModelFactory, connected_model
from heinzel.modules.heinzel._model_grants import ModelGrant, ModelGrants
from heinzel.modules.heinzel._never_answered import refuse_too_long, said_before
from heinzel.modules.heinzel._note_tools import ThingsAndNotes, tell_of_strangers
from heinzel.modules.heinzel._own_files import require_own_files
from heinzel.modules.heinzel._person_profile import profile_line
from heinzel.modules.heinzel._plain_order import ASKED_AGAIN
from heinzel.modules.heinzel._priced_model import ReservedModel, priced
from heinzel.modules.heinzel._rewind import still_told
from heinzel.modules.heinzel._runs_on import NamedAtWork, RunsOn, told_in
from heinzel.modules.heinzel._scheduled_notifications import ScheduledNotifications
from heinzel.modules.heinzel._senses_at_work import SensesAtWork
from heinzel.modules.heinzel._session_bodies import immutable_body
from heinzel.modules.heinzel._session_crud import is_retired
from heinzel.modules.heinzel._session_models import QUESTION_ASKED, BackendBinding, SessionMessage
from heinzel.modules.heinzel._skill_moment import skill_moment
from heinzel.modules.heinzel._skill_tools import skills_line
from heinzel.modules.heinzel._stop_now import message_in, reply_in
from heinzel.modules.heinzel._tool_words import ToolWords, details_tool, through_use_tool
from heinzel.modules.heinzel._turn_activity import (
    ToolActivity,
    TurnActivityProjection,
    interactive_turn_id,
)
from heinzel.modules.heinzel._turn_authority_fence import TurnAuthorityFence
from heinzel.modules.heinzel._turn_dispatch import TurnDispatch
from heinzel.modules.heinzel._turn_done import names_of
from heinzel.modules.heinzel._turn_history import (
    Told,
    answered,
    kept_summary,
    newest_that_fit,
    without,
)
from heinzel.modules.heinzel._turn_pace import TurnPace
from heinzel.modules.heinzel._turn_progress import own_step, seconds_since
from heinzel.modules.heinzel._turn_records import TurnRecords
from heinzel.modules.heinzel._turn_said import keeps_words
from heinzel.modules.heinzel._turn_stop import StopWatch, TurnWork
from heinzel.modules.heinzel._turn_summary import SummedUp, sum_up
from heinzel.modules.heinzel._turn_talk import Prompt, in_front
from heinzel.modules.heinzel._turn_tracked import begins_on
from heinzel.modules.heinzel._turn_use import TurnMeter, paid_by, price_of
from heinzel.modules.heinzel._turn_words import steps_of
from heinzel.modules.heinzel._turns_compared import TURNS_SAY
from heinzel.modules.heinzel._two_places import answering, places_line, said_at, with_line, without_line
from heinzel.modules.heinzel._web_tools import WebTools
from heinzel.modules.heinzel._who_it_is import WHO
from heinzel.modules.heinzel._yes_order import or_a_yes, said_right_before
from heinzel.spec._place import from_outside

require_own_files()  # this file is loaded for the first turn of a process, before anything of it is recorded

_MAX_HISTORY_JSON_BYTES = 12_000


class InteractiveTurn(TurnRecords):
    """A single owner's durable turn; it cannot run unmediated external tools or approve writes."""

    async def run_connected(  # noqa: PLR0913 - distinct trusted binding and turn policy values
        self,
        session_id: str,
        request_id: str,
        current: CurrentUser,
        factory: ConnectedModelFactory,
        *,
        selected_access: str | None,
        approved_access: str,
        approved_model: str,
        limits: TurnLimits,
    ) -> SessionMessage:
        """Run a token-bounded configured model after internal owner and binding checks.

        This is not a human grant or product endpoint; existing product dollar caps cannot yet be enforced here.

        Raises:
            HeinzelError: If model admission or durable execution is unavailable.
        """
        self._check_owner()
        model = connected_model(
            self._crud.repository,
            current,
            factory,
            session_id=session_id,
            owner=self._owner,
            selected_access=selected_access,
            approved_access=approved_access,
            approved_model=approved_model,
            limits=limits,
        )
        return await self.run(session_id, request_id, model, limits=limits)

    async def run_granted(
        self,
        session_id: str,
        request_id: str,
        current: CurrentUser,
        kernel: Kernel,
        *,
        catalog: HostToolCatalog | None = None,
    ) -> SessionMessage:
        """Use only the latest owner-approved grant; still internal pending dollar-policy enforcement.

        Raises:
            HeinzelError: If no approved model grant or configured matching model exists.
        """
        grant = ModelGrants(self._crud).approved(session_id)
        if grant.allowed_tools and catalog is None:
            msg = "Approved operations require a host-owned tool catalog"
            raise HeinzelError(msg)
        if catalog is not None:
            catalog.approved_preview(session_id, grant)
        limits = TurnLimits(
            requests=grant.requests,
            total_tokens=grant.total_tokens,
            output_tokens=grant.output_tokens,
            timeout_seconds=grant.timeout_seconds,
        )
        self._check_owner()
        if current.principal().id != self._owner:
            msg = "The reserved model binding cannot be verified"
            raise HeinzelError(msg)
        approved_binding = grant.binding
        if approved_binding is None:
            msg = "This model grant has no configured access binding"
            raise HeinzelError(msg)
        if (approved_binding.access, approved_binding.model) != (grant.access, grant.model):
            msg = "The reserved model binding cannot be verified"
            raise HeinzelError(msg)
        if not priced(approved_binding.access, approved_binding.model, approved_binding.endpoint):
            # A grant carries dollar caps: only a model with a pricing policy can hold them (ADR 0159).
            msg = (
                f"{approved_binding.access} reports no dollar cost for {approved_binding.model}, so this grant's "
                "dollar caps can't be enforced; run it as a token-bounded turn instead"
            )
            raise HeinzelError(msg)
        binding = kernel.resolve_builtin_service(ConfiguredApiAccess, "ai.access")
        lease = binding.lease()
        model = lease.build_approved(approved_binding)
        binding.recheck(approved_binding)
        costs = self._crud.costs()
        if costs.unknown_turns or costs.spent_usd:
            msg = "Existing model usage requires reconciliation before a reserved turn"
            raise HeinzelError(msg)
        initialize_budget(self._crud.repository, session_id)

        def verify_grant() -> None:
            # The owner/session main writer fences grant changes for this turn. Access changes are
            # observed before each provider request; an already admitted request may still finish.
            binding.recheck(approved_binding)
            if ModelGrants(self._crud).approved(session_id) != grant:
                msg = "The approved model grant changed during this turn"
                raise HeinzelError(msg)

        wrapped = ReservedModel.for_openai(
            model,
            self._crud.repository,
            session_id,
            interactive_turn_id(request_id),
            max_requests=limits.requests,
            max_turn_tokens=grant.total_tokens,
            max_turn_output_tokens=grant.output_tokens,
            message_cap=min(grant.message_cap_usd, Decimal(str(costs.message_max_usd))),
            session_cap=min(grant.session_cap_usd, Decimal(str(costs.session_max_usd))),
            owner_cap=grant.owner_cap_usd,
            now=lambda: datetime.now(UTC),
            verify_authority=verify_grant,
        )
        return await self.run(session_id, request_id, wrapped, limits=limits, expected_grant=grant, catalog=catalog)

    async def run(  # noqa: C901, PLR0912, PLR0913, PLR0915 - one lock and state boundary for the entire turn
        self,
        session_id: str,
        request_id: str,
        model: Model,
        *,
        limits: TurnLimits,
        expected_grant: ModelGrant | None = None,
        catalog: HostToolCatalog | None = None,
        allow_ungranted_tools: bool = True,
        backend_binding: BackendBinding | None = None,
        user_proposal_policy: Callable[[], bool] | None = None,
        playbook_kernel: Kernel | None = None,
        connected: ConnectedReadGrants | None = None,
        connected_set: ConnectedReadSetApprovals | None = None,
        scheduled_notifications: ScheduledNotifications | None = None,
        prepare: Callable[[], None] | None = None,
        capabilities: Sequence[AbstractCapability[TurnDeps]] = (),
        toolbox: TurnToolbox | None = None,
        pace: TurnPace | None = None,
        work: TurnWork | None = None,
        rights: TurnDataRights | None = None,
        job: JobTurn | None = None,
        meter: TurnMeter | None = None,
        runs: RunsOn | None = None,
    ) -> SessionMessage:
        """Execute one accepted message; an interrupted attempt never automatically re-executes.

        `toolbox` gives the turn hz's tools, the browser and found MCP servers in-process (ADR 0162); each call is
        decided by the one tool policy, and only its name and outcome are recorded here.

        With a `pace`, a person's own turn, whatever ends the work early still ends the turn with an answer: a bound,
        the person's Stop, or the end of this process. `work` hears of every step.

        `rights` say what of the person's data the turn may read, and hear of what others read (ADR 0193). Without any
        its answer may leave hz: no exchange that may repeat such data is in its history.

        A run of a `job` hears its job and the time, nothing of the conversation (ADR 0194).

        `runs`: what this turn runs on; every turn that knows it is told so in one line (`_runs_on`).

        The caller must select a trusted, already-authorized model. This method provides no model admission,
        generic grant management or approval issuer. It is intentionally not exposed to user-facing heads.

        Raises:
            HeinzelError: If ownership, request identity or recorded state is invalid or interrupted.
        """
        self._check_owner()
        repo = self._crud.repository
        turn = interactive_turn_id(request_id)
        with repo.main_writer(session_id) as turn_writer, contextlib.ExitStack() as hold:
            self._check_owner()
            if toolbox is not None:
                # Held before the turn is recorded as started: a card being confirmed right now must not leave
                # this message uncertain. Then this one turn runs without its tools (phase 1, ADR 0162).
                try:
                    hold.enter_context(toolbox.answering())
                except HeinzelError:
                    toolbox = None
            if prepare is not None:
                prepare()
            if isinstance(model, (ReservedModel, ClaudeSubscriptionModel)):
                model.bind_fence(TurnAuthorityFence(repo, session_id, turn_writer))
            events = repo.control_read(session_id).events
            if expected_grant is not None and ModelGrants(self._crud).approved(session_id) != expected_grant:
                msg = "The approved model grant changed before the turn started"
                raise HeinzelError(msg)
            if catalog is not None and expected_grant is None:
                msg = "Host operations require a current approved grant"
                raise HeinzelError(msg)
            if expected_grant is not None and expected_grant.allowed_tools and catalog is None:
                msg = "Approved operations require a host-owned tool catalog"
                raise HeinzelError(msg)
            schemas = catalog.approved_preview(session_id, expected_grant) if catalog and expected_grant else []
            connected_schema = connected.tool_schema(session_id) if connected is not None else None
            accepted = message_in(events, request_id)
            if accepted is None:
                msg = "No accepted message exists for this turn"
                raise HeinzelError(msg)
            if prior := reply_in(events, turn):
                return self._crud.read_message(session_id, prior)
            events = still_told(self._crud, session_id, events)  # what the person went back from is not there for it
            # From here on "at 7" and "here" are those of the device it was written on (ADR 0251).
            beside = accepted.data if job is None else {}
            outside = job is not None and (from_outside() or getattr(job, "outside", False) is True)
            hold.enter_context(answering(playbook_kernel, beside, accepted.ts, outside=outside))
            again = begins(events, turn)
            earlier = said_before(self._crud, session_id, events, accepted) if job is None else []
            read = turns_that_read(events)
            before = earlier[-2:]
            untold = answered(earlier) & read
            if rights is None:
                earlier = without(earlier, read)
            elif untold and rights.hears_what_was_read():
                untold = frozenset[str]()
            # What it had read before hz was cut off it may only hear again as it may hear what earlier turns have read.
            hears = turn not in read or (rights is not None and rights.hears_what_was_read())
            taken_up = kept(self._crud, session_id, events, turn) if again is not None and hears else None
            message = self._crud.read_message(session_id, accepted)
            if message.status == "expired":
                msg = "This accepted message is no longer retained"
                raise HeinzelError(msg)
            files = (pace or TurnPace()).files_bytes
            things = ThingsAndNotes(self._crud, session_id, message, events, model, rights, files)
            things.dress = dress_of(playbook_kernel)
            current_item: dict[str, JsonValue] = {"role": message.role, "at": said_at(message.at, accepted.data)}
            current_item |= {"text": message.text} | things.pointed_now(playbook_kernel)
            if pace is None:  # a person's own is accepted already: refused here, it would hold up their whole chat
                refuse_too_long(current_item)
            room = _MAX_HISTORY_JSON_BYTES if pace is None else pace.history_bytes
            wakes = job is None and user_proposal_policy is not None
            # Its own words may repeat private data although nobody read any here: it was made or changed elsewhere.
            hears_all = rights is not None and rights.hears_what_was_read()
            # A summary, also one made during the turn, may repeat any earlier answer.
            summary = kept_summary(self._crud, session_id, events) if pace is not None and not untold else None
            itself = about_itself(self._crud, session_id, room, hears_all=hears_all) if wakes else None
            skills = skills_line(playbook_kernel, session_id) if wakes else None
            folders = folders_line(playbook_kernel, self._crud, session_id) if wakes and hears_all else None
            profile = profile_line(playbook_kernel) if wakes else None
            front = in_front(
                rights.why_untold() if rights is not None and untold else None,
                profile,
                itself,
                skills,
                folders,
            )
            notes = [
                *before_it_answers(toolbox),
                *(pages_here(self._crud, session_id, hears_all=hears_all) if wakes else []),
                *(
                    skill_moment(self._crud, playbook_kernel, session_id, accepted, hears_all=hears_all)
                    if wakes
                    else []
                ),
            ]
            # A run in a folder hears the clocks and no town: what is said there can go anywhere.
            towns = job is None or job.works is None
            where = places_line(playbook_kernel, towns=towns, job=job is not None) if wakes or job is not None else ""
            if where:
                # Sent once and kept nowhere. The language again behind it: names of zones made an AI answer in German.
                notes += [{"role": "system", "text": text} for text in (where, things.language()) if text]
            room -= len(json.dumps([*front, *notes], ensure_ascii=True))
            # Kept with its message, as every line that is another one at each question (`_beside`): behind the talk
            # it would hide the talk from Claude's cache, which finds again only what it once held whole.
            here = things.itself = told_in(self._crud, session_id, events, turn, runs) if runs is not None else ""
            told = newest_that_fit(self._crud, session_id, events, earlier, room, summary, untold)
            history = (told.turns if pace is None else answered(earlier)) - untold
            if rights is not None:
                rights.heard(history)
                know_again(rights, events, turn)

            def prompt_with(told: Told) -> Prompt:
                note_heard(session_id, told, accepted)
                asked = model, front, told.entries, current_item, message.at, notes
                return (
                    things.prompt(*asked)
                    if job is None
                    else with_line(where, "\n".join(filter(None, [here, job.said])))
                )

            with repo.control_writer(session_id) as writer:
                # Retire and launch share this lock: a Heinzel retired after its message was accepted never wakes.
                # A turn whose start is already recorded finishes normally.
                if stopped := reply_in(newest := repo.control_read(session_id).events, turn):  # a Stop came first
                    return self._crud.read_message(session_id, stopped)
                if is_retired(newest):
                    msg = "This Heinzel is retired; restore it to chat with it again"
                    raise HeinzelError(msg)
                if (again := begins(newest, turn)) is not None:
                    writer.append(WENT_ON, key=f"{turn}-{again.time}", turn=turn, data={"time": again.time})
                else:
                    writer.append(
                        "interactive.started",
                        key=turn,
                        turn=turn,
                        data={
                            "message_id": request_id,
                            **({"billing": paid_by(backend_binding)} if backend_binding else {}),
                            **begins_on(backend_binding, runs, job=job is not None),
                        },
                    )

            job_tools = (
                job.tools
                if job is not None
                else FileTools(
                    things,
                    self._crud,
                    session_id,
                    playbook_kernel,
                    rights=rights,
                    turn=turn,
                    # A turn without rights has no tool that reaches out, but its history may hold what one was told.
                    stranger=bool(history & turns_that_heard_a_stranger(events)),
                    hears_all=hears_all,
                    message=own_words(accepted, message.text),
                    search=self._search,
                )
                if user_proposal_policy is not None
                else None
            )

            if job is not None and isinstance(job_tools, WebTools):
                job_tools.takes_rights(rights)
                if self._search is not None:
                    job_tools.search = self._search
            heard_from = partial(note_connected, repo, session_id, turn, rights=rights, tools=job_tools)
            tell_of_strangers(things, job_tools, heard_from, repo, turn)
            if passed_on(accepted):
                heard_from("")
            if job is None and isinstance(job_tools, FileTools):
                if came_through(accepted):
                    job_tools.written_elsewhere()
                elif told_from_elsewhere(events, earlier, answered(earlier)) or heard_from_elsewhere(events, turn):
                    job_tools.hears_elsewhere()

            deps = TurnDeps(
                session_id,
                turn,
                "asked",
                TurnAuthority(
                    principal_id=self._owner,
                    backend_id="internal-trusted-model",
                    binding_revision=1,
                    grant_revision=expected_grant.revision if expected_grant is not None else 1,
                    policy_revision=1,
                ),
            )
            own = TurnDispatch(
                self._crud,
                session_id,
                turn,
                deps,
                turn_writer,
                message.text,
                heard_from,
                policy=user_proposal_policy,
                playbook_kernel=playbook_kernel,
                allow_ungranted_tools=allow_ungranted_tools,
                expected_grant=expected_grant,
                catalog=catalog,
                schemas=schemas,
                connected=connected,
                connected_schema=connected_schema,
                connected_set=connected_set,
                scheduled_notifications=scheduled_notifications,
                job_tools=job_tools,
                rights=toolbox.rights if toolbox is not None else None,
                numbers=count(1 + (again.calls if again is not None else 0)),
            )
            if toolbox is not None and again is not None:
                toolbox.counts_from(again.direct)
            looked = toolbox.looked if toolbox is not None else set[int]()

            def checkpoint(item: EngineCheckpoint) -> None:
                self._check_owner()
                if again is not None:
                    item = replace(item, step=item.step + again.step)
                # A run is never taken up again, and its copy would hold every mail it read, or what a search found.
                if job is not None or self._searched() or (toolbox is not None and toolbox.holds_a_text()):
                    return
                with repo.control_writer(session_id) as writer:
                    # Where a person was is kept nowhere, nor is the profile (ADR 0251, 0242).
                    kept_copy = without_unkept(without_line(item.body(), where))
                    body = immutable_body(writer, "turn-checkpoint", kept_copy, control=True)
                    data = body.model_dump(mode="json")
                    writer.append("interactive.checkpoint", turn=turn, key=f"{turn}-{item.step}", data=data)

            work = work or TurnWork()

            def dispatch_watched(name: str, arguments: dict[str, JsonValue]) -> str:
                # the others only take a moment, but a site may take its time
                writes = name not in {"connected_read", "connected_read_set", "web_pictures"} and (
                    name != "web_fetch" or bool(arguments.get("save_as"))
                )
                with work.step(own_step(name, arguments), writes=writes) as wanted:
                    answer = own.dispatch(name, arguments) if wanted is not None else ENDING
                return answer if writes else things.said.keep(answer, arguments)

            def recorded(call: int, name: str, status: str, about: str = "") -> None:
                self._direct_event(session_id, turn, call, name, status, about, looks=call in looked)

            direct = (
                toolbox.pydantic_tools(
                    pictures=not isinstance(model, ClaudeSubscriptionModel),  # it takes text tool results only
                    record=recorded,
                    work=work,
                    heard=things.said_with(toolbox),
                )
                if toolbox is not None
                else []
            ) + (job_tools.tools(dispatch_watched) if job_tools is not None else [])
            order = None
            if job is None and isinstance(job_tools, CrewTools):
                once_more = partial(self._direct_event, session_id, turn, 0, ASKED_AGAIN, "completed", looks=True)
                said = said_right_before(self._crud, session_id, events, accepted, without(before, untold))
                order = or_a_yes(job_tools.plain_order(once_more), said, {tool.name for tool in direct})
            named = [NamedAtWork(runs, meter)] if runs is not None and meter is not None else []
            around = [SensesAtWork(self._crud, session_id), *named, *reads(job_tools)]
            capabilities = [*around, *capabilities, *checks_of(toolbox, job, order)]
            capabilities += keeps_words(self._crud, session_id, turn, job)
            direct, anew = as_wanted(direct)
            if isinstance(model, ClaudeSubscriptionModel):  # every other model hears the whole schema of each tool
                direct += details_tool(ToolWords.of(tool.tool_def) for tool in direct)
            instructions = (
                job.instructions + " " + WHO["English"]
                if job is not None
                else (toolbox.instructions + " " if toolbox is not None else "")
                + said_in_a_chat(playbook_kernel, self._crud, session_id, events, anew(CREW_SAYS + TURNS_SAY))
                + getattr(job_tools, "says", "")
                + through_use_tool(own.offered)
            )
            end: dict[str, Any] = {"status": "completed"}
            timer = None
            if wakes and not message.things:
                timer = timer_reply(
                    playbook_kernel,
                    self._crud,
                    session_id,
                    turn,
                    accepted=accepted,
                    text=message.text,
                    stopped=lambda: StopWatch(repo, session_id, turn).wanted(),
                )
            if timer is not None:
                text, waiting = timer, False
            elif pace is None:
                result = await run_turn(
                    model,
                    deps,
                    prompt_with(told),
                    instructions=instructions,
                    limits=limits,
                    checkpoint=checkpoint,
                    dispatch=own.dispatch,
                    capabilities=capabilities,
                    tools=direct,
                )
                if result.outcome is None or result.status not in {"completed", "waiting"}:
                    msg = "The turn did not complete; its outcome requires inspection before retry"
                    raise HeinzelError(msg)
                text = answer_of(dict(result.outcome), run=job is not None)
                waiting = result.status == "waiting"
            else:
                async with work.watching(StopWatch(repo, session_id, turn).wanted):
                    summed = (
                        await sum_up(
                            self._crud,
                            model,
                            deps,
                            work,
                            told,
                            events=events,
                            earlier=earlier,
                            room=room,
                            limits=limits,
                            capabilities=capabilities,
                        )
                        if job is None and taken_up is None
                        else SummedUp(told)
                    )
                    if limits.total_tokens is not None:  # the cap that guards money counts the summary too
                        limits = limits.model_copy(update={"total_tokens": max(1, limits.total_tokens - summed.tokens)})
                    ended = await run_long_turn(
                        model,
                        deps,
                        prompt_with(summed.told) if taken_up is None else with_line(where, said_again(profile, here)),
                        instructions=instructions,
                        pace=pace,
                        work=work,
                        limits=limits,
                        checkpoint=checkpoint,
                        dispatch=dispatch_watched if job is None else None,
                        capabilities=capabilities,
                        tools=direct,
                        did=partial(what_it_did, toolbox),
                        group=partial(group_of, toolbox),
                        spent=summed.seconds,
                        conversation=taken_up,
                    )
                if ended.ending == "restart" and waits_for_hz(repo.control_read(session_id).events, turn):
                    msg = "hz is restarting. This answer goes on by itself afterwards"
                    raise HeinzelError(msg)
                work.closed = True
                end = ended.said() if job_tools is None else job_tools.ended(ended, pace)
                record = repo.control_read(session_id).events
                done, names = steps_of(record, turn), names_of(record, turn)
                text = answer_text(ended, pace, work, done, run=job is not None, names=names)
                # Nobody answers a run, and its question could carry what it read into a connected chat.
                asks = ended.outcome.question if ended.outcome is not None and job is None else None
                waiting = ended.ending is None and asks is not None
            record = repo.control_read(session_id).events
            reply = SessionMessage(
                id="reply-" + hashlib.sha256(request_id.encode()).hexdigest(),
                seq=1,
                turn_id=turn,
                role="assistant",
                text=text if job_tools is None else job_tools.with_changes(text),
                at=datetime.now(UTC),
                steps=len(steps_of(record, turn)),
                seconds=seconds_since(record, turn),
                backend_binding=backend_binding,
                # This meter knows only what came after a restart, and part of a price is no price.
                **(price_of(meter, backend_binding) if again is None else {}),
                first_word_seconds=first_word_after(record, turn) if again is None else None,
                hz_version=__version__,
                noticed=noticed_in(record, turn),
                **end,
            )
            self._check_owner()
            with repo.control_writer(session_id) as writer:
                body = immutable_body(writer, "reply", reply.model_dump(mode="json"), control=True)
                event = writer.append(
                    "message.replied",
                    key=turn,
                    turn=turn,
                    data={"message_id": reply.id, **body.model_dump(mode="json")},
                )
                if waiting:  # it asks the owner: chat may ask too (ADR 0160)
                    writer.append(QUESTION_ASKED, key=f"question-{turn}", turn=turn, data={"message_id": reply.id})
            return self._crud.read_message(session_id, event)

    def activity(self, session_id: str, *, limit: int = 30) -> list[ToolActivity]:
        """Project only host-recorded, redacted tool events for the current owner.

        Raises:
            HeinzelError: If the owner, limit or event provenance is invalid.
        """
        self._check_owner()
        return TurnActivityProjection(self._crud).activity(session_id, limit=limit)

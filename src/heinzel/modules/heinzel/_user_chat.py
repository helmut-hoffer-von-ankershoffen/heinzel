"""User-requested durable chat on the selected Claude Code subscription or a plugin's models (ADR 0159).

On Claude Code this invokes only the installed user-selected CLI with its documented restricted flags. On a plugin's
`ai-models` option hz's engine runs the model the plugin built, checking before each request that the choice holds.
Host tools are denied by default, except for bounded private proposal operations. What a turn used goes into the
ledger, with its price when the way that answered names one (`_turn_use`).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._behind_a_run",
    "heinzel.modules.heinzel._chat_access",
    "heinzel.modules.heinzel._claude_verifier",
    "heinzel.modules.heinzel._connected_grants",
    "heinzel.modules.heinzel._connected_read_set_approvals",
    "heinzel.modules.heinzel._connected_read_set_reviews",
    "heinzel.modules.heinzel._connected_read_sets",
    "heinzel.modules.heinzel._context_kept",
    "heinzel.modules.heinzel._first_word",
    "heinzel.modules.heinzel._go_on",
    "heinzel.modules.heinzel._helper_tools",
    "heinzel.modules.heinzel._job_stop",
    "heinzel.modules.heinzel._job_turn",
    "heinzel.modules.heinzel._key_limit",
    "heinzel.modules.heinzel._left_turns",
    "heinzel.modules.heinzel._model_names",
    "heinzel.modules.heinzel._model_ready",
    "heinzel.modules.heinzel._model_versions",
    "heinzel.modules.heinzel._models",
    "heinzel.modules.heinzel._newer_message",
    "heinzel.modules.heinzel._picture_destination",
    "heinzel.modules.heinzel._plugin_choice",
    "heinzel.modules.heinzel._profile_out",
    "heinzel.modules.heinzel._scheduled_notifications",
    "heinzel.modules.heinzel._search_ways",
    "heinzel.modules.heinzel._session_crud",
    "heinzel.modules.heinzel._session_models",
    "heinzel.modules.heinzel._stop_now",
    "heinzel.modules.heinzel._subscription_slots",
    "heinzel.modules.heinzel._talk_length",
    "heinzel.modules.heinzel._turn_activity",
    "heinzel.modules.heinzel._turn_ahead",
    "heinzel.modules.heinzel._turn_at_rest",
    "heinzel.modules.heinzel._turn_hooks",
    "heinzel.modules.heinzel._turn_now",
    "heinzel.modules.heinzel._turn_pace",
    "heinzel.modules.heinzel._turn_progress",
    "heinzel.modules.heinzel._turn_stop",
    "heinzel.modules.heinzel._two_places",
    "heinzel.modules.heinzel._unanswered",
]

import asyncio
import shutil
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING, Literal

from heinzel import Config, CurrentUser, HeinzelError, Kernel, Notifications, UsageEntry
from heinzel.kernel import PRIVATE_WRITE, Emit, RunnerSnapshotProvider
from heinzel.kernel import ProcessOutcome as Outcome
from heinzel.kernel import run_bounded_process as run_bounded
from heinzel.kernel.ai._agent_writes import caller_or_none
from heinzel.modules.heinzel._behind_a_run import ItsTurn, is_run, run_at_work, told_to, waits_for
from heinzel.modules.heinzel._chat_access import CLAUDE_CODE
from heinzel.modules.heinzel._claude_verifier import ClaudeVerifier
from heinzel.modules.heinzel._connected_grants import ConnectedReadGrants
from heinzel.modules.heinzel._connected_read_set_approvals import ConnectedReadSetApprovals
from heinzel.modules.heinzel._connected_read_set_reviews import ConnectedReadSetReviews
from heinzel.modules.heinzel._connected_read_sets import ConnectedReadSets
from heinzel.modules.heinzel._context_kept import CLAUDE_WINDOW
from heinzel.modules.heinzel._first_word import hears_first_word
from heinzel.modules.heinzel._go_on import begins, next_time, slots_of
from heinzel.modules.heinzel._helper_tools import Turn, offer_helpers
from heinzel.modules.heinzel._job_stop import stopped_early
from heinzel.modules.heinzel._job_turn import JobTurn, intelligence_of
from heinzel.modules.heinzel._key_limit import key_limit_of
from heinzel.modules.heinzel._left_turns import leaving, tools_called
from heinzel.modules.heinzel._model_names import short
from heinzel.modules.heinzel._model_ready import ready_model
from heinzel.modules.heinzel._model_versions import claude_watched, noting
from heinzel.modules.heinzel._models import HeinzelSettings
from heinzel.modules.heinzel._newer_message import go_past, set_aside
from heinzel.modules.heinzel._picture_destination import CLAUDE_FILES
from heinzel.modules.heinzel._plugin_choice import PluginModels, PluginTurnChoice  # noqa: TC001
from heinzel.modules.heinzel._profile_out import goes_out
from heinzel.modules.heinzel._scheduled_notifications import ScheduledNotificationPolicy, ScheduledNotifications
from heinzel.modules.heinzel._search_ways import Answers, search_in
from heinzel.modules.heinzel._session_crud import SessionCrud
from heinzel.modules.heinzel._session_models import QUESTION_ASKED, BackendBinding
from heinzel.modules.heinzel._stop_now import (
    StoppableWork,
    StoppedTurn,
    end_now,
    once_free,
    reply_in,
    reply_of,
    unless_stopped,
)
from heinzel.modules.heinzel._subscription_slots import SubscriptionSlots
from heinzel.modules.heinzel._talk_length import as_chosen
from heinzel.modules.heinzel._turn_access import TurnAccess
from heinzel.modules.heinzel._turn_activity import TurnActivityProjection, interactive_turn_id
from heinzel.modules.heinzel._turn_ahead import begin_turn
from heinzel.modules.heinzel._turn_at_rest import record_and_running
from heinzel.modules.heinzel._turn_hooks import measures, shows_pieces
from heinzel.modules.heinzel._turn_now import UNSEEN
from heinzel.modules.heinzel._turn_pace import SPARE_REQUESTS, TurnPace, chat_pace, fitting
from heinzel.modules.heinzel._turn_progress import Titles, UserTurnSteps, step_teller, steps_of_turn, where_it_stands
from heinzel.modules.heinzel._turn_stop import ask_to_stop, read_for_attempt
from heinzel.modules.heinzel._turn_use import TurnMeter, meter_of
from heinzel.modules.heinzel._two_places import remember
from heinzel.modules.heinzel._unanswered import NEVER_ANSWERED, left_unstarted
from heinzel.modules.heinzel._user_chat_models import (
    UserChatAnswer,
    UserToolActivity,
    UserTurnResolution,
    UserTurnState,
)

if TYPE_CHECKING:
    from pydantic_ai.capabilities import AbstractCapability
    from pydantic_ai.models import Model

    from heinzel.modules.heinzel._claude_subscription_model import ClaudeSubscriptionModel
    from heinzel.modules.heinzel._engine import TurnDeps
    from heinzel.modules.heinzel._levels import LevelChoice
    from heinzel.modules.heinzel._plugin_turn import PluginTurnGuard
    from heinzel.modules.heinzel._self_chat_questions import QuestionRelay

_HEADS = frozenset({"cli", "api-bearer", "web-session", "web-device"})
_ANSWERED = _HEADS | {"self-chat"}
"""Who a person's own turn comes from: a head, or the owner's answer in chat (ADR 0160); never the daemon."""
_MAX_OUTPUT = 128 * 1024
PLUGIN_TURN_TOKENS = 1_000_000
"""The most tokens one turn on a plugin's model may move, input and output, across its requests (ADR 0159).

What it reads from the prompt cache counts a tenth, as it is priced (ADR 0203).
"""
BUILD_TIMEOUT = 30.0
"""How long a plugin may take to build its model; building must not call it."""


def _person_watches() -> bool:
    """Whether a person head made the call that runs this turn (ADR 0162); any other caller, or none, is not."""
    caller = caller_or_none()
    return caller is not None and caller.kind == "person" and caller.attended


class UserChatService(TurnAccess):
    """Dispatch one already accepted direct-user message using current selected access, never a schedule."""

    def __init__(  # noqa: PLR0913 - independent host authority and model seams
        self,
        crud: SessionCrud,
        current: CurrentUser,
        runner_settings: RunnerSnapshotProvider,
        *,
        connected: Callable[[], ConnectedReadGrants] | None = None,
        notifications: Callable[[], Notifications] | None = None,
        playbook_kernel: Kernel | None = None,
        load: Callable[[], Config] = lambda: Config.load(Path.home()),
        execute: Callable[..., Outcome] = run_bounded,
        models: "PluginModels | None" = None,
        usage: Callable[[UsageEntry], None] | None = None,
        emitter: Callable[[], Emit] | None = None,
        tools_kernel: Kernel | None = None,
        ends: Callable[[], Callable[[], bool]] | None = None,
    ) -> None:
        self._crud, self.current, self._load, self.which, self._execute = crud, current, load, shutil.which, execute
        self._models = models
        self._usage = usage
        self._emitter = emitter
        self._runner_settings = runner_settings
        self._connected = connected
        self._notifications = notifications
        self._playbook_kernel = playbook_kernel
        remember(playbook_kernel)  # a press may come before the first turn, and its card names a time
        self._tools_kernel = tools_kernel
        """Gives a turn hz's tools, the browser and found MCP servers in-process (ADR 0162); None gives none."""
        self._ends = ends
        """Asked on the operation's thread: how a turn learns that the process it runs in is about to end."""
        self.titles = Titles(tools_kernel)
        self.questions: QuestionRelay | None = None
        """Asks a turn's question in chat too, when the owner switched that on (ADR 0160); None asks nothing."""

    def connected_grants(self) -> ConnectedReadGrants:
        """Resolve owner-bound connected grants only inside an authenticated host call.

        Raises:
            HeinzelError: If connected reads are not configured.
        """
        if self._connected is None:
            msg = "Connected reads are unavailable"
            raise HeinzelError(msg)
        return self._connected()

    def binding_terms(self, session: str | None = None) -> dict[str, object]:
        """What an approved schedule or draft is bound to: the access and model it runs on now, never a credential.

        With `session`, the Heinzel's level chooses the model as its turns do (ADR 0158), so a level or provider
        change after approval changes the terms whenever it changes the model.

        Raises:
            HeinzelError: If the selected access cannot be observed.
        """
        plugin = self.plugin_selected(session)
        if plugin is not None:
            return plugin.terms()
        level = self.claude_level(session) if session is not None else None
        limits, runner = self.selected(session)
        path = self.which(runner.claude_executable)
        if path is None:
            msg = "The selected Claude Code executable is unavailable"
            raise HeinzelError(msg)
        executable, digest = self.executable(path)
        return {
            "executable": str(executable),
            "digest": digest,
            "budget_mode": limits.subscription_budget_mode,
            "model": runner.model,
            "runner_revision": runner.revision,
            **({"level_model": level.model} if level is not None and level.model is not None else {}),
        }

    def person(self) -> None:
        """Whether the owner asks, through one of hz's own heads.

        Raises:
            HeinzelError: If somebody or something else does.
        """
        context = self.current.context()
        if (
            context.authentication not in _HEADS
            or PRIVATE_WRITE not in context.permissions
            or context.principal != self.current.owner()
            or self._crud.repository.principal_id != context.principal.id
        ):
            msg = "This chat turn requires an authenticated user request"
            raise HeinzelError(msg)

    def _owner(
        self, session: str, request: str, *, allow_daemon_origin: bool = False, allow_chat_origin: bool = False
    ) -> None:
        self.person()
        events = self._crud.repository.control_read(session).events
        matches = [event for event in events if event.kind == "message.accepted" and event.key == f"message-{request}"]
        allowed_origins = _HEADS
        if allow_daemon_origin:
            allowed_origins = _ANSWERED | frozenset(["daemon", NEVER_ANSWERED])
        elif allow_chat_origin:
            allowed_origins = _ANSWERED
        if (
            len(matches) != 1
            or matches[0].data.get("origin") not in allowed_origins
            or matches[0].data.get("message_id") != request
        ):
            msg = "This message has no authenticated user-chat origin"
            raise HeinzelError(msg)

    def _login(self, executable: Path) -> None:
        from heinzel.modules.heinzel._claude_subscription_model import require_subscription_login  # noqa: PLC0415 - model runtime only when checking selected AI access

        require_subscription_login(executable, self._execute)

    @staticmethod
    def executable(found: str) -> tuple[Path, str]:
        from heinzel.modules.heinzel._claude_subscription_model import executable_digest  # noqa: PLC0415 - model runtime only when checking selected AI access

        try:
            executable = Path(found).resolve(strict=True)
            return executable, executable_digest(executable)
        except OSError:
            pass
        msg = "The selected Claude Code executable is unavailable"
        raise HeinzelError(msg)

    async def answer(self, session: str, request: str) -> UserChatAnswer:
        """Run or recover this exact request; an interrupted turn is never launched again, and holds up no later one.

        Raises:
            HeinzelError: If user origin, configured access, bounds, or the stored turn cannot be verified.
        """
        self._owner(session, request)
        pace, work = self.pace_of(session), StoppableWork()
        emit = self._emitter() if self._emitter is not None and not UNSEEN.get() else None  # on the operation's thread
        ends = self._ends() if self._ends is not None else lambda: False
        turn = ItsTurn(self._crud.repository, session, request, ends, told_to(emit))
        answer = turn.answered(
            lambda: self.dispatch(
                session,
                request,
                lambda: self._owner(session, request),
                pace.requests,
                pace.seconds,
                user_proposals=True,
                prepare=lambda: go_past(self._crud, session, request, self.current.context().authentication),
                attended=_person_watches(),
                pace=pace,
                reads_data=True,
                work=work,
            )
        )
        return await unless_stopped(self._crud, session, request, work, answer)

    def pace(self) -> TurnPace:
        """How long a person's own turn may work, read from the settings for every message."""
        return chat_pace(self._load().settings(HeinzelSettings, "heinzel"))

    def pace_of(self, session: str) -> TurnPace:
        """`pace` with the length its person chose for this talk."""
        return as_chosen(self.pace(), self._crud.repository.control_read(session).events)

    @staticmethod
    def pace_with(plugin: "PluginTurnChoice | None", pace: TurnPace) -> TurnPace:
        """`pace` with as much of the talk as the chosen model holds; every model of a Claude plan holds all of it."""
        return fitting(pace, CLAUDE_WINDOW if plugin is None else plugin.offer.context_window)

    def _owned(self) -> str:
        return self._crud.repository.principal_id

    async def dispatch(  # noqa: PLR0913 - private dispatcher receives exact host policy
        self,
        session: str,
        request: str,
        verify: Callable[[], None],
        max_requests: int,
        duration: float,
        *,
        user_proposals: bool,
        prepare: Callable[[], None] | None = None,
        connected_allowed: bool = False,
        notification_policy: ScheduledNotificationPolicy | None = None,
        notification_contract: str | None = None,
        notification_schedule: str | None = None,
        notification_binding: str | None = None,
        attended: bool = False,
        pace: TurnPace | None = None,
        reads_data: bool = False,
        in_chat: bool = False,
        job: "JobTurn | None" = None,
        work: StoppableWork | None = None,
    ) -> UserChatAnswer:
        """Run one accepted message of `session` as a turn; `attended` when the person sent it and watches.

        With a `pace` the turn ends with an answer whatever stopped its work (`_long_turn.py`). Only a turn whose answer
        stays in this conversation says `reads_data`: any other is offered nothing of the person's data and hears
        nothing of what was read before, for its answer may leave hz (ADR 0193). `in_chat`: the person wrote it in
        their connected chat, so they are there, but not at the app. `job`: a job's run (ADR 0194). `work` hears a Stop.

        Raises:
            HeinzelError: If the turn may not run, or a recorded state forbids running it again.
        """
        started = await begin_turn(hurried=job is None)
        verify()
        turn = interactive_turn_id(request)
        events = read_for_attempt(self._crud.repository, session, turn)
        if prior := reply_in(events, turn):
            return UserChatAnswer(
                session_id=session, request_id=request, message=self._crud.read_message(session, prior)
            )
        again = begins(events, turn)
        from heinzel.modules.heinzel._answer_limits import AnswerLimits  # noqa: PLC0415 - model execution only
        from heinzel.modules.heinzel._chat_diagnostics import prepare_toolbox  # noqa: PLC0415 - model execution only
        from heinzel.modules.heinzel._chat_places import first_of, off_here  # noqa: PLC0415 - model execution only
        from heinzel.modules.heinzel._data_hour import around, rights_in_chat  # noqa: PLC0415 - model execution only
        from heinzel.modules.heinzel._interactive_turn import InteractiveTurn  # noqa: PLC0415 - model execution only during a turn

        emit = self._emitter() if self._emitter is not None and not UNSEEN.get() else None  # on the operation's thread
        ends = self._ends() if self._ends is not None else lambda: False
        plugin, level = await asyncio.to_thread(self.for_a_turn, session, job, talk=user_proposals)
        meter = meter_of(self._crud, session, turn, "chat" if user_proposals else "scheduled", self._usage, job)
        emit = hears_first_word(turn, emit)
        hooks = work.steers(self._crud, session, turn, emit) if work and job is None else []
        limits = AnswerLimits(requests=max_requests, total_tokens=None, output_tokens=None, timeout_seconds=duration)
        if plugin is None:
            admitted = max_requests if pace is None else max_requests + SPARE_REQUESTS
            claude, unchanged, binding = await self._claude_model(meter, verify, admitted, duration, job, level=level)
            claude.turn_id = slots_of(claude.turn_id, again)
            model: Model = claude
            hooks.extend(shows_pieces(claude, emit if attended else None))  # nobody reads along in any other turn
        else:
            model, unchanged, binding, hook = await self._plugin_model(plugin, verify, meter, job)
            hooks.append(hook)
            limits = limits.model_copy(update={"total_tokens": (job and job.tokens) or PLUGIN_TURN_TOKENS})
        from heinzel.modules.heinzel._reply_stream import reply_streams  # noqa: PLC0415 - model execution only during a turn
        from heinzel.modules.heinzel._runs_on import if_known  # noqa: PLC0415 - as above

        hooks.extend(reply_streams(emit, model))  # innermost: the guard checks and records a streamed request too
        scheduled_notice = None
        if notification_policy is not None:
            if (
                self._notifications is None
                or notification_contract is None
                or notification_schedule is None
                or notification_binding is None
                or user_proposals
            ):
                msg = "Scheduled notification authority is unavailable"
                raise HeinzelError(msg)
            scheduled_notice = ScheduledNotifications(
                self._crud,
                self.current,
                self._notifications(),
                session=session,
                turn=turn,
                contract_sha256=notification_contract,
                schedule_request=notification_schedule,
                schedule_sha256=notification_binding,
                policy=notification_policy,
                verify=verify,
                connected=self.connected_grants() if notification_policy.item_evidence is not None else None,
            )
        connected = self._connected() if (user_proposals or connected_allowed) and self._connected else None
        connected_set = (
            ConnectedReadSetApprovals(ConnectedReadSetReviews(ConnectedReadSets(self._crud, self.current), connected))
            if user_proposals and connected is not None
            else None
        )
        rights = (
            rights_in_chat(self, session, turn, around(self._tools_kernel, plugin), attended=attended, in_chat=in_chat)
            if reads_data and job is None
            else job.rights(self.current, self._crud.repository, session, turn)
            if job is not None
            else None
        )
        if rights is not None:
            rights.repeats = goes_out(self._tools_kernel, self._crud, session)
        toolbox, diagnostics = (
            await prepare_toolbox(
                # An answer that leaves hz needs no tools, and one could hand it what a turn with rights had put down:
                # the name of a contract, or the address of an open tab.
                self._tools_kernel if rights is not None else None,
                session,
                self._owned(),
                attended=attended,
                emit=emit,
                started=started,
                rights=rights,
                off=off_here(events),
                first=first_of(events, turn),
            )
            if job is None
            else (await asyncio.to_thread(job.toolbox, self._tools_kernel, session, self._owned(), rights), None)
        )
        offer_helpers(toolbox, self, self._tools_kernel, Turn(session, turn, rights, verify, job), attended, events)
        hooks[:] = [
            *(measures(self._crud, meter, emit if attended else None, diagnostics) if job is None else ()),
            *hooks,
            *(job.checks() if job is not None else (diagnostics,) if diagnostics else ()),
        ]
        await once_free(self._crud.repository, session, work)
        message = await InteractiveTurn(
            self._crud,
            await search_in(self, meter, Answers(model, unchanged, plugin, hooks), rights, job or user_proposals),
        ).run(
            session,
            request,
            model,
            limits=limits,
            allow_ungranted_tools=False,
            user_proposal_policy=unchanged if user_proposals else None,
            playbook_kernel=self._playbook_kernel if user_proposals else None,
            prepare=prepare,
            connected=connected,
            connected_set=connected_set,
            scheduled_notifications=scheduled_notice,
            backend_binding=binding,
            file_destination=(plugin.destination if plugin is not None else CLAUDE_FILES).id,
            capabilities=hooks,
            toolbox=toolbox,
            pace=self.pace_with(plugin, pace) if pace is not None else None,
            work=(work or StoppableWork()).begins(ends, step_teller(emit, self.titles, turn)),
            rights=rights,
            job=job,
            meter=meter,
            runs=if_known(binding, plugin, self.last_named),
        )
        if self.questions is not None and any(
            e.kind == QUESTION_ASKED and e.key == f"question-{turn}"
            for e in self._crud.repository.control_read(session).events
        ):
            self.questions.asked(session, turn)
        return UserChatAnswer(session_id=session, request_id=request, message=message)

    async def answer_from_chat(self, session: str, request: str) -> UserChatAnswer:
        """Run the turn for an answer the owner gave in chat, as if typed (ADR 0160); only the relay calls it.

        Raises:
            HeinzelError: If the call isn't the owner's `self-chat` identity, or the message didn't come from chat.
        """

        def verify() -> None:
            context = self.current.context()
            events = self._crud.repository.control_read(session).events
            accepted = [e for e in events if e.kind == "message.accepted" and e.key == f"message-{request}"]
            if (
                context.authentication != "self-chat"
                or PRIVATE_WRITE not in context.permissions
                or context.principal != self.current.owner()
                or len(accepted) != 1
                or accepted[0].data.get("origin") != "self-chat"
            ):
                msg = "This message has no chat answer origin"
                raise HeinzelError(msg)

        pace, work = self.pace_of(session), StoppableWork()
        answer = self.dispatch(
            session,
            request,
            verify,
            pace.requests,
            pace.seconds,
            user_proposals=True,
            pace=pace,
            reads_data=True,
            in_chat=True,
            work=work,
        )
        return await unless_stopped(self._crud, session, request, work, answer)

    async def aside(  # noqa: PLR0913, PLR0917 - what one request is, and for whom
        self,
        session: str,
        turn: str,
        seconds: float,
        job: "JobTurn | None" = None,
        verify: Callable[[], None] | None = None,
        requests: int = 1,
    ) -> "tuple[Model, list[AbstractCapability[TurnDeps]]]":
        """The chat's own AI for one request beside its answers; it counts like one of them, or for `job` like a run.

        `verify`: what must still hold when it is asked; by default that a person asks. `requests`: how often this
        `turn` may ask at most.
        """
        still = verify or self.person
        meter = meter_of(self._crud, session, turn, "chat" if job is None else "scheduled", self._usage, job)
        plugin, level = await asyncio.to_thread(self.for_a_turn, session, job, talk=job is None)
        if plugin is None:
            claude, _, _ = await self._claude_model(meter, still, requests, seconds, job, level=level)
            return claude, []
        model, _, _, hook = await self._plugin_model(plugin, still, meter, job)
        return model, [hook]

    async def _claude_model(  # noqa: PLR0913 - the turn, its bounds, and a helper's own slots and model
        self,
        meter: TurnMeter,
        verify: Callable[[], None],
        max_requests: int,
        duration: float,
        job: "JobTurn | None",
        *,
        slots_for: str = "",
        level: "LevelChoice | None" = None,
    ) -> "tuple[ClaudeSubscriptionModel, Callable[[], bool], BackendBinding]":
        """The selected Claude Code subscription as the turn's model, with its continuity check.

        Raises:
            HeinzelError: If the selected executable is unavailable or not signed in.
        """
        session, turn = meter.session, meter.turn
        intelligence = await asyncio.to_thread(intelligence_of, self._crud, session, job)
        level = level or await asyncio.to_thread(self.claude_level, session, job)
        initial, runner = await asyncio.to_thread(self.selected, session)
        found = self.which(runner.claude_executable)
        if found is None:
            msg = "The selected Claude Code executable is unavailable"
            raise HeinzelError(msg)
        executable, digest = await asyncio.to_thread(self.executable, found)
        await asyncio.to_thread(self._login, executable)
        from heinzel.modules.heinzel._claude_subscription_model import (  # noqa: PLC0415 - model construction after owner and access checks
            ClaudeSubscriptionModel,
            SubscriptionAdmission,
        )

        policy = SubscriptionAdmission(
            self.current.principal().id,
            session,
            1,
            max_requests,
            duration,
            _MAX_OUTPUT,
            model=level.model if level is not None else None,
            effort=level.effort if level is not None else None,
        )

        def unchanged() -> bool:
            verify()
            current, selected = self.selected(session)
            resolved = self.which(selected.claude_executable)
            return (
                current.subscription_budget_mode == initial.subscription_budget_mode  # no other setting is about access
                and selected == runner
                and resolved is not None
                and Path(resolved).resolve() == executable
                and intelligence_of(self._crud, session, job) == intelligence  # else the turn ends
            )

        verifier = ClaudeVerifier(unchanged, executable, digest, policy)
        model = ClaudeSubscriptionModel(
            executable,
            policy,
            verifier,
            lambda: policy if unchanged() else replace(policy, revision=2),
            slots=SubscriptionSlots(self._crud.repository),
            turn_id=slots_for or turn,
            execute=claude_watched(self._execute, self.names_kept, CLAUDE_CODE, policy.model, meter),
            used=self.hears(meter, policy.model),
        )
        binding = BackendBinding(
            backend=CLAUDE_CODE,
            mode="cli-model",
            revision=1,
            model=level.model if level is not None else None,
            effort=level.effort if level is not None else None,
            level=level.record if level is not None else None,
        )
        return model, unchanged, binding

    async def _plugin_model(
        self, plugin: "PluginTurnChoice", verify: Callable[[], None], meter: TurnMeter, job: "JobTurn | None"
    ) -> "tuple[Model, Callable[[], bool], BackendBinding, PluginTurnGuard]":
        """The plugin's own Pydantic AI model and hz's capability for the turn (ADR 0159).

        Raises:
            HeinzelError: If the plugin can't build the model in time, or returns no Pydantic AI model.
        """
        from heinzel.modules.heinzel._plugin_turn import guard  # noqa: PLC0415 - model execution only during a turn

        held = plugin.held()

        def unchanged() -> bool:
            verify()
            return self._plugin_held(plugin.session, job) == held

        def still() -> None:
            if not unchanged():
                msg = "The selected AI access or model changed during this turn"
                raise HeinzelError(msg)

        model = await ready_model(plugin, BUILD_TIMEOUT)
        meter.asked = plugin.offer.id
        limit = key_limit_of(self._crud, meter, plugin.source, job)
        if limit is not None:
            meter.counted = None  # the key's own lines count for the day of the jobs (`_job_limit`)
        hook = guard(
            access=plugin.source.name,
            offer=plugin.offer,
            effort=plugin.effort,
            verify=still,
            record=meter.record,
            cause=meter.cause,
            prices=plugin.source.prices,
            billing=plugin.source.billing,
            limit=limit,
        )
        hook.gone, hook.heard = noting(self.names_kept, plugin.source.name, plugin.offer.id, meter)
        binding = BackendBinding(
            backend=plugin.source.name,
            mode="api",
            model=plugin.offer.id,
            effort=plugin.effort,
            title=short(plugin.offer.label),
            revision=1,
            level=plugin.level,
            billing="plan" if plugin.source.billing == "plan" else None,
        )
        return model, unchanged, binding, hook

    def turn_state(self, session: str, request: str) -> UserTurnState:
        """Read the exact turn state without retrying or claiming an unresolved process has stopped.

        Raises:
            HeinzelError: If the journal contains an inconsistent resolution.
        """
        self._owner(session, request, allow_daemon_origin=True)
        repo = self._crud.repository
        turn = interactive_turn_id(request)
        events, running = record_and_running(repo, session, turn)
        starts = [e for e in events if e.kind == "interactive.started" and e.key == turn]
        replies = [e for e in events if e.kind == "message.replied" and e.key == turn]
        resolutions = [e for e in events if e.kind == "interactive.abandoned" and e.key == turn]
        if len(starts) > 1 or len(replies) > 1 or len(resolutions) > 1 or (replies and resolutions):
            msg = "This turn has inconsistent recorded state"
            raise HeinzelError(msg)
        status: Literal["pending", "unresolved", "abandoned", "completed"] = "pending"
        if resolutions:
            event = resolutions[0]
            unstarted = event.data.get("unstarted") is True
            accepted = next(e for e in events if e.kind == "message.accepted" and e.key == f"message-{request}")
            if (
                (unstarted and (starts or event.seq <= accepted.seq or not left_unstarted(accepted, event, _HEADS)))
                or (
                    not unstarted
                    and (len(starts) != 1 or event.seq <= starts[0].seq or starts[0].data.get("message_id") != request)
                )
                or event.data.get("message_id") != request
                or event.data.get("owner") != repo.principal_id
                or event.data.get("origin") not in _ANSWERED
            ):
                msg = "This turn has an invalid resolution record"
                raise HeinzelError(msg)
            status = "abandoned"
        elif replies:
            self._crud.read_message(session, replies[0])
            status = "completed"
        elif starts:
            if starts[0].data.get("message_id") != request:
                msg = "This turn has an invalid start record"
                raise HeinzelError(msg)
            status = "unresolved"
        running = status == "unresolved" and running
        run = run_at_work(repo, session) if status == "pending" else None
        return UserTurnState(
            session_id=session,
            request_id=request,
            status=status,
            running=running,
            tools=len(tools_called(events, turn)),
            goes_on=next_time(events, turn) if status == "unresolved" and not running else None,
            **(where_it_stands(events, turn, self.titles) if running else waits_for(run)),
        )

    def steps(self, session: str, turn: str) -> UserTurnSteps:
        """Every step of one of this conversation's turns, in plain words; only its owner can read them."""
        return steps_of_turn(self._crud.repository, session, turn, self.titles)

    def stop(self, session: str, request: str) -> StoppedTurn:
        """End the turn that answers `request`, wherever it stands and in any process; its answer is what it has said.

        A change that has begun ends first: then the answer follows it, and what it waits for is named.

        Raises:
            HeinzelError: If the caller is not the person who may write here, or the message is nobody's here.
        """
        self.person()
        origin = str(self.current.context().authentication)
        if (early := stopped_early(self._crud, session, request, origin)) is not None:
            return early
        run = is_run(self._crud.repository.control_read(session).events, request)
        self._owner(session, request, allow_chat_origin=True, allow_daemon_origin=run)
        if ask_to_stop(self._crud.repository, session, request, origin):
            answer, finishing = end_now(self._crud, session, request, self.titles)
            return StoppedTurn(
                session_id=session, request_id=request, stopping=True, answer=answer, finishing=finishing
            )
        answer = reply_of(self._crud, session, interactive_turn_id(request))
        return StoppedTurn(session_id=session, request_id=request, stopping=False, answer=answer)

    def abandon(
        self, session: str, request: str, *, expected_status: Literal["pending", "unresolved"] = "unresolved"
    ) -> UserTurnResolution:
        """Record an explicit owner decision to proceed without replaying a stopped uncertain turn.

        Raises:
            HeinzelError: If the turn is active, finished, not owner-bound, or in another state than expected.
        """
        self._owner(session, request, allow_daemon_origin=True)
        repo = self._crud.repository
        turn = interactive_turn_id(request)
        with repo.main_writer(session):
            self._owner(session, request, allow_daemon_origin=True)
            with repo.control_writer(session) as writer:
                events = repo.control_read(session).events
                starts = [e for e in events if e.kind == "interactive.started" and e.key == turn]
                resolutions = [e for e in events if e.kind == "interactive.abandoned" and e.key == turn]
                accepted = next(e for e in events if e.kind == "message.accepted" and e.key == f"message-{request}")
                facts, unstarted = leaving(
                    request, accepted, starts, lambda: self._crud.read_message(session, accepted).status == "expired"
                )
                if expected_status != ("pending" if unstarted else "unresolved"):
                    msg = "The turn state changed; inspect it and confirm again"
                    raise HeinzelError(msg)
                if any(e.kind == "message.replied" and e.key == turn for e in events):
                    msg = "This turn already has a recorded reply"
                    raise HeinzelError(msg)
                if resolutions:
                    if (
                        len(resolutions) != 1
                        or resolutions[0].data.get("message_id") != request
                        or resolutions[0].data.get("owner") != repo.principal_id
                        or resolutions[0].data.get("origin") not in _ANSWERED
                        or resolutions[0].data.get("unstarted", False) != unstarted
                        or resolutions[0].data.get("expired_input", False) != facts.get("expired_input", False)
                        or resolutions[0].seq <= accepted.seq
                        or (not unstarted and resolutions[0].seq <= starts[0].seq)
                    ):
                        msg = "This turn has an invalid resolution record"
                        raise HeinzelError(msg)
                    return UserTurnResolution(session_id=session, request_id=request)
                origin = self.current.context().authentication
                set_aside(writer, request, owner=repo.principal_id, origin=origin, facts=facts)
        return UserTurnResolution(session_id=session, request_id=request)

    def activity(self, session: str, limit: int = 30) -> UserToolActivity:
        """Return only owner-bound host-observed tool activity."""
        return UserToolActivity(
            session_id=session, items=TurnActivityProjection(self._crud).activity(session, limit=limit)
        )

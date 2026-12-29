"""The heinzel module: your Heinzelmännchen, one per contract, which draft by hand or on a schedule (ADR 0051).

What hz is, not a plugin: a Heinzelmännchen is a Markdown contract with YAML frontmatter (ADR 0021) that compiles to a
daemon job. A contract in your own directory, or in your team's state repository, names the capabilities it reads,
the inputs to fetch through them, the agent's limits and where the draft is meant to go. The daemon runs it on its
schedule: inputs are fetched before the agent starts, the agent gets no hz tools, and the draft is saved locally.
Nothing is published automatically; drafts wait for you (`hz heinzel drafts`).

`hz system serve daemon` doesn't re-read declared jobs while it runs, but contracts are read afresh on every tick: the
kernel calls `CompiledJobs`' factory each time the daemon lists its jobs, so an edited contract counts at the next tick.
`wake` is a publish-style operation (`read_only=False`: it spends money and writes a local draft) that declares no
`write` capability.
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._autonomous_schedule",
    "heinzel.modules.heinzel._measure",
    "heinzel.modules.heinzel._playbooks",
    "heinzel.modules.heinzel._results",
    "heinzel.modules.heinzel._session_crud",
    "heinzel.modules.heinzel._turn_ahead",
    "heinzel.modules.heinzel._user_chat",
]

from collections.abc import Mapping
from pathlib import Path
from typing import Annotated, Any

from pydantic import Field, JsonValue
from rich.console import RenderableType

from heinzel import (
    ByArguments,
    CalendarHeinzel,
    CalendarSpeaker,
    Check,
    Config,
    ConfigEditor,
    CurrentUser,
    HeinzelError,
    Homebrew,
    Kernel,
    ManualInstall,
    Module,
    Prompter,
)
from heinzel.kernel import CompiledJobs, PlaybookLet, PlaybookSetup, TeamPromises
from heinzel.modules.heinzel._alert_operations import register_alert_operations
from heinzel.modules.heinzel._artifact_operations import register_artifact_operations
from heinzel.modules.heinzel._autonomous_schedule import AutonomousSchedules
from heinzel.modules.heinzel._between_operations import register_between_operations
from heinzel.modules.heinzel._calendar_heinzel import ChosenCalendarHeinzel
from heinzel.modules.heinzel._calendar_operations import register_calendar_operations
from heinzel.modules.heinzel._change_operations import register_change_operations
from heinzel.modules.heinzel._chat_time_operations import register_chat_time_operations
from heinzel.modules.heinzel._code_send import register_code_operations
from heinzel.modules.heinzel._coming import register_coming_operations
from heinzel.modules.heinzel._command_operations import register_command_operations
from heinzel.modules.heinzel._crew_net_operations import register_crew_net_operations
from heinzel.modules.heinzel._data_operations import register_data_operations
from heinzel.modules.heinzel._done_operations import register_done_operations
from heinzel.modules.heinzel._dream_operations import register_dream_operations, register_dreaming
from heinzel.modules.heinzel._file_operations import register_file_operations
from heinzel.modules.heinzel._goes_by_operations import register_goes_by_operations
from heinzel.modules.heinzel._hands_together import register_together_operation
from heinzel.modules.heinzel._hearing_operations import register_hearing_operations
from heinzel.modules.heinzel._heinzel_delete import HeinzelDeletion, register_deletion
from heinzel.modules.heinzel._inside_operations import register_inside_operations
from heinzel.modules.heinzel._job_model_operations import register_job_model_operations
from heinzel.modules.heinzel._job_operations import register_job_operations
from heinzel.modules.heinzel._job_yes import JobYes
from heinzel.modules.heinzel._last_words import register_last_words
from heinzel.modules.heinzel._made_files import register_made_operations
from heinzel.modules.heinzel._measure import Measurements, Sent
from heinzel.modules.heinzel._message_operations import register_message_operations
from heinzel.modules.heinzel._models import Frontmatter, HeinzelSettings
from heinzel.modules.heinzel._move_operations import register_move_operations
from heinzel.modules.heinzel._native_operations import register_native_operations
from heinzel.modules.heinzel._native_preview import register_native_preview
from heinzel.modules.heinzel._news_operations import register_news_operations
from heinzel.modules.heinzel._note_file_operations import register_note_file_operations
from heinzel.modules.heinzel._note_operations import register_note_changes, register_note_operations
from heinzel.modules.heinzel._okf_operations import register_bundle_operations
from heinzel.modules.heinzel._outside_operations import register_outside_operations
from heinzel.modules.heinzel._own_operations import register_own_operations
from heinzel.modules.heinzel._picture_operations import register_picture_operations
from heinzel.modules.heinzel._place_operations import register_place_operations
from heinzel.modules.heinzel._playbooks import Discovery, PlaybookList
from heinzel.modules.heinzel._point_list import register_point_operations
from heinzel.modules.heinzel._profile_operations import register_profile_operations
from heinzel.modules.heinzel._promises import ContractPromises
from heinzel.modules.heinzel._results import (
    CheckReport,
    CompiledContract,
    ContractGraph,
    ContractSummary,
    DraftList,
    HeinzelList,
    HeinzelState,
    HeinzelSummary,
    NewContract,
    PruneReport,
    RunResult,
)
from heinzel.modules.heinzel._rule_operations import register_rule_operations
from heinzel.modules.heinzel._rule_tasks import HeinzelTriggerTasks
from heinzel.modules.heinzel._search_operations import register_search_operations
from heinzel.modules.heinzel._sense_operations import register_sense_operations
from heinzel.modules.heinzel._service import HeinzelService
from heinzel.modules.heinzel._session_crud import SessionCrud
from heinzel.modules.heinzel._session_operations import register_session_operations
from heinzel.modules.heinzel._skill_operations import register_skill_operations
from heinzel.modules.heinzel._skill_shared import SharedSkills
from heinzel.modules.heinzel._takeover_operations import register_takeover_operations
from heinzel.modules.heinzel._talk_operations import register_talk_operations
from heinzel.modules.heinzel._thing_operations import register_folder_operations, register_thing_operations
from heinzel.modules.heinzel._todo_operations import register_todo_operations
from heinzel.modules.heinzel._topic_operations import register_topic_operations
from heinzel.modules.heinzel._turn_ahead import is_in_the_app, load_ahead
from heinzel.modules.heinzel._turns_operations import register_turns_operations
from heinzel.modules.heinzel._user_chat import UserChatService
from heinzel.spec._run_changes import RunYes
from heinzel.spec._skill_declarations import SkillFolders
from heinzel.spec._trigger_tasks import TriggerTasks


def render_check(report: CheckReport) -> RenderableType:
    """Every diagnostic as `file:line  CODE  field  message`, then a summary line."""
    from heinzel.modules.heinzel._render import render_check  # noqa: PLC0415 - CLI presentation is loaded only when rendered

    return render_check(report)


def render_discovery(result: Discovery) -> RenderableType:
    """The candidates for each asset type, and hints that couldn't run."""
    from heinzel.modules.heinzel._render import render_discovery  # noqa: PLC0415 - CLI presentation is loaded only when rendered

    return render_discovery(result)


def render_drafts(result: DraftList) -> RenderableType:
    """The drafts newest first with their paths, or the newest draft's text; where they would be when there are none."""
    from heinzel.modules.heinzel._render import render_drafts  # noqa: PLC0415 - CLI presentation is loaded only when rendered

    return render_drafts(result)


def render_graph(graph: ContractGraph) -> RenderableType:
    """Each contract with what it maintains and reads, then cycles and unmaintained inputs; or only the flowchart."""
    from heinzel.modules.heinzel._render import render_graph  # noqa: PLC0415 - CLI presentation is loaded only when rendered

    return render_graph(graph)


def render_list(listing: HeinzelList) -> RenderableType:
    """One row per Heinzelmännchen: its contract, owner, state, and its last and next run."""
    from heinzel.modules.heinzel._render import render_list  # noqa: PLC0415 - CLI presentation is loaded only when rendered

    return render_list(listing)


def render_new(result: NewContract) -> RenderableType:
    """Where the starter was written, and what to do with it."""
    from heinzel.modules.heinzel._render import render_new  # noqa: PLC0415 - CLI presentation is loaded only when rendered

    return render_new(result)


def render_playbooks(result: PlaybookList) -> RenderableType:
    """Each playbook: its asset types with their hints, its templates and its recommended settings."""
    from heinzel.modules.heinzel._render import render_playbooks  # noqa: PLC0415 - CLI presentation is loaded only when rendered

    return render_playbooks(result)


def render_prune(report: PruneReport) -> RenderableType:
    """What was deleted, or would be in a dry run, with the cutoff; that nothing is when drafts are kept forever."""
    from heinzel.modules.heinzel._render import render_prune  # noqa: PLC0415 - CLI presentation is loaded only when rendered

    return render_prune(report)


def render_run(result: RunResult) -> RenderableType:
    """A dry run's packet as the agent would get it, or where the draft was saved."""
    from heinzel.modules.heinzel._render import render_run  # noqa: PLC0415 - CLI presentation is loaded only when rendered

    return render_run(result)


def render_sent(result: Sent) -> RenderableType:
    """How much of the draft changed before it was sent, and where that was recorded."""
    from heinzel.modules.heinzel._render import render_sent  # noqa: PLC0415 - CLI presentation is loaded only when rendered

    return render_sent(result)


def render_show(contract: CompiledContract) -> RenderableType:
    """The compiled view: schedule, requirements with their adapters, inputs, outputs, publishes and limits."""
    from heinzel.modules.heinzel._render import render_show  # noqa: PLC0415 - CLI presentation is loaded only when rendered

    return render_show(contract)


module = Module(
    "heinzel",
    "Your Heinzelmännchen: durable Heinzels that draft your team's recurring work for your approval.",
)
module.settings(HeinzelSettings)
module.service(HeinzelService, HeinzelService.for_user)
module.prerequisite(
    "rg",
    title="ripgrep",
    purpose="Finds words in many shared files faster; without it hz looks itself and finds the same.",
    when="feature",
    macos=Homebrew("ripgrep"),
    linux=ManualInstall(
        "Install ripgrep with your distribution's package manager, e.g. `sudo apt install ripgrep`.",
        "https://github.com/BurntSushi/ripgrep#installation",
    ),
)


@module.options("heinzel.schedule_team")
def _team_contracts(service: HeinzelService) -> list[str]:
    """Your team's contracts by name, for Settings to offer to run on their schedule."""
    return [contract.name for contract in service.contracts() if contract.namespace == "team"]


def _compiled(service: HeinzelService, sessions: SessionCrud, schedules: AutonomousSchedules) -> CompiledJobs:
    return service.compiled(sessions=sessions, schedules=schedules)


module.service(CompiledJobs, _compiled)
module.service(TeamPromises, ContractPromises)
module.service(CalendarHeinzel, ChosenCalendarHeinzel)
module.service(RunYes, JobYes)
module.service(SkillFolders, SharedSkills)
module.service(TriggerTasks, HeinzelTriggerTasks)
register_session_operations(module)
register_news_operations(module)
register_data_operations(module)
register_job_operations(module)
register_change_operations(module)
register_calendar_operations(module)
register_file_operations(module)
register_together_operation(module)
register_own_operations(module)
register_rule_operations(module)
register_coming_operations(module)
register_alert_operations(module)
register_artifact_operations(module)
register_native_operations(module)
register_native_preview(module)
register_todo_operations(module)
register_talk_operations(module)
register_job_model_operations(module)
register_thing_operations(module)
register_hearing_operations(module)
register_picture_operations(module)
register_message_operations(module)
register_outside_operations(module)
register_takeover_operations(module)
register_topic_operations(module)
register_crew_net_operations(module)
register_inside_operations(module)
register_chat_time_operations(module)
register_note_operations(module)
register_note_changes(module)
register_note_file_operations(module)
register_profile_operations(module)
register_bundle_operations(module)
register_skill_operations(module)
register_deletion(module)
register_folder_operations(module)
register_command_operations(module)
register_code_operations(module)
register_sense_operations(module)
register_made_operations(module)
register_point_operations(module)
register_done_operations(module)
register_place_operations(module)
register_search_operations(module)
register_between_operations(module)
register_move_operations(module)
register_dream_operations(module)
register_dreaming()
register_turns_operations(module)
register_last_words(module)
register_goes_by_operations(module)


@module.operation(name="calendar-heinzel-choose", private=True, read_only=False, heads={"cli", "web"}, agents="never")
def calendar_heinzel_choose(
    choice: CalendarHeinzel,
    session_id: Annotated[
        str | None,
        Field(
            pattern=r"^hz-[0-9A-HJKMNP-TV-Z]{26}$",
            description="The personal Heinzel that keeps your calendar; none returns to the first one created.",
        ),
    ] = None,
) -> CalendarSpeaker | None:
    """Choose which personal Heinzel speaks for your calendar: countdown, push and menu bar head.

    Raises:
        HeinzelError: If the choice is not a Heinzel that can speak.
    """
    if not isinstance(choice, ChosenCalendarHeinzel):
        msg = "The calendar Heinzel can't be chosen here."
        raise HeinzelError(msg)
    return choice.choose(session_id)


Name = Annotated[
    str,
    Field(description="The contract's name, or `<namespace>:<name>` (`team:` or `me:`) when both have it."),
]


def _check_exit_code(report: CheckReport) -> int:
    return 1 if report.errors else 0


def _prune_exit_code(report: PruneReport) -> int:
    return 1 if report.problems else 0


# Your contracts, your systems' readiness and your drafts' times: the CLI, MCP and the web app behind its token get it,
# never the unauthenticated REST head; the HTTP API of this module exists only for the UI (ADR 0051).
@module.operation(render=render_list, heads={"cli", "mcp", "web"}, audience="everyday", contained=True)
def list_(
    service: HeinzelService,
    kernel: Kernel,
    state: Annotated[
        HeinzelState | None,
        Field(description="Only Heinzelmännchen in this state: scheduled, manual, blocked, broken."),
    ] = None,
    contract: Annotated[
        str | None,
        Field(description="Only contracts whose name or `<namespace>:<name>` contains this, e.g. `team:` or `weekly`."),
    ] = None,
    artifact: Annotated[
        str | None,
        Field(description="Only those that maintain or read this artifact, e.g. `contract:team/weekly-report#report`."),
    ] = None,
) -> HeinzelList:
    """List your Heinzelmännchen, one per contract: owner, schedule, state, last and next run."""
    if is_in_the_app(kernel.resolve(CurrentUser)):  # the page asks this for its sidebar as a person opens it
        load_ahead(kernel.resolve(UserChatService))
    return service.listing(state=state, contract=contract, artifact=artifact)


def _into_team(arguments: Mapping[str, Any]) -> bool:
    """Whether `new` writes into the team repository: publishing, so an agent's call waits for the person."""
    return bool(arguments.get("team"))


# A contract written through a web page could reach a local REST server; the CLI and MCP get it, like `run`. Neither
# the starter nor a template has an active schedule (templates with one are refused), so nothing written here runs on
# the daemon by itself.
@module.operation(
    read_only=False,
    render=render_new,
    heads={"cli", "mcp"},
    audience="everyday",
    agents=ByArguments("direct", "approve", _into_team, "when it writes into the team repository"),
)
def new(
    service: HeinzelService,
    name: Annotated[
        str, Field(description="The contract's name: lowercase words joined by dashes, e.g. weekly-digest.")
    ],
    team: Annotated[
        bool, Field(description="Write it into the team repository's workflows/ instead of your own directory.")
    ] = False,
    template: Annotated[
        str | None,
        Field(
            description="Start from a playbook's template contract, `<module>:<name>` (`hz heinzel playbooks` lists "
            "them), instead of the blank starter."
        ),
    ] = None,
    asset: Annotated[
        list[str] | None,
        Field(
            description="Fill a template's artifact placeholder as type=reference, e.g. weekly-report=doc-123 "
            "(`hz heinzel discover` finds candidates); repeat for each."
        ),
    ] = None,
) -> NewContract:
    """Write a starter contract into your contracts folder, or the template of a playbook."""
    return service.new(name, team=team, template=template, assets=_assets(asset or []))


def _assets(pairs: list[str]) -> dict[str, str]:
    """`type=reference` pairs as a mapping.

    Raises:
        HeinzelError: If a pair has no `=`.
    """
    found: dict[str, str] = {}
    for pair in pairs:
        key, sep, value = (part.strip() for part in pair.partition("="))
        if not sep or not key or not value:
            msg = f"--asset {pair!r} must read type=reference, e.g. weekly-report=doc-123"
            raise HeinzelError(msg)
        if key in found:
            msg = f"--asset {key} is given twice; give each artifact type once"
            raise HeinzelError(msg)
        found[key] = value
    return found


@module.operation(render=render_playbooks, heads={"cli", "mcp", "web"})
def playbooks(service: HeinzelService) -> PlaybookList:
    """List the playbooks plugins contribute: artifact types, template contracts and recommended settings."""
    return service.playbooks()


# Hints read your systems; like `drafts`, the CLI, MCP and the web head (behind its session token) get it, not a web
# page that can reach a local REST server.
@module.operation(render=render_discovery, heads={"cli", "mcp", "web"})
def discover(
    service: HeinzelService,
    playbook: Annotated[
        str | None, Field(description="Only this module's playbook; every playbook's if omitted.")
    ] = None,
) -> Discovery:
    """Find candidates for each playbook's artifact types through your bound capabilities; reads only."""
    return service.discover(playbook)


class _PlaybookSetup(PlaybookSetup):
    """Walks through a playbook for its module's setup step (ADR 0037)."""

    def __init__(self, service: HeinzelService) -> None:
        self._service = service

    def run(self, playbook: PlaybookLet, prompter: Prompter, editor: ConfigEditor) -> None:
        """Propose the playbook's settings, its artifacts and its templates; apply only what is accepted."""
        self._service.setup(playbook, prompter, editor)


module.service(PlaybookSetup, _PlaybookSetup)


@module.operation(render=render_show, heads={"cli", "mcp", "web"}, audience="everyday", contained=True)
def show(service: HeinzelService, name: Name) -> CompiledContract:
    """Show a contract as the daemon runs it: schedule, requirements, adapters, readiness, next steps."""
    return service.show(name)


# Drafts hold data fetched from your systems; a web page can reach a local REST server, so the CLI and MCP list them.
# ADR 0051 moves this to a top-level `hz drafts` module; that waits for a home for `HeinzelService`'s type outside this
# module, since top-level modules don't import each other.
@module.operation(render=render_drafts, heads={"cli", "mcp"}, audience="everyday", contained=True)
def drafts(
    service: HeinzelService,
    name: Annotated[str | None, Field(description="Only this contract's drafts; every contract's if omitted.")] = None,
    latest: Annotated[bool, Field(description="Print the newest draft instead of the list.")] = False,
) -> DraftList:
    """List the drafts runs saved locally, newest first, with their paths and records, or show the newest."""
    return service.drafts(name, latest=latest)


# It reads a file you name and writes a small record next to the draft; like `drafts`, only the CLI and MCP get it.
@module.operation(read_only=False, render=render_sent, heads={"cli", "mcp"}, agents="approve")
def sent(  # noqa: PLR0913, PLR0917 - one option per place the approved text can be, and the draft
    service: HeinzelService,
    name: Name,
    file: Annotated[
        Path | None, Field(description="What you finally sent, saved as a text or Markdown file; or give --ref.")
    ] = None,
    ref: Annotated[
        str | None,
        Field(description="The document the approved version lives in, read through the documents capability."),
    ] = None,
    draft: Annotated[
        Path | None, Field(description="The draft it was edited from; the contract's newest draft if omitted.")
    ] = None,
    edit_minutes: Annotated[
        float | None, Field(ge=0, description="Your own estimate of the minutes you spent editing; optional.")
    ] = None,
) -> Sent:
    """Record how much of a draft you changed before sending it; `hz heinzel show` reports it."""
    return service.sent(name, file, ref=ref, draft=draft, edit_minutes=edit_minutes)


@module.operation(render=render_graph, heads={"cli", "mcp", "web"})
def graph(
    service: HeinzelService,
    mermaid: Annotated[
        bool, Field(description="Print only the Mermaid flowchart, to paste into a document or a pull request.")
    ] = False,
) -> ContractGraph:
    """Show the workflow your contracts make: what each maintains and reads, cycles, unmaintained inputs."""
    return service.graph().model_copy(update={"mermaid_only": mermaid})


@module.operation(render=render_check, exit_code=_check_exit_code, heads={"cli", "mcp", "web"})
def check(
    service: HeinzelService,
    path: Annotated[
        Path | None,
        Field(description="A contract file, or a directory searched for *.prose.md; every contract found if none."),
    ] = None,
) -> CheckReport:
    """Check contracts and list every problem with file and line; exits with 1 on errors, so CI can gate."""
    return service.check(path)


# A render spends money; REST is reachable from a browser, so only the CLI and MCP get it.
@module.operation(
    read_only=False,
    render=render_run,
    heads={"cli", "mcp"},
    audience="everyday",
    agents="approve",
)
def wake(
    service: HeinzelService,
    name: Name,
    dry_run: Annotated[bool, Field(description="Only fetch the inputs and show the packet; run no agent.")] = False,
) -> RunResult:
    """Wake a Heinzelmännchen now: fetch its inputs, run the agent, save the draft; nothing is published."""
    return service.run(name, dry_run=dry_run)


# Pruning deletes local files, and a dry run lists drafts by name; a web page can reach a local REST server, so the
# CLI and MCP get it, like `drafts`.
@module.operation(
    read_only=False,
    render=render_prune,
    exit_code=_prune_exit_code,
    heads={"cli", "mcp"},
    agents="approve",
)
def prune(
    service: HeinzelService,
    dry_run: Annotated[bool, Field(description="Only list what would be deleted; delete nothing.")] = False,
) -> PruneReport:
    """Delete drafts and records older than `[heinzel] retention_days` (default 90); receipts are kept."""
    return service.prune(dry_run=dry_run)


# Housekeeping is an ordinary job, so the daemon's tick runs it with a receipt and `hz system daemon jobs` shows it.
@module.job(schedule="@daily", name="prune", timeout="5m")
def prune_expired(service: HeinzelService) -> JsonValue:
    """Delete drafts and records older than `[heinzel] retention_days`; the receipt counts them.

    Raises:
        HeinzelError: If something couldn't be pruned, after pruning the rest, so the daemon reports the job as failed.
    """
    report = service.prune()
    counts = report.model_dump(mode="json", include={"retention_days", "cutoff", "drafts", "records", "bytes"})
    if report.problems:
        msg = f"pruned {report.drafts} draft(s) and {report.records} record(s), but: {'; '.join(report.problems)}"
        raise HeinzelError(msg)
    return counts


@module.health
def health(service: HeinzelService, deletions: HeinzelDeletion) -> list[Check]:
    """Contracts with errors, scheduled contracts no adapter serves, and unfinished deletions."""
    return [*service.health(), *deletions.health()]


__all__ = [
    "CheckReport",
    "CompiledContract",
    "Config",
    "ContractGraph",
    "ContractPromises",
    "ContractSummary",
    "Discovery",
    "DraftList",
    "Frontmatter",
    "HeinzelList",
    "HeinzelService",
    "HeinzelSettings",
    "HeinzelSummary",
    "Measurements",
    "NewContract",
    "PlaybookList",
    "PruneReport",
    "RunResult",
    "Sent",
    "module",
]

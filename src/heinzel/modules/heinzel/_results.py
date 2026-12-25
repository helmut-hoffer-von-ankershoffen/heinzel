"""What the workflow module's operations return: diagnostics, listings, compiled contracts, packets and drafts."""

__lazy_modules__ = [
    "heinzel.modules.heinzel._measure",
]

from datetime import datetime
from pathlib import Path
from typing import Literal

from pydantic import Field, JsonValue

from heinzel import AgentResult
from heinzel.modules.heinzel._measure import Measurements
from heinzel.spec._model import BaseModel

Severity = Literal["error", "warning"]
Namespace = Literal["me", "team", "path"]


class Diagnostic(BaseModel):
    """A problem in a contract file, with where it is and what to do."""

    file: Path = Field(description="The contract file.")
    line: int = Field(description="Line in the file, from 1.")
    code: str = Field(description="Stable code, `HZC…` (ADR 0021).")
    severity: Severity = Field(description="`error` (the contract isn't compiled) or `warning`.")
    field: str = Field(description="The frontmatter key path or body section concerned.")
    message: str = Field(description="What is wrong.")
    hint: str = Field(default="", description="What to do about it.")

    def __str__(self) -> str:
        """The diagnostic as compilers print it: `file:line  CODE  field  message`."""
        text = f"{self.file}:{self.line}  {self.code}  {self.field}  {self.message}"
        return f"{text}\n  hint: {self.hint}" if self.hint else text


class Directory(BaseModel):
    """A directory contracts are read from."""

    namespace: Namespace = Field(description="`me` (your workflows directory) or `team` (the team repository's).")
    path: Path = Field(description="The directory.")
    exists: bool = Field(description="Whether it exists; `hz heinzel new` creates it.")


class Step(BaseModel):
    """Something to do next: a command that works, and why."""

    command: str = Field(description="The command line to run.")
    why: str = Field(description="What it does for you.")


class ContractSummary(BaseModel):
    """One contract in `hz heinzel list`."""

    name: str = Field(description="The contract's name.")
    namespace: Namespace = Field(description="Where it was found: `me` (your directory) or `team`.")
    title: str | None = Field(description="Its display name; none if it doesn't parse.")
    file: Path = Field(description="The contract file.")
    schedule: str | None = Field(description="Its cron expression; none if it runs only by hand.")
    scheduled: bool = Field(description="Whether your daemon runs it on its schedule.")
    valid: bool = Field(description="Whether it has no errors, so it is compiled.")
    errors: int = Field(description="How many errors it has.")
    warnings: int = Field(description="How many warnings it has.")


HeinzelState = Literal["scheduled", "manual", "blocked", "broken"]
"""How a Heinzelmännchen stands: its daemon runs it, it runs when woken, a capability it reads isn't served, or its
contract has errors."""


class HeinzelSummary(ContractSummary):
    """One Heinzelmännchen in `hz heinzel list`: a contract you have, with its state and its runs."""

    state: HeinzelState = Field(
        description="`scheduled` (your daemon runs it), `manual` (it runs when you wake it), `blocked` (a capability "
        "it reads isn't served) or `broken` (its contract has errors)."
    )
    unmet: list[str] = Field(description="Requirements no bound adapter serves; why it is blocked.")
    last_run: datetime | None = Field(description="When its newest draft was rendered; none if it never ran.")
    next_run: datetime | None = Field(
        description="When your daemon runs it next, in local time; none unless scheduled, or while quarantined."
    )
    quarantine: str | None = Field(
        default=None, description="Since when and why your daemon no longer runs it after repeated failures."
    )
    drafts: int = Field(description="How many drafts it has kept.")


class HeinzelList(BaseModel):
    """`hz heinzel list`: the directories searched and one Heinzelmännchen per contract found in them."""

    directories: list[Directory] = Field(description="Where contracts are read from, team first.")
    heinzelmaennchen: list[HeinzelSummary] = Field(description="Every Heinzelmännchen the filters keep, team first.")
    filtered: bool = Field(default=False, description="Whether a filter left some out.")
    next: list[Step] = Field(description="What to do next, as commands.")


class NewContract(BaseModel):
    """`hz heinzel new`: the starter contract written, and what to do with it."""

    file: Path = Field(description="The contract file written.")
    namespace: Namespace = Field(description="Where it was written: `me` or `team`.")
    name: str = Field(description="The contract's name.")
    template: str | None = Field(default=None, description="The template it was written from, `<module>:<name>`.")
    unfilled: list[str] = Field(
        default_factory=list, description="Asset types whose `{{asset:<type>}}` placeholders are left to fill in."
    )
    next: list[Step] = Field(description="What to do next, as commands.")


class Draft(BaseModel):
    """A draft a render saved locally."""

    contract: str = Field(description="The qualified contract, `<namespace>:<name>`.")
    created: datetime = Field(description="When the render fetched its inputs (from the file name).")
    draft: Path = Field(description="The draft file.")
    record: Path | None = Field(description="Its record: packet, input hashes and the agent's report; none if lost.")
    bytes: int = Field(description="The draft's size.")


class PruneReport(BaseModel):
    """`hz heinzel prune`: the drafts and records past `[heinzel] retention_days`, deleted unless a dry run."""

    dry_run: bool = Field(description="Whether only what would be deleted was listed.")
    retention_days: int = Field(description="Days drafts and records are kept; 0 keeps them forever.")
    cutoff: datetime | None = Field(description="Files rendered before this expire; none when kept forever.")
    directory: Path = Field(description="Where drafts are saved; nothing outside it is touched.")
    files: list[Path] = Field(description="The expired files, oldest first: deleted, or to delete in a dry run.")
    drafts: int = Field(description="How many of them are drafts.")
    records: int = Field(description="How many of them are `.record.json` files.")
    bytes: int = Field(description="Their total size.")
    problems: list[str] = Field(
        default_factory=list, description="Directories and files that couldn't be read or deleted; the rest were."
    )
    next: list[Step] = Field(description="What to do next, as commands.")


class DraftList(BaseModel):
    """`hz heinzel drafts`: the drafts saved so far, newest first."""

    directory: Path = Field(description="Where drafts are saved, one directory per contract.")
    drafts: list[Draft] = Field(description="The drafts, newest first.")
    latest: str | None = Field(default=None, description="The newest draft's text, when asked for.")
    next: list[Step] = Field(description="What to do next, as commands.")


class RequirementStatus(BaseModel):
    """A capability a contract requires, and whether configuration serves it."""

    requirement: str = Field(description="As required, e.g. `tracker:read`.")
    adapter: str | None = Field(description="The bound adapter that serves it; none if none can.")
    problem: str | None = Field(description="Why it is unmet; none when met.")
    fix: str | None = Field(default=None, description="What to do when unmet.")


class PublishStatus(BaseModel):
    """A publish operation a contract names, and whether an installed module provides it."""

    action: str = Field(description="The operation, `<module>.<operation>`.")
    output: str = Field(description="The output it would publish.")
    provided: bool = Field(description="Whether an enabled module provides it as a publish operation.")
    note: str = Field(description="What happens: `hz heinzel drafts` shows the drafts; nothing is published.")


class CompiledContract(BaseModel):
    """`hz heinzel show`: a contract as the daemon runs it."""

    name: str = Field(description="The contract's name.")
    namespace: Namespace = Field(description="Where it was found: `me` or `team`.")
    file: Path = Field(description="The contract file.")
    title: str | None = Field(description="Its display name.")
    description: str | None = Field(description="What it keeps true, and for whom.")
    job: str | None = Field(description="Its daemon job, `workflow:<namespace>-<name>`; none when not scheduled.")
    schedule: str | None = Field(description="Its cron expression in local time.")
    scheduled: bool = Field(description="Whether your daemon runs it on its schedule.")
    why_not_scheduled: str | None = Field(description="Why your daemon doesn't run it, when it doesn't.")
    requirements: list[RequirementStatus] = Field(description="Capabilities it reads, with the adapters bound.")
    unmet: list[str] = Field(description="Requirements no bound adapter serves; a run fails until they are met.")
    inputs: dict[str, str] = Field(description="Its inputs, by name: the read method it calls.")
    outputs: dict[str, str] = Field(description="Its outputs, by name: their format.")
    publishes: list[PublishStatus] = Field(description="Where its draft is meant to go; never published by itself.")
    tools: list[str] = Field(description="Read-only tools the agent may use; empty: the runner's default.")
    timeout_seconds: float | None = Field(description="How long the agent session may take.")
    max_usd: float | None = Field(description="Most a manual run may cost: the lower of your cap and the contract's.")
    diagnostics: list[Diagnostic] = Field(description="Its errors and warnings.")
    sha256: str = Field(description="SHA-256 of the file; `[heinzel] schedule_team` can pin it.")
    approve: str | None = Field(
        description="For team contracts: the `schedule_team` entry that runs exactly this content on your daemon."
    )
    drafts: Path = Field(description="Where its drafts are saved.")
    draft_count: int = Field(description="How many drafts it has so far.")
    ready: bool = Field(description="Whether a run can start: no errors and every requirement served.")
    measurements: Measurements | None = Field(
        default=None,
        description="Its success test: how long drafting took, and how much was changed before sending "
        "(`hz heinzel sent`); none without drafts.",
    )
    next: list[Step] = Field(description="What to do next, as commands: fixes while not ready, then how to run it.")


class CheckReport(BaseModel):
    """`hz heinzel check`: every contract checked and every problem found."""

    files: list[Path] = Field(description="The contract files checked.")
    diagnostics: list[Diagnostic] = Field(description="Every error and warning, by file and line.")
    searched: list[Directory] = Field(
        default_factory=list[Directory], description="The directories searched, when no path was given."
    )

    @property
    def errors(self) -> int:
        """How many errors were found."""
        return sum(d.severity == "error" for d in self.diagnostics)


class GraphNode(BaseModel):
    """A contract, an output it maintains (an asset), or a capability read it takes as input (a source)."""

    id: str = Field(
        description="`<namespace>:<name>` for a contract, `contract:<namespace>/<name>#<output>` for an asset, the "
        "read method and its arguments for a source."
    )
    kind: Literal["contract", "asset", "source"] = Field(description="What it is.")
    maintained: bool = Field(
        default=True, description="For an asset: whether a contract maintains it; false for an input nobody does."
    )


class GraphEdge(BaseModel):
    """A contract maintaining an asset, or a contract reading an asset or a source as one of its inputs."""

    source: str = Field(description="The id it starts at: a contract that maintains, or what is read.")
    target: str = Field(description="The id it ends at: the asset maintained, or the contract that reads.")
    kind: Literal["maintains", "reads"] = Field(description="`maintains` or `reads`.")
    input: str | None = Field(default=None, description="For `reads`: the reading contract's input name.")


class Unmaintained(BaseModel):
    """An input that reads a contract's output no contract maintains."""

    contract: str = Field(description="The contract with the input, `<namespace>:<name>`.")
    input: str = Field(description="The input's name.")
    asset: str = Field(description="What it reads, `contract:<namespace>/<name>#<output>`.")
    why: str = Field(description="No such contract, or it has no such output.")


class ContractGraph(BaseModel):
    """`hz heinzel graph`: contracts linked by what they read and maintain; the workflow nobody writes down."""

    nodes: list[GraphNode] = Field(description="Contracts, assets and sources.")
    edges: list[GraphEdge] = Field(description="Who maintains what, and who reads what.")
    cycles: list[list[str]] = Field(
        description="Contracts that depend on themselves, alone or through others, by cycle; they don't run."
    )
    unmaintained: list[Unmaintained] = Field(description="Inputs that read an output no contract maintains.")
    mermaid: str = Field(description="The graph as a Mermaid flowchart, for documents and pull requests.")
    next: list[Step] = Field(description="What to do next, as commands.")
    mermaid_only: bool = Field(default=False, exclude=True, description="Print only the flowchart in a terminal.")


class FetchedInput(BaseModel):
    """One input as the agent receives it."""

    read: str = Field(description="The read method that fetched it.")
    arguments: dict[str, JsonValue] = Field(description="The arguments it was called with.")
    data: JsonValue = Field(description="What it returned, as JSON.")
    sha256: str = Field(description="SHA-256 of the data's canonical JSON.")
    missing: list[str] = Field(
        default_factory=list[str],
        description="Each account or connector whose part could not be read, and why, while the others' came.",
    )


class Packet(BaseModel):
    """What an agent session gets: the contract as its instructions, the inputs as data, and its limits."""

    contract: str = Field(description="The qualified contract, `<namespace>:<name>`.")
    as_of: datetime = Field(description="When the inputs were fetched; time windows end here.")
    instructions: str = Field(description="The contract's body, the agent's system prompt.")
    prompt: str = Field(description="The task and the inputs, framed as untrusted data.")
    inputs: dict[str, FetchedInput] = Field(description="The inputs, by name.")
    output: str = Field(description="The output to draft.")
    format: Literal["markdown", "json"] = Field(description="Its format.")
    tools: list[str] = Field(description="Read-only tools the agent may use; empty: the runner's default.")
    timeout_seconds: float = Field(description="How long the session may take.")
    max_usd: float | None = Field(description="Most it may cost.")


class Rendered(BaseModel):
    """A finished render: where the draft is, what produced it and what it cost."""

    contract: str = Field(description="The qualified contract, `<namespace>:<name>`.")
    as_of: datetime = Field(description="When the inputs were fetched.")
    draft: Path = Field(description="The draft, saved locally.")
    record: Path = Field(description="The JSON record next to it: packet, input hashes and the agent's report.")
    sha256: str = Field(description="SHA-256 of the draft.")
    inputs: dict[str, str] = Field(description="SHA-256 of each input's data, by name.")
    agent: AgentResult = Field(description="What the agent session reported.")
    seconds: float | None = Field(
        default=None, description="Wall-clock seconds from fetching the inputs to saving the draft: drafting time."
    )
    awaiting: list[str] = Field(description="Publish operations the draft is meant for; nothing was published.")


class RunResult(BaseModel):
    """`hz heinzel wake`: the packet of a dry run, or the finished render."""

    dry_run: bool = Field(description="Whether only the packet was built and no agent ran.")
    packet: Packet | None = Field(default=None, description="The packet, in a dry run.")
    rendered: Rendered | None = Field(default=None, description="The render, when the agent ran.")
    note: str = Field(default="", description="What to know about the result, e.g. that a manual run has no receipt.")

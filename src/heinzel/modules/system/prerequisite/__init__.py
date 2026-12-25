"""Prerequisites modules declare, inspected locally and installed only through explicit setup flows (ADR 0112)."""

__lazy_modules__ = [
    "heinzel.modules.system.prerequisite._service",
]

from typing import Annotated

from pydantic import Field
from rich.console import RenderableType

from heinzel import (
    Check,
    HeinzelError,
    Kernel,
    Module,
    PrerequisiteCheck,
    PrerequisiteContext,
    PrerequisiteDefinition,
    PrerequisiteReport,
    PrerequisiteService,
    Progress,
    Status,
)
from heinzel.kernel import PREREQUISITE_READY
from heinzel.modules.system.prerequisite._service import ToolPrerequisites

module = Module("prerequisite", "Inspect and prepare the external tools modules need.", essential=True)


def _service(kernel: Kernel, progress: Progress) -> PrerequisiteService:
    return ToolPrerequisites(kernel, progress)


module.service(PrerequisiteService, _service)

Owner = Annotated[
    str | None, Field(description="Qualified module that declares the tool; every enabled module if left out.")
]
Context = Annotated[
    PrerequisiteContext,
    Field(description="`install`: the standard app; `setup`: also what setup needs; `feature`: also named features."),
]


def _exit_code(report: PrerequisiteReport) -> int:
    return 0 if report.ready else 1


def _fix(item: PrerequisiteCheck) -> str:
    """What the person does next: the command that installs it, or the owner's instructions."""
    if item.automatic:
        return f"hz system prerequisite install --owner {item.requirement.module} --confirm"
    if item.requirement.requires_apple_developer_tools:
        return f"hz system prerequisite check --owner {item.requirement.module}"
    return item.detail


def _cause(item: PrerequisiteCheck) -> str:
    """What is wrong with the tool, for a person who may not know it."""
    title = item.requirement.title
    if item.status == "missing":
        return f"A program is missing on this computer: {title}"
    if item.status == "incompatible":
        return f"A program on this computer is too old: {title}"
    return f"Heinzel can't tell whether a program works: {title}"


def render_list(definitions: list[PrerequisiteDefinition]) -> RenderableType:
    """Render declared tools when the CLI needs to present them."""
    from heinzel.modules.system.prerequisite._render import render_list  # noqa: PLC0415 - CLI presentation is loaded only when rendered

    return render_list(definitions)


def render_report(report: PrerequisiteReport) -> RenderableType:
    """Render a prerequisite report when the CLI presents its results."""
    from heinzel.modules.system.prerequisite._render import render_report  # noqa: PLC0415 - CLI presentation is loaded only when rendered

    return render_report(report)


@module.operation(name="list", render=render_list)
def list_(manager: PrerequisiteService, owner: Owner = None) -> list[PrerequisiteDefinition]:
    """List the external tools modules declare and how each is installed, without checking this machine."""
    return manager.definitions(owner)


@module.operation(exit_code=_exit_code, private=True, render=render_report)
def check(manager: PrerequisiteService, owner: Owner = None, context: Context = "setup") -> PrerequisiteReport:
    """Check locally whether the declared tools are usable, without installing anything or signing in."""
    return manager.check(owner, context=context)


# Installing programs is a decision of the person at this machine, never of a web page or a tool call.
@module.operation(read_only=False, private=True, heads={"cli"}, exit_code=_exit_code, render=render_report)
def install(
    manager: PrerequisiteService,
    owner: Owner = None,
    context: Context = "setup",
    confirm: Annotated[
        bool, Field(description="Agree to install the missing tools that Homebrew can install.")
    ] = False,
) -> PrerequisiteReport:
    """Install missing tools with Homebrew on macOS, or show what to do by hand; nothing is signed in.

    Raises:
        HeinzelError: If `confirm` is not given.
    """
    if not confirm:
        msg = "Check what is missing with `hz system prerequisite check`, then run this again with --confirm."
        raise HeinzelError(msg)
    return manager.install(owner, context=context)


@module.health
def prerequisites(manager: PrerequisiteService) -> list[Check]:
    """Find external tools without starting them; Apple launchers remain unverified until an explicit check."""
    return [
        Check(
            name=f"{item.requirement.module}: {item.requirement.name}",
            status=Status.UP if item.status in PREREQUISITE_READY else Status.DEGRADED,
            detail=f"{item.requirement.title}: {item.path}"
            if item.status in PREREQUISITE_READY and item.path
            else item.detail,
            fix="" if item.status in PREREQUISITE_READY else _fix(item),
            cause=None if item.status in PREREQUISITE_READY else _cause(item),
        )
        for item in manager.check(probe=False).checks
        if item.status != "skipped"
    ]

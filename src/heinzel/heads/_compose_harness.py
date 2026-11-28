"""The `hz system serve` commands that put hz into a coding harness, check it there, and take it out (ADR 0171).

User level is the default (the owner's decision); a project file is created only when it is new.
"""

import json
from enum import StrEnum
from pathlib import Path
from typing import Annotated

import typer
from rich.console import Console

from heinzel.heads._compose import ProjectMcpClient, message
from heinzel.kernel import HeinzelError


def add_harness_commands(serve: typer.Typer, footer: str | None, err_console: Console) -> None:
    """Register `mcp-install`, `mcp-install-project`, `mcp-check-project` and `mcp-uninstall-project`."""
    _add_mcp_install(serve, footer, err_console)
    _add_mcp_project_install(serve, footer, err_console)
    _add_mcp_harness(serve, footer, err_console)


def _add_mcp_project_install(serve: typer.Typer, footer: str | None, err_console: Console) -> None:
    """Register explicit creation of an ordinary client project configuration."""

    @serve.command(name="mcp-install-project", epilog=footer)
    def mcp_install_project(
        client: Annotated[ProjectMcpClient, typer.Option(help="Client whose project configuration to create.")],
        project: Annotated[
            Path, typer.Option(help="Existing project directory other than home; no global configuration is changed.")
        ],
        expected_device: Annotated[int | None, typer.Option(hidden=True)] = None,
        expected_inode: Annotated[int | None, typer.Option(hidden=True)] = None,
    ) -> None:
        """Create a new project MCP config; existing configs are never replaced.

        The client may require project trust or approval. Connection readiness is not verified.

        \f

        Raises:
            typer.Exit: If the project config already exists or its directory is unavailable.
        """  # noqa: D301 - Typer ends the help at a real form feed
        from heinzel.heads.mcp._standard_project import StandardClient, install_project  # noqa: PLC0415

        if (expected_device is None) != (expected_inode is None):
            err_console.print(message("Can't install:", "The selected project identity is incomplete."))
            raise typer.Exit(2)
        identity = (
            (expected_device, expected_inode) if expected_device is not None and expected_inode is not None else None
        )
        try:
            path = install_project(StandardClient(client.value), project, expected_identity=identity)
        except HeinzelError as exc:
            err_console.print(message("Can't install:", str(exc)))
            raise typer.Exit(1) from None
        typer.echo(json.dumps({"configuration": "created", "path": str(path), "mcp_readiness": "unverified"}))


class HarnessScope(StrEnum):
    """Where a coding harness keeps its MCP configuration; user level is the default (4pih)."""

    USER = "user"
    PROJECT = "project"


def _add_mcp_harness(serve: typer.Typer, footer: str | None, err_console: Console) -> None:
    """Register the read-only check and the exact-match removal of hz's entry in a harness configuration."""
    client_option = typer.Option(help="Client whose configuration to look at.")
    scope_option = typer.Option(help="Your own configuration (user) or one project's (needs --project).")
    project_option = typer.Option(help="Project directory other than home, with --scope project.")

    def run(action: str, client: ProjectMcpClient, scope: HarnessScope, project: Path | None) -> None:
        from heinzel.heads.mcp import _harness_check as harness  # noqa: PLC0415 - imported only for these commands
        from heinzel.heads.mcp._standard_project import StandardClient  # noqa: PLC0415 - as above

        work = harness.check if action == "check" else harness.uninstall
        try:
            result = work(StandardClient(client.value), harness.Scope(scope.value), project)
        except HeinzelError as exc:
            err_console.print(message(f"Can't {action}:", str(exc)))
            raise typer.Exit(1) from None
        typer.echo(json.dumps(result.as_json()))

    @serve.command(name="mcp-check-project", epilog=footer)
    def mcp_check_project(
        client: Annotated[ProjectMcpClient, client_option],
        scope: Annotated[HarnessScope, scope_option] = HarnessScope.USER,
        project: Annotated[Path | None, project_option] = None,
    ) -> None:
        """Say whether a harness's MCP config has hz: missing, matching or conflicting; reads only.

        Matching means this hz and the fixed stdio command. The file's contents are never printed.

        \f

        Raises:
            typer.Exit: If the project or the file is unsafe to read.
        """  # noqa: D301 - Typer ends the help at a real form feed
        run("check", client, scope, project)

    @serve.command(name="mcp-uninstall-project", epilog=footer)
    def mcp_uninstall_project(
        client: Annotated[ProjectMcpClient, client_option],
        scope: Annotated[HarnessScope, scope_option] = HarnessScope.USER,
        project: Annotated[Path | None, project_option] = None,
    ) -> None:
        """Remove a harness's MCP config only when it holds hz's entry and nothing else.

        A file with other servers or settings is left as it is; the error names it.

        \f

        Raises:
            typer.Exit: If the file holds more than hz's entry or is unsafe.
        """  # noqa: D301 - Typer ends the help at a real form feed
        run("uninstall", client, scope, project)


def _add_mcp_install(serve: typer.Typer, footer: str | None, err_console: Console) -> None:
    """Register the confirmed install of hz's stdio entry, at user level by default."""

    @serve.command(name="mcp-install", epilog=footer)
    def mcp_install(
        client: Annotated[ProjectMcpClient, typer.Option(help="Client to install hz into.")],
        scope: Annotated[
            HarnessScope, typer.Option(help="Your own configuration (user) or a new project file (needs --project).")
        ] = HarnessScope.USER,
        project: Annotated[
            Path | None, typer.Option(help="Project directory other than home, with --scope project.")
        ] = None,
        confirm: Annotated[
            str | None, typer.Option(help="The digest the change was shown with; without it the change is only shown.")
        ] = None,
    ) -> None:
        """Add hz's stdio server to a harness's MCP config: shows the change, writes only once confirmed.

        Without --confirm it prints the file, the change and the digest, and writes nothing. With it, hz backs the file
        up, adds its `heinzel` server and keeps everything else; it refuses a file that changed since, or one that
        already has another `heinzel` server. Removal (`mcp-uninstall-project`) takes only the entry hz wrote.

        \f

        Raises:
            typer.Exit: If the change can't be made or the file changed since it was shown.
        """  # noqa: D301 - Typer ends the help at a real form feed
        from heinzel.heads.mcp import _harness_install as harness  # noqa: PLC0415 - imported only for this command
        from heinzel.heads.mcp._harness_check import Scope  # noqa: PLC0415 - as above
        from heinzel.heads.mcp._standard_project import StandardClient  # noqa: PLC0415 - as above

        chosen, where = StandardClient(client.value), Scope(scope.value)
        try:
            if confirm is None:
                typer.echo(json.dumps(harness.plan(chosen, where, project).as_json()))
                return
            result = harness.install(chosen, where, project, confirm=confirm)
        except HeinzelError as exc:
            err_console.print(message("Can't install:", str(exc)))
            raise typer.Exit(1) from None
        typer.echo(json.dumps(result.as_json()))

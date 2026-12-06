"""Register UI commands and preserve the serving exports used by older launchers."""

from typing import TYPE_CHECKING, Annotated

import typer
from rich.console import Console

from heinzel.heads._compose import (
    UI_HELP,
    UI_STOPPED,
    ChatToolSet,
    JsonOption,
    McpState,
    ProjectMcpClient,
    TokenScope,
    Transport,
    attach_command,
    message,
    serve_group,
    ui_command,
)

if TYPE_CHECKING:
    from heinzel.kernel import _head_view


__all__ = [
    "UI_HELP",
    "UI_STOPPED",
    "ChatToolSet",
    "JsonOption",
    "McpState",
    "ProjectMcpClient",
    "TokenScope",
    "Transport",
    "attach_command",
    "message",
    "serve_group",
    "ui_command",
]


def register_ui_commands(ui: typer.Typer, kernel: "_head_view.HeadKernel", error: Console) -> None:
    """Bind the web commands; bare `hz ui` shows its help, and the hidden foreground flags still serve."""

    @ui.callback(invoke_without_command=True, no_args_is_help=False, help=UI_HELP)
    def group(
        ctx: typer.Context,
        port: Annotated[int | None, typer.Option(hidden=True)] = None,
        browser: Annotated[bool, typer.Option("--browser/--no-browser", hidden=True)] = True,
    ) -> None:
        # The published plugin tools' screenshot capture (heinzel-plugin-tools 0.4.2 and its main) starts the app with
        # `hz ui --no-browser --port 0`; it keeps working until they start it with `hz ui serve`.
        if port is not None or getattr(ctx.get_parameter_source("browser"), "name", None) == "COMMANDLINE":
            if ctx.invoked_subcommand is not None:
                problem = "Use `hz ui serve` for foreground serving."
                raise typer.BadParameter(problem)
            error.print("The legacy foreground flags are deprecated; use `hz ui serve`.")
            ui_command(kernel, error)(ctx, port=port, browser=browser)
        elif ctx.invoked_subcommand is None:
            typer.echo(ctx.get_help())

    ui.command("serve", help="Run the web server in the foreground; Ctrl-C stops it.")(ui_command(kernel, error))
    ui.command("open", help="Open the owned web service, or run in the foreground when none is installed.")(
        ui_command(kernel, error, open_existing=True)
    )
    ui.command("attach", help="Start the owned web service if needed and print its session link; never serves.")(
        attach_command(kernel, error)
    )

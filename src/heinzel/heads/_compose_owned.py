"""`hz system serve mcp-owned-start`, `mcp-owned-check` and `mcp-owned-stop`: ask the app's MCP owner (ADR 0175).

The Heinzel app's native controller is the server's one owner; these commands only name an operation and print its
receipt (as JSON with `--json`), and exit 1 unless the server is ready (start, check) or stopped (stop). A receipt
never claims that whatever the server started was stopped: `descendants` stays `unverified`.
"""

import json
import os
import signal
import sys
import threading
from collections.abc import Callable
from typing import TYPE_CHECKING, Annotated

import typer
from rich.console import Console

from heinzel.heads._compose import JsonOption, message
from heinzel.kernel import HeinzelError

if TYPE_CHECKING:
    from heinzel.heads._mcp_owner import Op, OwnedAnswer
    from heinzel.kernel import _head_view

YES = "Don't ask; for scripts."
EXIT_WITH_STDIN = "Stop when stdin ends: the app that owns this server keeps it open and closes it by going away."


def watch_parent(descriptor: int = 0, *, kill: Callable[[int, int], None] = os.kill) -> threading.Thread:
    """Ask this process to stop (SIGINT, as Ctrl-C does) once `descriptor` ends: its parent is gone.

    The parent never writes; anything it sends is read and ignored. Used by `hz system serve mcp --exit-with-stdin`,
    which the app's MCP owner starts, so its server cannot outlive the app (ADR 0175). It reads the raw descriptor,
    not `sys.stdin`, so the interpreter's shutdown never waits on a buffered stream this thread holds.
    """

    def watch() -> None:
        try:
            while os.read(descriptor, 4096):
                pass
        except (OSError, ValueError):
            pass  # a closed or broken pipe ends the parent's tie just the same
        kill(os.getpid(), signal.SIGINT)

    thread = threading.Thread(target=watch, name="hz-parent-watch", daemon=True)
    thread.start()
    return thread


def watch_parent_when(enabled: bool) -> None:
    """`--exit-with-stdin`: watch stdin for the parent's end, or do nothing."""
    if enabled:
        watch_parent(sys.stdin.fileno())


def add_owned_commands(
    serve: typer.Typer, footer: str | None, kernel: "_head_view.HeadKernel", err_console: Console
) -> None:
    """Register the three commands that ask the app's MCP owner."""

    def run(op: "Op", *, yes: bool = True, json_output: bool = False) -> None:
        from heinzel.heads import _mcp_owner as owner  # noqa: PLC0415 - imported only for these commands

        if not yes and not typer.confirm(f"Ask the Heinzel app to {op} its MCP server?", err=True):
            raise typer.Exit(1)
        try:
            answer = owner.ask(op, kernel.settings)
        except HeinzelError as exc:
            err_console.print(message(f"Can't {op}:", str(exc)))
            raise typer.Exit(1) from None
        show(answer, err_console, json_output=json_output)

    @serve.command(name="mcp-owned-start", epilog=footer)
    def mcp_owned_start(
        yes: Annotated[bool, typer.Option("--yes", "-y", help=YES)] = False, json_output: JsonOption = False
    ) -> None:
        """Ask the Heinzel app to start its own MCP server: a fresh profile and read token each time.

        The app chooses which hz runs; nothing here can change that.
        """
        run("start", yes=yes, json_output=json_output)

    @serve.command(name="mcp-owned-check", epilog=footer)
    def mcp_owned_check(json_output: JsonOption = False) -> None:
        """Ask the Heinzel app whether its MCP server answers an authenticated initialize."""
        run("check", json_output=json_output)

    @serve.command(name="mcp-owned-stop", epilog=footer)
    def mcp_owned_stop(
        yes: Annotated[bool, typer.Option("--yes", "-y", help=YES)] = False, json_output: JsonOption = False
    ) -> None:
        """Ask the Heinzel app to stop its MCP server; processes the server started are not checked."""
        run("stop", yes=yes, json_output=json_output)


def show(answer: "OwnedAnswer", err_console: Console, *, json_output: bool) -> None:
    """Print the answer (JSON with --json, else one line) and exit 1 unless the server is ready or stopped.

    Raises:
        typer.Exit: With 1 when the server is not ready (start, check) or stopped (stop).
    """
    if json_output:
        typer.echo(json.dumps(answer.as_json()))
    elif line := said(answer):
        typer.echo(line)
    if answer.state == "unavailable":
        err_console.print(f"No Heinzel app answers in {answer.folder}; open the app, or check HZ_CONFIG_HOME.")
    elif answer.reason == "preview-off":
        err_console.print("Starting it is a preview: switch on the feature `managed_mcp` first.")
    if answer.state not in {"ready", "stopped"}:
        raise typer.Exit(1)


NOT_CHECKED = "processes it started are not checked."
REFUSED = {
    "failed": "That did not work; the app says no more.",
    "busy": "The app is busy with another request; try again.",
    "not-running": "The app's MCP server is not running.",
    "invalid": "The app did not understand the request.",
}


def said(answer: "OwnedAnswer") -> str | None:
    """One line for a person; None when stderr says it (no app, the preview is off)."""
    from heinzel.heads._mcp_owner import OwnedReady  # noqa: PLC0415 - imported only for these commands

    receipt = answer.receipt
    if isinstance(receipt, OwnedReady):
        return f"Running at {receipt.endpoint} with {receipt.tools} tools; {NOT_CHECKED}"
    if receipt is not None and receipt.state == "stopped":
        if receipt.ownedServer == "not-created":
            return "Nothing was running."
        return f"Stopped; {NOT_CHECKED}"
    if answer.state == "unverified" or receipt is not None:
        return "The app's answer could not be confirmed; its server's state is unknown. Check again."
    return REFUSED.get(answer.reason or "")

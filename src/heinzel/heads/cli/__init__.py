"""The CLI head: every module becomes a command group, every operation a command.

Commands and groups are sorted alphabetically at every level; built-in modules and plugins sit in separate help
panels. A module with exactly one operation of its own name and no submodules collapses into a plain command, so the
`changelog` submodule of `system` reads as `hz system changelog`; beside other operations, the one named like its
module runs when the group is called without a subcommand (`hz system expert`, next to `hz system expert on`).

Outside expert mode, help and shell completion list the everyday operations only, and say how many others there are
(ADR 0041); every command runs either way.
"""

import inspect as inspect
import json as json
import logging as logging
import platform
import sys as sys
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any
from typing import Annotated as Annotated

import typer as typer
from pydantic import ValidationError as ValidationError
from rich.console import Console
from rich.logging import RichHandler as RichHandler
from rich.markup import escape
from rich.text import Text
from typer.core import TyperGroup

from heinzel import __version__
from heinzel.heads._compose import UI_HELP as UI_HELP
from heinzel.heads._compose import attach_command as attach_command
from heinzel.heads._compose import serve_group as serve_group
from heinzel.heads._compose import ui_command as ui_command
from heinzel.heads._served_tools import bind_served_tools as bind_served_tools
from heinzel.heads.cli import _playful, _update
from heinzel.heads.cli._branding import TAGLINE
from heinzel.heads.cli._branding import footer as _brand_footer
from heinzel.heads.cli._command import command as command
from heinzel.heads.cli._mount import Count as Count
from heinzel.heads.cli._progress import ConsoleProgress as ConsoleProgress
from heinzel.heads.cli._render import TerminalSafe, terminal_safe
from heinzel.heads.cli._render import message as message
from heinzel.heads.cli._serve import register_ui_commands as register_ui_commands
from heinzel.heads.cli._update import print_changelog_header as print_changelog_header
from heinzel.heads.cli._update import print_notice as print_notice
from heinzel.heads.cli._update import start_check as start_check
from heinzel.kernel import DaemonLifecycleWait as DaemonLifecycleWait
from heinzel.kernel import HeinzelError as HeinzelError
from heinzel.kernel import Origin
from heinzel.kernel import Progress as Progress
from heinzel.kernel import boot as boot
from heinzel.kernel._desktop_app import desktop_app_here
from heinzel.kernel._install_source import installed_from
from heinzel.services.install._channels import shown_version

if TYPE_CHECKING:
    from heinzel.heads.cli._mount import Mount as _Mount
    from heinzel.kernel._head_view import HeadKernel
else:
    from heinzel.heads.cli._mount import _Mount
    from heinzel.kernel import _kernel

    HeadKernel = getattr(_kernel, "HeadKernel", _kernel.Kernel)


console = Console()
err_console = Console(stderr=True)
CLI_LIFECYCLE_WAIT_SECONDS = 180.0
"""A terminal update, daemon or plugin change waits this long for a running tick or update to let go."""

HELP = (
    "Discover every command and its schemas with [bold]hz --command-tree[/bold] (JSON). "
    "Every operation accepts [bold]--json[/bold]. Start with [bold]hz setup[/bold], then [bold]hz system doctor[/bold]."
)
PLAIN_HELP = (
    "Discover every command and its schemas with hz --command-tree (JSON). "
    "Every operation accepts --json. Commands marked (expert) run like any other "
    "but are listed in help and completion only in expert mode: hz system expert on."
)
CORE_PANEL = "Core"
PLUGINS_PANEL = "Plugins"
EXPERT_MARK = "(expert)"
"""Marks commands for experts in the generated reference, which lists every command (ADR 0041)."""
EX_CONFIG = 78  # sysexits.h: configuration error
QUIET = {("system", "release"), ("system", "update"), ("system.changelog", "changelog"), ("system.doctor", "doctor")}
"""Operations that say themselves whether a newer release is available, so no update notice follows them."""
CHANGELOG = ("system.changelog", "changelog")
"""Its text output starts with a header when a newer release is available (ADR 0031)."""


class SortedGroup(TyperGroup):
    """A command group that lists commands and subgroups together, alphabetically."""

    def list_commands(self, ctx: object) -> list[str]:
        """Command names in alphabetical order."""
        del ctx
        return sorted(self.commands)

    def main(
        self,
        args: Sequence[str] | None = None,
        prog_name: str | None = None,
        complete_var: str | None = None,
        standalone_mode: bool = True,
        windows_expand_args: bool = True,
        **extra: Any,  # noqa: ANN401 - as above
    ) -> Any:  # noqa: ANN401 - as above
        """Run under the group's own name: hz runs as `python -m heinzel`, but a person and a shell call it `hz`."""
        if {"--install-completion", "--show-completion"}.intersection(sys.argv[1:] if args is None else args):
            from heinzel.heads.cli._completion import prepare  # noqa: PLC0415 - only when a person sets it up

            prepare(self)
        name = prog_name or self.name
        return super().main(args, name, complete_var, standalone_mode, windows_expand_args, **extra)


brand_footer = _brand_footer


def build(
    kernel: HeadKernel, *, plain: bool = False, ui_only: bool = False, only: frozenset[str] | None = None
) -> typer.Typer:
    """Build the `hz` command tree from the modules registered with the kernel.

    Args:
        kernel: The booted kernel.
        plain: Help without Rich markup and footer, for the generated reference docs: every command listed, the ones
            for experts marked.
        ui_only: Build only the UI subtree for direct UI invocations; root discovery uses the complete tree.
        only: Build only this command and the groups above it, as `command_at` names them.
    """
    from heinzel.heads.cli import _factory  # noqa: PLC0415 - construction implementation

    return _factory.build(kernel, plain=plain, ui_only=ui_only, only=only)


def _root(kernel: HeadKernel, *, plain: bool) -> tuple[typer.Typer, "_Mount"]:
    """Construct the shared root options and logging callback before mounting command schemas."""
    from heinzel.heads.cli import _factory  # noqa: PLC0415 - construction implementation

    return _factory.root(kernel, plain=plain)


def _mount_ui(app: typer.Typer, groups: dict[str, typer.Typer], kernel: HeadKernel, error: Console) -> None:
    from heinzel.heads.cli import _factory  # noqa: PLC0415 - construction implementation

    return _factory.mount_ui(app, groups, kernel, error)


def factory_root(kernel: HeadKernel, *, plain: bool) -> tuple[typer.Typer, "_Mount"]:
    """Resolve the historical root hook when constructing a command tree."""
    return _root(kernel, plain=plain)


def factory_mount_ui(app: typer.Typer, groups: dict[str, typer.Typer], kernel: HeadKernel, error: Console) -> None:
    """Resolve the historical UI hook when mounting commands."""
    _mount_ui(app, groups, kernel, error)


def factory_print_version(kernel: HeadKernel, value: bool) -> None:
    """Resolve the version hook when its registered callback runs."""
    _print_version(kernel, value)


def factory_playful_allowed(kernel: HeadKernel, output: Console) -> bool:
    """Resolve the terminal art policy through the historical namespace."""
    return _playful.allowed(kernel.settings, output)


def factory_mount(
    kernel: HeadKernel, progress: ConsoleProgress, footer: str | None, *, plain: bool, expert: bool
) -> "_Mount":
    """Resolve the historical mount constructor when building the root."""
    return _Mount(kernel, progress, footer, plain=plain, expert=expert)


def show(kernel: HeadKernel, output: Console) -> None:
    """Render the interactive overview on demand, retaining the CLI's existing call boundary."""
    from heinzel.heads.cli._overview import show as render_overview  # noqa: PLC0415 - only the bare interactive command

    render_overview(kernel, output)


def main_banner(kernel: HeadKernel) -> None:
    """Resolve the historical banner hook when the entry point shows the start screen."""
    _banner(kernel)


def main(loaded: Callable[[], object] | None = None) -> None:
    """Entry point of the `hz` executable; `loaded` is called when all is loaded, right before the command runs."""
    from heinzel.heads.cli import _main  # noqa: PLC0415 - entry implementation

    _main.main(loaded)


def plugin_line(origin: Origin) -> str | None:
    """A plugin's distribution and version, and where it came from below, as escaped markup; None for built-ins."""
    if origin.builtin:
        return None
    where = installed_from(origin.distribution) or origin.url
    text = f"{origin.distribution} {origin.version}" + (f"\n{where}" if where else "")
    return f"[dim]{escape(terminal_safe(text))}[/dim]"


def start_screen_footer(kernel: HeadKernel, hidden: int = 0) -> str:
    """The footer of `hz` and `hz --help`, after the expert-mode hint and any update notice (ADR 0041).

    The update notice comes before that line when stdout is a terminal and there is one.
    """
    text = _update.notice(kernel) if _update.is_terminal(console) else None
    parts = [expert_hint(hidden)] if hidden else []
    if text:
        parts.append(f"[yellow]{text}[/yellow]")
    parts.append(brand_footer(console.width))
    return "\n\n".join(parts)


def expert_hint(hidden: int) -> str:
    """The line that ends the start screen outside expert mode: how many commands are hidden, and how to list them."""
    commands = "command for experts is" if hidden == 1 else "commands for experts are"
    return f"[dim]{hidden} more {commands} hidden; [bold]hz system expert on[/bold] lists them.[/dim]"


def _banner(kernel: HeadKernel) -> None:
    """The Heinzelmännchen beside its name and tagline, where a person watches a colour terminal."""
    if "--json" in sys.argv or "json" in sys.argv:
        return  # the flag is parsed later; a script asking for JSON gets no art
    if _playful.allowed(kernel.settings, console):
        descriptor, _, origin = TAGLINE.partition(", ")
        lines = ["Heinzelmännchen", f"{descriptor},", origin]
        console.print(_playful.banner(lines, width=console.width), end="")


def people_only(level: str) -> Callable[[logging.LogRecord], bool]:
    """The terminal's filter: a structured event (`log_event`) is for the log, not the person, unless asked for.

    A command tells its outcome in its own words (a checklist row, an error); its events go to the log file. At the
    default level no event reaches the terminal, so `operation.step.outcome` never shows beside the row that says
    the same. With `log_level` INFO or DEBUG every event shows, as asked.
    """
    verbose = logging.getLevelNamesMapping().get(level, logging.WARNING) < logging.WARNING
    return lambda record: verbose or not hasattr(record, "event")


def _print_version(kernel: HeadKernel, value: bool) -> None:
    if not value:
        return
    _banner(kernel)
    origins = {(r.origin.distribution, r.origin.version, r.origin.url, r.origin.builtin) for r in kernel.modules}
    core = next((url for _, _, url, builtin in origins if builtin and url), None)
    # A person reads `0.9.100-dev.31`; an installer reading a pipe compares the exact version.
    lines = [f"hz {shown_version(__version__) if console.is_terminal else __version__}"]
    if core:
        lines.append(f"repository {core}")
    lines += [
        f"python {platform.python_version()} ({sys.executable})",
        f"platform {platform.platform()}",
        f"installation {'uv tool' if (Path(sys.prefix) / 'uv-receipt.toml').is_file() else 'environment'} {sys.prefix}",
    ]
    if (app := desktop_app_here()) is not None:
        lines.append(f"desktop {app.label} {app.path}")
    lines += [
        f"plugin {distribution} {version}" + (f" {where}" if (where := installed_from(distribution) or url) else "")
        for distribution, version, url, builtin in sorted(origins, key=lambda origin: origin[0])
        if not builtin
    ]
    for line in lines:
        console.print(TerminalSafe(Text(line)), highlight=False, soft_wrap=True)
    print_notice(kernel, err_console)
    raise typer.Exit

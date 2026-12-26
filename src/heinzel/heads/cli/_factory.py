"""CLI construction bodies; compatibility hooks remain on the CLI facade."""

from typing import TYPE_CHECKING

import typer
from rich.console import Console

from heinzel.services.core._error_kind import wordless_errors
from heinzel.services.core._log_text import MessageFormatter

if TYPE_CHECKING:
    from heinzel.heads.cli._mount import Mount as _Mount
    from heinzel.kernel._head_view import HeadKernel
else:
    from heinzel.heads.cli._mount import _Mount
    from heinzel.kernel import _kernel

    HeadKernel = getattr(_kernel, "HeadKernel", _kernel.Kernel)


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
    from heinzel.heads import cli  # noqa: PLC0415 - live facade compatibility hooks

    cli.bind_served_tools(kernel)
    app, mount = cli.factory_root(kernel, plain=plain)
    if ui_only:
        mount.ui(app)
        cli.factory_mount_ui(app, mount.groups, kernel, cli.err_console)
        return app
    if only is not None:
        mount.only = only
        mount(app, None)
        return app
    from heinzel.heads.cli._app import desktop_group  # noqa: PLC0415 - only full CLI trees need desktop management
    from heinzel.heads.cli._chat import CHAT, chat_callback  # noqa: PLC0415 - only full CLI trees need these commands
    from heinzel.heads.cli._chat import HELP as CHAT_HELP  # noqa: PLC0415 - only full CLI trees need these commands
    from heinzel.heads.cli._join import HELP as JOIN_HELP  # noqa: PLC0415 - only full CLI trees need these commands
    from heinzel.heads.cli._join import JoinCommand  # noqa: PLC0415 - only full CLI trees need these commands
    from heinzel.heads.cli._setup import SetupCommands  # noqa: PLC0415 - only full CLI trees need these commands
    from heinzel.heads.cli._setup_words import HELP as SETUP_HELP  # noqa: PLC0415 - only full CLI trees need these commands

    footer = mount.footer
    progress = mount.progress
    count = mount(app, None) + cli.Count(commands=5)  # setup, join, ui and two desktop app commands
    # Top level by the maintainer's decision, the one exception to ADR 0018, and the only way to run a step (ADR 0032).
    setup = SetupCommands(kernel, cli.console, cli.err_console).command()
    app.command(name="setup", help=SETUP_HELP, epilog=footer, rich_help_panel=cli.CORE_PANEL)(setup)
    # The invite line, `uvx heinzel join <team repository>`: the second exception to ADR 0018, by the maintainer.
    join = JoinCommand(kernel, cli.console, cli.err_console).command()
    app.command(name="join", help=JOIN_HELP, epilog=footer, rich_help_panel=cli.CORE_PANEL)(join)
    # Top level too, by the maintainer's decision: the web head is how people who don't live in a terminal start
    # (ADR 0039, "a web head: a React app served by the API head").
    cli.factory_mount_ui(app, mount.groups, kernel, cli.err_console)
    app.add_typer(
        desktop_group(kernel, cli.console, cli.err_console),
        name="app",
        cls=cli.SortedGroup,
        rich_help_panel=cli.CORE_PANEL,
    )
    # `hz chat` at the top level as well, by the maintainer's decision: the chat is what a person talks to, and
    # without a subcommand it is the interactive chat (ADR 0045).
    if chat := mount.groups.get(CHAT):
        chat.callback(invoke_without_command=True, no_args_is_help=False, help=CHAT_HELP)(
            chat_callback(kernel, cli.console, cli.err_console, progress)
        )
        # Only at the top level: one path for one group, so help, docs and messages all say `hz chat`.
        if runner := mount.groups.get(CHAT.rpartition(".")[0]):
            runner.registered_groups = [g for g in runner.registered_groups if g.typer_instance is not chat]
        app.add_typer(chat, name="chat", cls=cli.SortedGroup, rich_help_panel=cli.CORE_PANEL)
    if system := mount.groups.get("system"):
        # Starting servers is for experts: agents and scripts are configured once, by someone who knows `hz`.
        serve = cli.serve_group(cli.SortedGroup, footer, kernel, cli.console, cli.err_console)
        for info in serve.registered_commands:
            info.help = mount.help(info.help or cli.inspect.getdoc(info.callback) or "", expert=True)
        serve.info.help = mount.help(serve.info.help or "", expert=True)
        system.add_typer(serve, cls=cli.SortedGroup, hidden=mount.hides(expert=True))
        servers = cli.Count(len(serve.registered_commands), len(serve.registered_commands))
        count += servers
        mount.hint(system, mount.counts["system"] + servers)
    if not plain:  # the generated reference documents the commands to use, not the old ones
        mount.aliases(app)
        hidden = 0 if mount.expert else count.expert
        app.info.epilog = cli.start_screen_footer(kernel, hidden)
    return app


def root(kernel: HeadKernel, *, plain: bool) -> tuple[typer.Typer, _Mount]:
    """Construct the shared root options and logging callback before mounting command schemas."""
    from heinzel.heads import cli  # noqa: PLC0415 - live facade compatibility hooks

    footer = None if plain else cli.brand_footer(cli.console.width)
    app = cli.typer.Typer(
        name="hz",
        help=cli.PLAIN_HELP if plain else cli.HELP,
        cls=cli.SortedGroup,
        no_args_is_help=True,
        pretty_exceptions_show_locals=False,
        rich_markup_mode="rich",
        context_settings={"help_option_names": ["-h", "--help"]},
    )

    def print_version(value: bool) -> None:
        cli.factory_print_version(kernel, value)

    def print_command_tree(ctx: typer.Context, value: bool) -> None:
        if value:
            from heinzel.heads.cli._discovery import command_tree  # noqa: PLC0415 - only explicit schema discovery

            cli.console.print(
                cli.json.dumps(command_tree(kernel, ctx), indent=2), markup=False, highlight=False, soft_wrap=True
            )
            raise cli.typer.Exit

    @app.callback()
    def main(
        discovery: cli.Annotated[  # noqa: ARG001 - handled by the eager callback
            bool,
            cli.typer.Option(
                "--command-tree",
                help="Print every command, argument, option and operation schema as JSON, including expert commands.",
                callback=print_command_tree,
                is_eager=True,
            ),
        ] = False,
        version: cli.Annotated[  # noqa: ARG001 - handled by the eager callback
            bool,
            cli.typer.Option(
                "--version",
                "-V",
                help="Show the version and repository, Python, platform, installation and plugins, then exit.",
                callback=print_version,
                is_eager=True,
            ),
        ] = False,
    ) -> None:
        terminal = cli.RichHandler(console=cli.err_console, show_path=False)
        terminal.addFilter(cli.people_only(kernel.settings.log_level))
        terminal.setFormatter(MessageFormatter("%(message)s"))
        # What other libraries log of an error, the web server of a failed request too: its kind and where, no words.
        for speaker in (terminal, cli.logging.getLogger("uvicorn.error")):
            speaker.addFilter(wordless_errors)
        terminal.setLevel(kernel.settings.log_level)  # a logger lowered for its own log file stays quiet here
        cli.logging.basicConfig(level=kernel.settings.log_level, handlers=[terminal])

    progress = cli.ConsoleProgress(cli.err_console, playful=cli.factory_playful_allowed(kernel, cli.err_console))
    kernel.bind(cli.Progress, progress)
    kernel.bind(cli.DaemonLifecycleWait, cli.DaemonLifecycleWait(cli.CLI_LIFECYCLE_WAIT_SECONDS))
    mount = cli.factory_mount(kernel, progress, footer, plain=plain, expert=kernel.settings.expert)
    return app, mount


def mount_ui(app: typer.Typer, groups: dict[str, typer.Typer], kernel: HeadKernel, error: Console) -> None:
    """Mount UI commands using the facade's current collaborators."""
    from heinzel.heads import cli  # noqa: PLC0415 - live facade compatibility hooks

    ui = groups.get("ui") or cli.typer.Typer()

    cli.register_ui_commands(ui, kernel, error)
    if "ui" not in groups:
        app.add_typer(ui, name="ui", cls=cli.SortedGroup, rich_help_panel=cli.CORE_PANEL)

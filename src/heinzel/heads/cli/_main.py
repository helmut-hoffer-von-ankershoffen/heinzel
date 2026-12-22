"""The `hz` executable's entry: maintenance parsing, boot, start screen and dispatch into the command tree.

Every collaborator resolves through the `heinzel.heads.cli` facade at call time, so historical patches of
`cli.boot`, `cli.build`, `cli.start_check`, `cli.show`, `cli._banner`, `cli.console`, `cli.err_console` and
`cli.sys` keep steering a run started through `cli.main`.
"""

import contextlib

RUN_JOB = ["system", "daemon", "run-job"]
"""What the background service starts for every run of a job: it serves no views, so their bundles stay unread."""


def main() -> None:
    """Entry point of the `hz` executable."""
    from heinzel.heads import cli  # noqa: PLC0415 - historical facade hooks, resolved per call
    from heinzel.heads.cli._mount import command_at  # noqa: PLC0415 - imports the facade

    sys = cli.sys
    if sys.argv[1:3] == ["system", "uninstall"]:
        from heinzel.heads.cli._uninstall import main as uninstall_main  # noqa: PLC0415 - parse maintenance before discovery

        sys.exit(uninstall_main(sys.argv[3:]))
    from heinzel.services.look._view_let import bundles_unread  # noqa: PLC0415 - as above

    try:
        with bundles_unread() if sys.argv[1:4] == RUN_JOB else contextlib.nullcontext():
            kernel = cli.boot()
    except (cli.HeinzelError, cli.ValidationError) as exc:
        cli.err_console.print(cli.message("Configuration error:", str(exc)))
        cli.err_console.print("Check the files `hz system config show` lists and your HZ_* environment variables.")
        sys.exit(cli.EX_CONFIG)
    bare = not sys.argv[1:]
    interactive = bare and sys.stdout.isatty() and sys.stdin.isatty()
    # Interactive status and discovery stay offline.
    check = None if interactive or "--command-tree" in sys.argv[1:] else cli.start_check(kernel)
    if bare:
        cli.main_banner(kernel)
    if interactive:
        cli.show(kernel, cli.console)  # the help opens with its own blank line, so none is added here
        cli.build(kernel)(args=["--help"], standalone_mode=False)
        return
    try:
        # Root discovery and help still build the complete tree; a command written out in full builds only itself.
        # Click parses the same UI group, including service subcommands and invalid options, for an invocation
        # beginning with `ui`.
        ui_only = (
            sys.argv[1:2] == ["ui"]
            and any(record.module.name == "ui" for record in kernel.children(None))
            and not any(arg in {"--help", "-h", "--command-tree", "--version", "-V"} for arg in sys.argv[2:])
        )
        if ui_only:
            app = cli.build(kernel, ui_only=True)
        elif (only := command_at(kernel, sys.argv[1:])) is not None:
            app = cli.build(kernel, only=only)
        else:
            app = cli.build(kernel)
        app()
    finally:
        if check is not None:
            check.wait()

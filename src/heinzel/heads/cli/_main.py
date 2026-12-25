"""The `hz` executable's entry: maintenance parsing, boot, start screen and dispatch into the command tree.

Every collaborator resolves through the `heinzel.heads.cli` facade at call time, so historical patches of
`cli.boot`, `cli.build`, `cli.start_check`, `cli.show`, `cli._banner`, `cli.console`, `cli.err_console` and
`cli.sys` keep steering a run started through `cli.main`.
"""

import contextlib
import logging
import os
import sys as host
from collections.abc import Callable
from typing import TYPE_CHECKING

from pydantic_settings import SettingsError

from heinzel.kernel._logging import log_event
from heinzel.services.core._error_kind import broke

if TYPE_CHECKING:
    import typer

    from heinzel.kernel._head_view import HeadKernel

logger = logging.getLogger(__name__)

RUN_JOB = ["system", "daemon", "run-job"]
"""What the background service starts for every run of a job: it serves no views, so their bundles stay unread."""


def _boot_run() -> "HeadKernel":
    """The kernel for one run of a job, with only the job's own plugin if the background service says that is enough.

    If that plugin can't be loaded alone, this process starts again, once and in full; no job ran yet.
    """
    from heinzel.heads import cli  # noqa: PLC0415 - as in `main`
    from heinzel.services.core._job_start import JobStart, NeedsFullStartError  # noqa: PLC0415 - only a run of a job needs it
    from heinzel.services.look._view_let import bundles_unread  # noqa: PLC0415 - as above

    start = JobStart.taken()
    with bundles_unread():
        if start is None:
            return cli.boot()
        from heinzel.kernel._boot import boot_job  # noqa: PLC0415 - as above

        try:
            return boot_job(start)
        except NeedsFullStartError as exc:
            log_event(logger, "kernel.job.restarted", level=logging.WARNING, problem=broke(exc))
            os.execv(host.executable, [host.executable, *host.orig_argv[1:]])  # noqa: S606 - this same command again


def _name_ignored_settings(kernel: "HeadKernel", arguments: list[str]) -> None:
    """On stderr, what the project's file sets in vain: a line for what a project can't, one for what isn't valid.

    None under JSON.
    """
    from heinzel.heads import cli  # noqa: PLC0415 - as in `main`
    from heinzel.services.core._project_settings import (  # noqa: PLC0415 - only with such a file
        ignored_project_settings,
        invalid_project_settings,
    )

    asks_json = {"--json", "json"} & set(arguments) or kernel.settings.output_format == "json"
    if asks_json or "_HZ_COMPLETE" in os.environ:  # a shell completing a word shows no line
        return
    path = next(file.path for file in kernel.config.files if file.scope == "project")
    if ignored := ignored_project_settings(kernel):
        text = (
            f"{path} sets {', '.join(ignored)}: a project can't, so that is ignored. "
            "If you want it, set it for yourself with hz system config set KEY VALUE, or for this project in its "
            "environment; "
            "hz system doctor names each."
        )
        cli.err_console.print(cli.message("Ignored:", text), highlight=False, soft_wrap=True)
    if invalid := invalid_project_settings(kernel):
        text = (
            f"{path} sets {', '.join(invalid)} to a value that isn't valid, so that is ignored. Correct or delete it "
            "there; hz system doctor says what fits."
        )
        cli.err_console.print(cli.message("Ignored:", text), highlight=False, soft_wrap=True)


def _typed() -> tuple[list[str], bool]:
    """The words typed after `hz`, and whether a shell asks what may follow them (Typer reads the same variable)."""
    from heinzel.heads import cli  # noqa: PLC0415 - as in `main`

    if not os.environ.get("_HZ_COMPLETE"):
        return cli.sys.argv[1:], False
    from heinzel.heads.cli._completion import typed_words  # noqa: PLC0415 - only for a shell's Tab

    return typed_words(), True


def _tree(kernel: "HeadKernel", words: list[str], *, later: bool, completing: bool) -> "typer.Typer":
    """The commands this call needs: the one that `words` write out, or all of them.

    With `later`, or in a run of a job, only Core and the job's own plugin are loaded. Other plugins change nothing
    about a command of Core, nor about what may follow the words that begin inside one of its groups: finding either
    loads none.
    """
    from heinzel.heads import cli  # noqa: PLC0415 - as in `main`
    from heinzel.heads.cli._mount import command_at, known_alone, only_reads  # noqa: PLC0415 - as in `main`
    from heinzel.kernel._boot import JobKernel  # noqa: PLC0415 - as in `main`

    alone = later or words[:3] == RUN_JOB
    with getattr(kernel, "loaded_only", contextlib.nullcontext)() if alone else contextlib.nullcontext():
        if completing and later and known_alone(kernel, words):
            return cli.build(kernel)
        only = None if completing else command_at(kernel, words)
        found = None if only is None else cli.build(kernel, only=only)
        writes = later and only is not None and not only_reads(kernel, only)
    job = kernel if isinstance(kernel, JobKernel) else None
    if writes and job is not None:
        # An update replaces files: plugins loaded after it would be new ones in an old hz.
        job.complete("a command that changes something")
    return cli.build(kernel) if found is None else found


def main(loaded: Callable[[], object] | None = None) -> None:
    """Entry point of the `hz` executable; `loaded` is called when all is loaded, right before the command runs.

    Raises:
        SystemExit: With the command's exit code.
    """
    from heinzel.heads import cli  # noqa: PLC0415 - historical facade hooks, resolved per call
    from heinzel.heads.cli._mount import looks_like_core  # noqa: PLC0415 - imports the facade
    from heinzel.kernel._boot import plugins_later  # noqa: PLC0415 - as above

    sys = cli.sys
    if sys.argv[1:3] == ["system", "uninstall"]:
        from heinzel.heads.cli._uninstall import main as uninstall_main  # noqa: PLC0415 - parse maintenance before discovery

        sys.exit(uninstall_main(sys.argv[3:]))
    run_job = sys.argv[1:4] == RUN_JOB
    words, completing = _typed()
    later = looks_like_core(words, completing=completing)
    try:
        with plugins_later() if later else contextlib.nullcontext():
            kernel = _boot_run() if run_job else cli.boot()
    except (cli.HeinzelError, cli.ValidationError, SettingsError) as exc:
        from heinzel.services.core._config_problem import at_start  # noqa: PLC0415 - only when hz can't start

        wrong, then = at_start(exc)
        cli.err_console.print(cli.message("Configuration error:", wrong), soft_wrap=True)
        cli.err_console.print(then, soft_wrap=True, markup=False, highlight=False)
        sys.exit(cli.EX_CONFIG)
    if not run_job and any(file.scope == "project" and file.exists for file in kernel.config.files):
        _name_ignored_settings(kernel, sys.argv[1:])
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
        app = cli.build(kernel, ui_only=True) if ui_only else _tree(kernel, words, later=later, completing=completing)
        if loaded is not None:
            loaded()
        app()
    except SystemExit as end:
        # Only what asked a health check has loaded it: a check that hangs must not hold this process.
        if (health := sys.modules.get("heinzel.services.core._health_runs")) is not None:
            health.end_in_time(end.code)
        raise
    finally:
        if check is not None:
            check.wait()

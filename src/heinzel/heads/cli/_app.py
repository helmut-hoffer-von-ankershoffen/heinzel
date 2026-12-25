"""Commands for the managed native desktop app."""

import os
import platform
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path
from subprocess import SubprocessError
from typing import TYPE_CHECKING, Annotated, NoReturn

import typer
from rich.console import Console

from heinzel import HeinzelError, Settings, __version__
from heinzel.heads import _desktop_kept
from heinzel.heads import _desktop_messages as say
from heinzel.heads._desktop_lifecycle import REOPEN_BEHIND
from heinzel.heads._desktop_log import step
from heinzel.heads._desktop_release import DesktopFlavor, platform_flavor
from heinzel.heads.cli._app_closing import RESTART_DEFERRED, Closing
from heinzel.heads.cli._progress import StepReporter
from heinzel.heads.cli._render import message
from heinzel.kernel import KERNEL_SECTION, Installation
from heinzel.kernel._desktop_app import desktop_app_here, read_bundle
from heinzel.kernel._desktop_isolation import desktop_isolated
from heinzel.kernel._desktop_update_failure import desktop_update_succeeded
from heinzel.kernel._desktop_update_promise import update_on_quit_done, update_on_quit_promised
from heinzel.services.install import _chosen_wheel
from heinzel.services.install._channels import app_stays, without_app

if TYPE_CHECKING:
    from heinzel.kernel import _head_view


if TYPE_CHECKING:
    from heinzel.heads._desktop_seal import SealReport

FLAVOR_HELP = (
    "Which desktop app: native (the only one on macOS) or electron (the only one on Linux). On a Mac that still has "
    "the Electron app, native also quits it and opens the new app; without this option it follows with its update."
)


def parse_flavor(value: str) -> DesktopFlavor:
    """`native` or `electron`; `swift`, the earlier name of native, is still accepted and not listed.

    Raises:
        typer.BadParameter: For any other value.
    """
    try:
        return DesktopFlavor(value.lower())
    except ValueError as exc:
        msg = f"{value!r} is not one of native, electron."
        raise typer.BadParameter(msg) from exc


def desktop_executable(kernel: "_head_view.HeadKernel") -> Path:
    """Find the receipt-owned CLI entry point for the installed desktop app.

    Raises:
        HeinzelError: If this installation does not own a verified hz command.
    """
    for entry in kernel.resolve(Installation).tool_entrypoints():
        if entry.name == "hz":
            return entry
    msg = "Install Heinzel with uv before installing its desktop app."
    raise HeinzelError(msg)


def _eligible_for_refresh(kernel: "_head_view.HeadKernel") -> bool:
    """Whether automatic updates move this hz, on Stable, Beta or Dev, so that its desktop app follows when it quits."""
    settings = kernel.config.reread().settings(Settings, KERNEL_SECTION)
    if not settings.update_check or not settings.auto_update or settings.update_channel == "main":
        return False
    pin = kernel.resolve(Installation).core_pin()
    return pin is not None and (
        _chosen_wheel.follows(settings.state_dir, pin, settings.update_channel)
        or (pin.kind == "release" and pin.git is not None)
        or (pin.kind in {"index", "default"} and pin.git is None and not (pin.ref or "").startswith("=="))
    )


REFRESH_SECONDS = 30.0
"""How long the refresh after a quit waits for the quitting app's processes to end before it gives up."""


def _refresh_after_exit(kernel: "_head_view.HeadKernel", home: Path | None = None) -> None:
    """Refresh an owned bundle when the outgoing app process is no longer using it.

    It runs under automatic updates, or when an update promised the person that the app installs when quit
    (`UPDATE_ON_QUIT`); that promise is forgotten once the app is at this hz's release.
    """
    if desktop_isolated() or platform.system() != "Darwin":
        return
    from heinzel.heads._desktop_installation import install_desktop  # noqa: PLC0415 - packaged app exit only
    from heinzel.heads._desktop_previous import asked_for_update  # noqa: PLC0415 - packaged app exit only

    home = home or Path.home()
    asked_for_update(__version__, home)
    if without_app(__version__):
        return  # a build has no app: a promise stays, for the next version that has one
    deadline = time.monotonic() + REFRESH_SECONDS
    while update_on_quit_promised(home) or _eligible_for_refresh(kernel):
        state = install_desktop(__version__, desktop_executable(kernel), update_only=True)
        if state in {"updated", "current", "installed-pending", "absent"}:
            update_on_quit_done(home)
            desktop_update_succeeded(home)
            _desktop_kept.forget()
        if state != "deferred" or time.monotonic() >= deadline:
            return
        time.sleep(0.25)


def _located(error: Console) -> Path:
    """Where the app really is after an install, checked on disk.

    Raises:
        typer.Exit: If the installed app cannot be found where the receipt says.
    """
    from heinzel.heads._desktop_installation import desktop_location  # noqa: PLC0415 - native install only

    location = desktop_location()
    if location is None:
        error.print(say.LOST)
        raise typer.Exit(1)
    return location


def _print_notes(steps: StepReporter, notes: list[str]) -> None:
    """Say what the installer set aside or moved before it did its main work, as check-marked rows."""
    for note in notes:
        steps.row(note)


def _doctor(output: Console, error: Console, *, fix: bool, as_json: bool = False) -> None:
    """Print the installed app's macOS state, repairing it first when asked.

    Raises:
        typer.Exit: If the app is missing or macOS would refuse to open it.
    """
    from heinzel.heads._desktop_installation import doctor_desktop  # noqa: PLC0415 - native check only

    try:
        report, repairs = doctor_desktop(fix=fix)
    except (HeinzelError, OSError, SubprocessError) as exc:
        if as_json:
            output.print_json(data={"installed": None, "error": str(exc)})
        error.print(message(say.CHECK_FAILED, str(exc)))
        raise typer.Exit(1) from exc
    if as_json:
        state = {"installed": False} if report is None else {"installed": True, **report.as_dict()}
        output.print_json(data={**state, "repairs": repairs})
    if report is None:
        error.print(say.NOT_INSTALLED_FOR_DOCTOR)
        raise typer.Exit(1)
    if not as_json:
        from heinzel.heads._desktop_installation import SYSTEM_APPLICATIONS  # noqa: PLC0415 - native check only

        seal_lines = report.lines()[1:]  # its "App: ..." line gives way to the copy module's, which names the folder
        for line in [*repairs, say.doctor_app(report.bundle, SYSTEM_APPLICATIONS), *seal_lines]:
            output.print(line, markup=False)
    if report.foreign is not None or not report.opens:
        error.print(say.DOCTOR_FIX)
    if not report.opens:
        raise typer.Exit(1)


_DETAILS_HELP = "Also print the installer's full diagnosis (paths and internal state) when something fails."


def _interactive() -> bool:
    return sys.stdin.isatty() and sys.stdout.isatty()


def _fail(error: Console, exc: Exception, fallback: str, *, details: bool) -> NoReturn:
    """Print a failure as two plain lines, the diagnosis only with --details or HZ_DEBUG=1, and exit 1.

    Raises:
        typer.Exit: Always, with 1.
    """
    problem = getattr(exc, "problem", None)
    if problem is None:
        error.print(message(fallback, str(exc)))
    else:
        for line in problem.lines():
            error.print(line, markup=False)
        if details or os.environ.get("HZ_DEBUG"):
            error.print(str(exc), markup=False)
    raise typer.Exit(1) from exc


def _confirm_forget(error: Console, exc: HeinzelError) -> bool:
    """In a terminal, say what was found and ask before forgetting the earlier install; elsewhere, do not ask.

    Raises:
        typer.Exit: If the person answers no.
    """
    problem = getattr(exc, "problem", None)
    if problem is None or not _interactive():
        return False
    error.print(problem.happened, markup=False)
    if not typer.confirm(say.FORGET_PROMPT, default=True):
        raise typer.Exit(1)
    return True


def _plan(error: Console, *, keep_quarantine: bool) -> tuple[StepReporter, Path]:
    """The install's rows and the folder the installer will pick, named in the first line with the reason.

    The installer picks the system folder for an administrator, else the one the app is in, else the user's own.
    """
    from heinzel.heads._desktop_installation import (  # noqa: PLC0415 - native install only
        SYSTEM_APPLICATIONS,
        desktop_installed,
        system_applications_usable,
    )

    admin = system_applications_usable()
    installed = desktop_installed()
    previous = None if installed is None else installed[1]
    if admin or (installed is not None and installed[0].parent == SYSTEM_APPLICATIONS):
        folder = SYSTEM_APPLICATIONS
    else:
        folder = Path.home().resolve() / "Applications"
    steps = StepReporter(
        error,
        header=say.installing(__version__, previous, folder, SYSTEM_APPLICATIONS, admin=admin),
        rows=say.install_rows(keep_quarantine=keep_quarantine),
    )
    return steps, folder


def _build_without_app(output: Console, error: Console) -> bool:
    """Whether hz runs a build of Dev, which has no Mac app; then says that the installed one stays.

    Raises:
        typer.Exit: If there is no installed app either, so the person gets none now.
    """
    if not without_app(__version__):
        return False
    app = desktop_app_here()
    if app is None:
        error.print(say.NO_APP_FOR_BUILDS, markup=False, soft_wrap=True)
        raise typer.Exit(1)
    output.print(app_stays(app.version), markup=False, soft_wrap=True)
    return True


def _install_app(  # noqa: PLR0913 - the options of hz app install, shared with hz app open
    kernel: "_head_view.HeadKernel",
    output: Console,
    error: Console,
    *,
    keep_quarantine: bool = False,
    replace: bool = False,
    yes: bool = False,
    details: bool = False,
    flavor: DesktopFlavor | None = None,
    restart: bool = False,
) -> None:
    """Install or refresh the app, asking once in a terminal before forgetting an install whose app is gone.

    With `restart`, or when `flavor` names the native app and the Electron app is installed, an open app that needs the
    update is quit first and reopened afterwards; one that does not quit within `QUIT_SECONDS` is left open and the
    command ends with `RESTART_DEFERRED`.

    Raises:
        typer.Exit: If the app cannot be installed now.
    """
    if desktop_isolated():
        _say(error, say.isolated_session())
    if _build_without_app(output, error):
        return
    # Asking for the native app replaces the Electron app the person has open, so it is quit and reopened unasked.
    closing = Closing(
        error,
        restart=restart,
        switching=_switching(flavor),
        reopen=lambda: _reopen_any(error, reopen=True),
    )
    try:
        _install_closing(
            kernel, output, error, closing, keep_quarantine=keep_quarantine, replace=replace, yes=yes, details=details
        )
    finally:
        closing.close()


def _install_closing(  # noqa: PLR0913 - as `_install_app`, with how the open app is closed
    kernel: "_head_view.HeadKernel",
    output: Console,
    error: Console,
    closing: Closing,
    *,
    keep_quarantine: bool,
    replace: bool,
    yes: bool,
    details: bool,
) -> None:
    """Run the installer, say how it ended, and open the app again when it was quit.

    Raises:
        typer.Exit: If the app cannot be installed now.
    """
    from heinzel.heads._desktop_installation import (  # noqa: PLC0415 - native install only
        LeftoverInstallError,
        install_desktop,
    )

    notes: list[str] = []
    steps, folder = _plan(error, keep_quarantine=keep_quarantine)

    def run(*, forget: bool) -> str:
        closing.early(steps)
        return install_desktop(
            __version__,
            desktop_executable(kernel),
            reporter=steps,
            keep_quarantine=keep_quarantine,
            replace=replace,
            forget=forget,
            notes=notes,
            closing=closing if closing.wanted else None,
        )

    try:
        try:
            state = run(forget=yes)
        except LeftoverInstallError as exc:
            steps.close(complete=False)
            if not _confirm_forget(error, exc):
                _print_notes(steps, notes)
                _fail(error, exc, say.INSTALL_FAILED, details=details)
            state = run(forget=True)
    except KeyboardInterrupt as exc:
        steps.close(complete=False)
        error.print(say.CANCELLED_INSTALL)
        _reopen_any(error, reopen=closing.quit)
        raise typer.Exit(130) from exc
    except typer.Exit:
        steps.close(complete=False)
        raise  # already told (typer.Exit is a RuntimeError)
    except (HeinzelError, OSError, SubprocessError, RuntimeError, ValueError) as exc:
        # RuntimeError and ValueError too (an unverifiable process identity, a damaged record): never an exit
        # without a line that says why.
        steps.close(complete=False)
        _print_notes(steps, notes)
        closing.record(exc)
        _reopen_any(error, reopen=closing.quit)
        _fail(error, exc, say.INSTALL_FAILED, details=details)
    steps.close(complete=state in {"installed", "updated"})
    _print_notes(steps, notes)
    if state == "deferred":
        closing.record(say.app_running(_where_installed()))
    if (failed := _installed(state, output, error, folder, reopen=closing.quit)) is not None:
        closing.record(failed)
        raise typer.Exit(1)
    desktop_update_succeeded(Path.home())
    _desktop_kept.forget()


def _installed(state: str, output: Console, error: Console, folder: Path, *, reopen: bool) -> say.Problem | None:
    """Tell how the install ended and open the app again when this command quit it.

    Returns:
        Why the new app is not in use although it was installed (`_first_start`); None when all is well.

    Raises:
        typer.Exit: If the app was open and so not replaced.
    """
    if state == "deferred":
        for line in say.app_running(_where_installed()).lines():
            error.print(line, markup=False)
        _reopen_any(error, reopen=reopen)
        raise typer.Exit(1)
    location = _located(error)
    if not _installed_status(state, location, output):
        _report_done(output, error, location, folder)
    if not reopen:
        return None
    _reopen(error, location)
    return _first_start(error, location)


def _reopen_any(error: Console, *, reopen: bool) -> None:
    """After a failed install, open the app this command quit again, wherever it is now; nothing if none was quit."""
    if not reopen:
        return
    from heinzel.heads._desktop_installation import desktop_to_update  # noqa: PLC0415 - native install only

    if (installed := desktop_to_update()) is not None:
        _reopen(error, installed[0])


def _report_done(output: Console, error: Console, location: Path, folder: Path) -> None:
    from heinzel.heads._desktop_installation import SYSTEM_APPLICATIONS  # noqa: PLC0415 - native install only

    if location.parent != folder:
        error.print(say.not_moved(location, SYSTEM_APPLICATIONS), markup=False, soft_wrap=True)
    output.print(say.done(location), markup=False, soft_wrap=True)


def _switching(flavor: DesktopFlavor | None) -> bool:
    """Whether `flavor` asks for another app than the one installed now: the native app where the Electron app is."""
    if flavor is None or platform.system() != "Darwin":
        return False
    from heinzel.heads._desktop_installation import desktop_to_update  # noqa: PLC0415 - native install only

    installed = desktop_to_update()
    found = None if installed is None else read_bundle(installed[0])
    return found is not None and found.variant is not None and found.variant != flavor.value


def _reopen(error: Console, location: Path) -> None:
    """Open the app again after a restart; the app is updated either way, so a failure is only told."""
    try:
        _launch(location)
    except _RefusedError as refused:
        for line in refused.problem.lines():
            error.print(line, markup=False)


def _first_start(error: Console, location: Path) -> say.Problem | None:
    """Wait for the first start of a native app that replaced the Electron app; without one, the old app goes back.

    Returns:
        What was told: that the new app did not start. None when it runs, and for every other app, which is not watched.
    """
    from heinzel.heads import _desktop_previous as previous  # noqa: PLC0415 - native start only

    found = read_bundle(location)
    version = None if found is None else found.version
    if not previous.unproven(version, Path.home()):
        return None
    try:
        if previous.started(location) or (back := previous.put_back(version)) is None:
            previous.forget()
            return None
    except (HeinzelError, OSError, SubprocessError, RuntimeError, ValueError) as exc:
        problem = getattr(exc, "problem", None) or say.not_put_back(previous.kept())
    else:
        problem = say.did_not_start()
        _reopen(error, back)
    for line in problem.lines():
        error.print(line, markup=False, soft_wrap=True)
    return problem


def _installed_status(state: str, location: Path, output: Console) -> bool:
    if state == "installed-pending":
        output.print("The app is installed; registration or old widget cleanup is still pending.", markup=False)
        output.print("hz will retry during its next update check, or run hz app install again.", markup=False)
        return True
    if state == "current":
        output.print(say.current(__version__, location), markup=False, soft_wrap=True)
        return True
    return False


def _where_installed() -> Path:
    from heinzel.heads._desktop_installation import (  # noqa: PLC0415 - native install only
        SYSTEM_APPLICATIONS,
        desktop_location,
        system_applications_usable,
    )

    location = desktop_location()
    if location is not None:
        return location.parent
    return SYSTEM_APPLICATIONS if system_applications_usable() else Path.home() / "Applications"


def _open_app(kernel: "_head_view.HeadKernel", output: Console, error: Console, *, details: bool = False) -> Path:
    """Open the app hz manages, installing it first when it is not there yet; never launch a broken copy.

    Returns:
        The app that was opened.

    Raises:
        _RefusedError: Never past this function; it is told to the person and ends as an exit.
        typer.Exit: If it cannot be installed, would not open, or `open` fails.
    """
    if desktop_isolated():
        _say(error, say.isolated_session())
    from heinzel.heads._desktop_installation import desktop_location  # noqa: PLC0415 - native only
    from heinzel.heads._desktop_seal import inspect_bundle  # noqa: PLC0415 - native only

    location = desktop_location()
    if location is None:
        output.print(say.INSTALLING_FIRST)
        with step("open", "install"):
            _install_app(kernel, output, error, details=details)
        location = desktop_location()
        if location is None:
            _say(error, say.lost())
    try:
        report = _check(location, inspect_bundle)
    except _RefusedError as refused:
        _say(error, refused.problem)
    if report.quarantine != "none":
        output.print(say.asks_once(), markup=False)
    try:
        _launch(location)
    except _RefusedError as refused:
        if _first_start(error, location) is not None:
            raise typer.Exit(1) from refused
        _say(error, refused.problem)
    if _first_start(error, location) is not None:
        raise typer.Exit(1)
    output.print(say.opened(location), markup=False, soft_wrap=True)
    return location


def _uninstall(output: Console, error: Console, *, details: bool = False) -> None:
    """Remove the app hz manages; a record whose app is gone is set aside instead.

    Raises:
        typer.Exit: If the app cannot be removed safely.
    """
    from heinzel.heads._desktop_installation import uninstall_desktop  # noqa: PLC0415 - native removal only

    notes: list[str] = []
    steps = StepReporter(error)
    try:
        removed = uninstall_desktop(notes=notes, reporter=steps)
    except KeyboardInterrupt as exc:
        error.print(say.CANCELLED_UNINSTALL)
        raise typer.Exit(130) from exc
    except (HeinzelError, OSError, SubprocessError) as exc:
        _print_notes(steps, notes)
        _fail(error, exc, say.UNINSTALL_FAILED, details=details)
    _desktop_kept.forget()
    _print_notes(steps, notes)
    if removed is None:
        output.print(say.NOT_INSTALLED, markup=False, soft_wrap=True)
        return
    StepReporter(output).check(say.removed(removed))
    output.print(say.PROFILE_KEPT, markup=False, soft_wrap=True)


def _check(location: Path, inspect: Callable[[Path], "SealReport"]) -> "SealReport":
    """Inspect the bundle in a logged step.

    Raises:
        _RefusedError: If the app would not open.
    """
    with step("open", "check", path=str(location)) as checked:
        report = inspect(location)
        checked["quarantine"] = report.quarantine
        if not report.opens:
            raise _RefusedError(say.would_not_open(location))
    return report


def _launch(location: Path) -> None:
    """Launch the app in a logged step; after a restart nobody saw begin (`REOPEN_BEHIND`), without bringing it forward.

    Raises:
        _RefusedError: If `open` fails.
    """
    behind = ["-g"] if os.environ.get(REOPEN_BEHIND) == "1" else []
    with step("open", "launch", path=str(location)) as launched:
        result = subprocess.run(  # noqa: S603 - fixed system executable and the receipt-owned app path
            ["/usr/bin/open", *behind, str(location)], check=False, capture_output=True, text=True, timeout=30
        )
        if result.returncode:
            launched["returncode"] = result.returncode
            raise _RefusedError(say.open_failed(location))


class _RefusedError(Exception):
    """A step of opening the app failed; carries the two lines the person reads, which the step logs too."""

    def __init__(self, problem: say.Problem) -> None:
        super().__init__(problem.happened)
        self.problem = problem


def _say(error: Console, problem: say.Problem) -> NoReturn:
    """Print a failure's two lines and exit 1.

    Raises:
        typer.Exit: Always, with 1.
    """
    for line in problem.lines():
        error.print(line, markup=False)
    raise typer.Exit(1)


def _flavor_here(flavor: DesktopFlavor | None, error: Console) -> DesktopFlavor | None:
    """The flavor this platform installs (`platform_flavor`), or the one-line reason it can't.

    Raises:
        typer.Exit: If the other platform's app is asked for.
    """
    try:
        return platform_flavor(flavor)
    except HeinzelError as exc:
        error.print(str(exc), markup=False)
        raise typer.Exit(1) from exc


def desktop_group(kernel: "_head_view.HeadKernel", output: Console, error: Console) -> typer.Typer:
    """Build the app command group without loading installer code during CLI discovery."""
    app = typer.Typer(help="Manage the native Heinzel desktop app.", no_args_is_help=True)

    @app.command("install")
    def install(  # noqa: PLR0913, PLR0917 - one option per flag of the command
        keep_quarantine: Annotated[
            bool,
            typer.Option(
                "--keep-quarantine",
                help="Mark the app as downloaded so macOS asks once before the first open (Open Anyway in "
                "System Settings, Privacy & Security).",
            ),
        ] = False,
        replace: Annotated[
            bool,
            typer.Option(
                "--replace",
                help="Also replace a Heinzelmaennchen.app that hz app install did not install. It goes to the Trash "
                "once the verified copy is here; nothing is deleted.",
            ),
        ] = False,
        yes: Annotated[
            bool,
            typer.Option("--yes", "-y", help="Forget an earlier install whose app is gone, without asking."),
        ] = False,
        details: Annotated[bool, typer.Option("--details", help=_DETAILS_HELP)] = False,
        flavor: Annotated[
            DesktopFlavor | None,
            typer.Option("--flavor", parser=parse_flavor, metavar="<native|electron>", help=FLAVOR_HELP),
        ] = None,
        restart: Annotated[
            bool,
            typer.Option(
                "--restart",
                help="If the app is open and needs the update, quit it, install, and open it again. It waits up to "
                "20 seconds for the quit and never forces it: an app still open then is left open and the command "
                "ends with exit code 75. --flavor native always does this to an Electron app.",
            ),
        ] = False,
    ) -> None:
        """Install the desktop app for this version of Heinzel.

        Install or refresh the desktop app to match this hz version. Use `hz system update` to update Heinzel core
        and plugins. On a Mac this is the native app; an Electron app from an earlier version is replaced by it.

        Heinzel installs only an app that this project signed with its Apple Developer ID and that Apple
        notarized. It checks the download's origin and sha256 too, and by default does not quarantine the app.

        \f

        Raises:
            typer.Exit: If the app cannot be installed now.
        """  # noqa: D301 - Typer ends the help at a real form feed
        _install_app(
            kernel,
            output,
            error,
            keep_quarantine=keep_quarantine,
            replace=replace,
            yes=yes,
            details=details,
            flavor=_flavor_here(flavor, error),
            restart=restart,
        )

    _register_update(app, kernel, output, error)

    @app.command("open")
    def open_app(
        details: Annotated[bool, typer.Option("--details", help=_DETAILS_HELP)] = False,
        as_json: Annotated[bool, typer.Option("--json", help="Print the opened app's path as JSON on stdout.")] = False,
    ) -> None:
        """Open the desktop app, installing it first when it is not there yet.

        \f

        Raises:
            typer.Exit: If the app cannot be installed or would not open.
        """  # noqa: D301 - Typer ends the help at a real form feed
        location = _open_app(kernel, error if as_json else output, error, details=details)
        if as_json:
            output.print_json(data={"opened": str(location)})

    @app.command("doctor")
    def doctor(
        fix: Annotated[
            bool,
            typer.Option("--fix", help="Install a changed app again and remove the quarantine mark Heinzel added."),
        ] = False,
        as_json: Annotated[bool, typer.Option("--json", help="Print the state as JSON on stdout.")] = False,
    ) -> None:
        """Check whether macOS will open the installed desktop app, without launching it.

        \f

        Raises:
            typer.Exit: If the app is missing or macOS would refuse to open it.
        """  # noqa: D301 - Typer ends the help at a real form feed
        _doctor(output, error, fix=fix, as_json=as_json)

    @app.command("uninstall")
    def uninstall(details: Annotated[bool, typer.Option("--details", help=_DETAILS_HELP)] = False) -> None:
        """Remove the managed desktop app and keep your Heinzel profile.

        \f

        Raises:
            typer.Exit: If the app cannot be removed safely.
        """  # noqa: D301 - Typer ends the help at a real form feed
        _uninstall(output, error, details=details)

    @app.command("refresh", hidden=True)
    def refresh() -> None:
        """Refresh the managed app after an orderly native exit."""
        try:
            _refresh_after_exit(kernel)
        except (HeinzelError, OSError, SubprocessError) as exc:
            error.print(message(say.UPDATE_FAILED, str(exc)))

    return app


def _register_update(app: typer.Typer, kernel: "_head_view.HeadKernel", output: Console, error: Console) -> None:
    @app.command("update")
    def update(  # noqa: PLR0913 - one option per CLI flag
        *,
        keep_quarantine: Annotated[
            bool, typer.Option("--keep-quarantine", help="Keep the macOS quarantine mark.")
        ] = False,
        replace: Annotated[
            bool, typer.Option("--replace", help="Replacement requires hz app install --replace.")
        ] = False,
        yes: Annotated[
            bool, typer.Option("--yes", "-y", help="Compatibility flag; update never adopts an unmanaged app.")
        ] = False,
        details: Annotated[bool, typer.Option("--details", help=_DETAILS_HELP)] = False,
        flavor: Annotated[
            DesktopFlavor | None,
            typer.Option("--flavor", parser=parse_flavor, metavar="<native|electron>", help=FLAVOR_HELP),
        ] = None,
        restart: Annotated[
            bool, typer.Option("--restart", help="Quit and reopen an owned app that needs updating.")
        ] = False,
    ) -> None:
        """Update the managed desktop to this hz version; keep a newer desktop.

        Run hz app install first for an absent or unmanaged app. Use hz system update for core and plugins.
        An Electron app from an earlier version is replaced by the native one. An app that cannot quit is left
        unchanged.

        \f

        Raises:
            typer.Exit: If update is refused or deferred.
        """  # noqa: D301 - Typer ends the help at a real form feed
        from heinzel.heads._desktop_update import UpdateRestartDeferredError, update_desktop  # noqa: PLC0415 - explicit update only

        if replace:
            error.print("To replace or adopt an app, run hz app install --replace" + (" --yes" if yes else "") + ".")
            raise typer.Exit(2)
        if _build_without_app(output, error):
            return
        asked = _flavor_here(flavor, error)
        steps = StepReporter(error)
        opened: list[Path] = []

        def reopen(path: Path) -> None:
            _reopen(error, path)
            opened.append(path)

        try:
            state = update_desktop(
                __version__,
                desktop_executable(kernel),
                flavor=asked,
                restart=restart,
                keep_quarantine=keep_quarantine,
                reporter=steps,
                reopen=reopen,
            )
        except UpdateRestartDeferredError as exc:
            steps.close(complete=False)
            for line in (exc.problem or say.restart_deferred()).lines():
                error.print(line, markup=False)
            raise typer.Exit(RESTART_DEFERRED) from exc
        except (HeinzelError, OSError, SubprocessError, RuntimeError, ValueError) as exc:
            steps.close(complete=False)
            _fail(error, exc, say.UPDATE_FAILED, details=details)
        steps.close(complete=state == "updated")
        if opened and _first_start(error, opened[0]) is not None:
            raise typer.Exit(1)
        output.print(f"Desktop update target: {__version__}; result: {state}.", markup=False)
        if state == "deferred":
            raise typer.Exit(RESTART_DEFERRED)

"""Offline maintenance parsing before any built-in or external discovery: preview, confirmation, removal, summary.

A person at a terminal sees what goes and what stays and confirms before anything is stopped. Scripts, agents and
`--json` callers are never asked, as before; without `--yes` they get a notice that a later release requires it.
The preview is the scope of the removal and where the retained things are on this computer; the checks that guard the
removal run only when it does.
"""

import argparse
import json
import sys
from dataclasses import dataclass
from pathlib import Path

from heinzel import __version__
from heinzel.kernel import Config, HeinzelError, OfflineUninstall, Settings, boot
from heinzel.services.core._config_problem import at_start
from heinzel.services.install._reinstall_advice import LATEST_COMMAND, reinstall_advice, reinstall_command

REMOVED = (
    "the Heinzel tool with its plugins and the `hz` command",
    "the background services it owns: web server at login, daemon and calendar reminders",
    "its own copy of the release it came from, if it keeps one",
)
"""What `hz system uninstall` removes (ADR 0131); the removal itself verifies each before it touches it."""
KEPT_ELSEWHERE = ("agent skills", "the notifier app", "saved credentials in your keychain")
"""What stays and has no single folder to show."""
YES = frozenset({"y", "yes"})
YES_NOTICE = "From Heinzel 0.10, uninstalling without a terminal needs --yes; add it to your script now.\n"


@dataclass(frozen=True)
class Plan:
    """What the removal leaves on this computer, as far as it can be read without changing anything."""

    kept: tuple[tuple[str, Path], ...]
    desktop: Path | None
    reinstall: str = LATEST_COMMAND
    """The command that brings back an app that fits what stays, for the kept update channel."""

    def as_json(self) -> str:
        """The preview for scripts: the scope and the retained paths, nothing removed."""
        return json.dumps(
            {
                "dry_run": True,
                "removed": False,
                "would_remove": list(REMOVED),
                "kept": [{"what": what, "path": str(path)} for what, path in self.kept],
                "kept_elsewhere": list(KEPT_ELSEWHERE),
                "desktop_app": None if self.desktop is None else str(self.desktop),
                "reinstall": self.reinstall,
            },
            ensure_ascii=False,
        )


def _desktop() -> Path | None:
    """Where the managed desktop app is, or None: it is never removed here, so the person must hear about it."""
    try:
        from heinzel.heads._desktop_installation import desktop_location  # noqa: PLC0415 - only for the preview

        return desktop_location()
    except (HeinzelError, OSError, ImportError, ValueError):
        return None


def plan() -> Plan:
    """Read where the retained data, configuration and desktop app are; nothing is created, stopped or removed.

    Raises:
        HeinzelError: If the configuration cannot be read.
        OSError: If the configuration cannot be read.
        ValueError: If the configuration is invalid.
    """
    config = Config.load(Path.home())
    settings = config.settings(Settings, "hz")
    kept = [
        ("data", settings.data_dir),
        ("state and recovery history", settings.state_dir),
        ("logs", settings.log_dir),
        ("cache", settings.cache_dir),
        *(("configuration", file.path) for file in config.files if file.exists),
    ]
    return Plan(tuple(kept), _desktop(), reinstall_command(settings.update_channel, __version__))


def _desktop_before(desktop: Path) -> str:
    return (
        f"The desktop app at {desktop} is not removed and stops working without the tool. "
        "To remove it, run `hz app uninstall` first."
    )


def _desktop_after(desktop: Path) -> str:
    return f"The desktop app is still at {desktop} and no longer works. Move it to the Trash to remove it."


def _again(found: Plan | None) -> str:
    """How to come back; without a readable configuration the installer itself says which channel it needs."""
    command = reinstall_command(None, __version__) if found is None else found.reinstall
    more = reinstall_advice(__version__)
    return f"Install again any time with `{command}`." + (f"\n{more}" if more else "")


def _preview(found: Plan) -> str:
    lines = ["This removes:", *(f"  - {item}" for item in REMOVED), "This stays:"]
    lines += [f"  - {what}: {path}" for what, path in found.kept]
    lines += [f"  - {item}" for item in KEPT_ELSEWHERE]
    if found.desktop is not None:
        lines.append(_desktop_before(found.desktop))
    return "\n".join(lines) + "\n"


def _summary(message: str, found: Plan | None) -> str:
    lines = [message]
    if found is not None:
        lines += ["Kept:", *(f"  - {what}: {path}" for what, path in found.kept)]
        if found.desktop is not None:
            lines.append(_desktop_after(found.desktop))
    lines.append(_again(found))
    return "\n".join(lines) + "\n"


def _interactive() -> bool:
    try:
        return sys.stdin.isatty() and sys.stderr.isatty()
    except (AttributeError, ValueError):  # a closed or replaced stream is not a person
        return False


def _confirmed() -> bool:
    """Ask on the terminal; anything but yes, the end of input and Ctrl-C all mean no."""
    sys.stderr.write("Uninstall Heinzel now? [y/N] ")
    sys.stderr.flush()
    try:
        return sys.stdin.readline().strip().lower() in YES
    except KeyboardInterrupt:
        sys.stderr.write("\n")
        return False


def _show_recovery(command: str) -> None:
    sys.stderr.write(f"Offline recovery if interrupted: {command}\n")


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="hz system uninstall",
        description=(
            "Uninstall the verified Heinzel tool offline, stopping its owned services "
            "and keeping your data, configuration, agent skills and notifier. "
            "At a terminal it shows what goes and what stays and asks first."
        ),
    )
    parser.add_argument("--dry-run", action="store_true", help="Show what would be removed and kept; change nothing")
    parser.add_argument("-y", "--yes", action="store_true", help="Do not ask for confirmation at a terminal")
    parser.add_argument("--json", action="store_true", help="Print the observed result as JSON; never asks")
    parser.add_argument("--format", choices=("text", "json"), default=None, help="Output format; --json is json")
    return parser


def _read_plan() -> tuple[Plan | None, str]:
    try:
        return plan(), ""
    except (HeinzelError, OSError, ValueError) as error:  # a wrong setting too: named, without its value
        return None, " ".join(at_start(error))


def _dry_run(found: Plan | None, problem: str, *, as_json: bool) -> int:
    if found is None:
        sys.stderr.write(f"The preview could not read your configuration; nothing was changed. {problem}\n")
        return 1
    sys.stdout.write(
        found.as_json() + "\n" if as_json else _preview(found) + _again(found) + "\nNothing was changed.\n"
    )
    return 0


def main(arguments: list[str]) -> int:
    """Parse help and invalid arguments first, then select only the trusted built-in maintenance port."""
    args = _parser().parse_args(arguments)
    as_json = args.json or args.format == "json"
    # A plain `--json` removal reads nothing extra and prints exactly the observed result, as scripts rely on.
    found, problem = (None, "") if as_json and not args.dry_run else _read_plan()
    if args.dry_run:
        return _dry_run(found, problem, as_json=as_json)
    if not as_json and not args.yes and _interactive():
        sys.stderr.write(_preview(found) if found is not None else "This removes the Heinzel tool and its services.\n")
        if not _confirmed():
            sys.stderr.write("Nothing was removed.\n")
            return 1
    elif not args.yes and (as_json or not _interactive()):
        sys.stderr.write(YES_NOTICE)
    from heinzel.heads import _desktop_kept  # noqa: PLC0415 - now: the removal takes hz's own files away

    try:
        kernel = boot(builtin_only=True, cwd=Path.home(), maintenance=True)
        service = kernel.resolve_builtin_service(OfflineUninstall, "system")
        result = service.uninstall(on_recovery=_show_recovery)
    except (HeinzelError, OSError, ValueError) as error:
        sys.stderr.write(f"Heinzel was not fully uninstalled. {error}\n")
        return 1
    _desktop_kept.forget()  # a download, up to 256 MB, nobody needs any more
    sys.stdout.write(result.model_dump_json() + "\n" if as_json else _summary(result.message, found))
    return 0

"""Which part of the selected standard installation fails verification, in words with its fix.

The web service changes its OS integration only for a verified installation: a uv tool, unchanged since its last
verified state, whose `hz` entry point is the tool's own, with its verified uv. A refusal names the part that failed.
"""

from pathlib import Path

from heinzel import HeinzelError, __version__
from heinzel.kernel import Installation
from heinzel.kernel.install._offline_uv import verified_installed_path
from heinzel.services.install._reinstall_advice import repair_command

STARTUP_PENDING = ".heinzel-startup-pending"


def _reinstall() -> str:
    return f"Reinstall the standard app with `{repair_command(__version__, launcher=True)}`"


def _changed(prefix: Path) -> str:
    """Why the tool does not match its last verified state: an unfinished change, or a change outside hz."""
    if (prefix / STARTUP_PENDING).exists() or (prefix / STARTUP_PENDING).is_symlink():
        return (
            "an installation change is unfinished. Run `hz system update` to finish it "
            "(or `hz system doctor` to see what holds it)"
        )
    return (
        f"the installed tool in {prefix} differs from the state hz last verified (it was changed outside hz, "
        f"for example by `uv tool` by hand). {_reinstall()}"
    )


def unverified_part(installation: Installation, executable: Path, uv: Path) -> str | None:
    """The first part of the installation that fails verification, with its fix; None when every part holds."""
    prefix = installation.prefix
    if not installation.is_tool:
        return f"hz does not run from a uv tool installation (no uv receipt in {prefix}). {_reinstall()}"
    if not installation.startup_state_matches():
        return _changed(prefix)
    try:
        same = executable.samefile(prefix / "bin/hz")
    except OSError:
        same = False
    if not same:
        return f"{executable} is not this installation's hz ({prefix / 'bin/hz'}). {_reinstall()}"
    try:
        verified = verified_installed_path(prefix)
    except (OSError, HeinzelError) as exc:
        return f"the installation's uv could not be verified ({exc}). {_reinstall()}"
    if verified != uv:
        return f"the installation's uv is {verified}, not {uv}. {_reinstall()}"
    return None


class InstallationVerifier:
    """The web service's `verify` callable: True when every part holds; `explain()` names the first that does not.

    One callable, not a new constructor argument: during an update the running process keeps its imported
    `WebService` while this module loads from the new installation, so the factory passes only what every version takes.
    """

    def __init__(self, installation: Installation, executable: Path, uv: Path) -> None:
        """Verify `installation`, whose `hz` entry point is `executable`, against its verified `uv`."""
        self.installation, self.executable, self.uv = installation, executable, uv

    def __call__(self) -> bool:
        """Whether every part of the installation holds."""
        return self.explain() is None

    def explain(self) -> str | None:
        """The first part that fails verification, with its fix; None when every part holds."""
        return unverified_part(self.installation, self.executable, self.uv)

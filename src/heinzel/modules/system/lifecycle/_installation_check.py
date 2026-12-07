"""Which part of the selected standard installation fails verification, in words with its fix.

The web service changes its OS integration only for a verified installation: a uv tool, unchanged since its last
verified state, whose `hz` entry point is the tool's own, with its verified uv. A refusal names the part that failed.
"""

from pathlib import Path

from heinzel import HeinzelError
from heinzel.kernel import Installation
from heinzel.kernel.install._offline_uv import verified_installed_path

STARTUP_PENDING = ".heinzel-startup-pending"
REINSTALL = "Reinstall the standard app with `uvx heinzel@latest`"


def _changed(prefix: Path) -> str:
    """Why the tool does not match its last verified state: an unfinished change, or a change outside hz."""
    if (prefix / STARTUP_PENDING).exists() or (prefix / STARTUP_PENDING).is_symlink():
        return (
            "an installation change is unfinished. Run `hz system update` to finish it "
            "(or `hz system doctor` to see what holds it)"
        )
    return (
        f"the installed tool in {prefix} differs from the state hz last verified (it was changed outside hz, "
        f"for example by `uv tool` by hand). {REINSTALL}"
    )


def unverified_part(installation: Installation, executable: Path, uv: Path) -> str | None:
    """The first part of the installation that fails verification, with its fix; None when every part holds."""
    prefix = installation.prefix
    if not installation.is_tool:
        return f"hz does not run from a uv tool installation (no uv receipt in {prefix}). {REINSTALL}"
    if not installation.startup_state_matches():
        return _changed(prefix)
    try:
        same = executable.samefile(prefix / "bin/hz")
    except OSError:
        same = False
    if not same:
        return f"{executable} is not this installation's hz ({prefix / 'bin/hz'}). {REINSTALL}"
    try:
        verified = verified_installed_path(prefix)
    except (OSError, HeinzelError) as exc:
        return f"the installation's uv could not be verified ({exc}). {REINSTALL}"
    if verified != uv:
        return f"the installation's uv is {verified}, not {uv}. {REINSTALL}"
    return None

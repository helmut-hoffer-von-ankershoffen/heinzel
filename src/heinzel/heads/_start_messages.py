"""The words of the one-command start (`uvx heinzel@latest`): two-line failures and the shared status lines.

An error the person sees is two lines: what happened, then the one command that fixes it. Internal names stay out.

The app's name and the banned-word list come from `_desktop_messages`, which `hz app install` shares; nothing is copied.
"""

from heinzel import __version__
from heinzel.heads._desktop_messages import APP, BANNED_WORDS, MAX_LINE
from heinzel.services.install._reinstall_advice import repair_command

__all__ = ["BANNED_WORDS", "FAILURES", "MAX_LINE"]

APP_QUESTION = "Install the desktop app too? ({location})"
APP_UNSUPPORTED = "The desktop app runs on Apple silicon Macs; the web app opens instead."
APP_INSTALLED = "Installed  {path}"
RUNNING_APP = f"{APP} is running: the desktop app is open. Say hello in the chat; hz app open opens it again."
RUNNING_WEB = f"{APP} is running: it opens in your browser. Say hello in the chat."
RUNNING_BACKGROUND = f"{APP} is running. Run hz ui open to open it."

APP_DOWNLOAD_FAILED = (
    f"The desktop app could not be installed, so {APP} opens in your browser.\nRun hz app install later to try again."
)
SERVICE_NOT_STARTED = (
    f"The background service did not start, so {APP} is not running after login yet.\n"
    "Run hz system daemon status (or hz ui status), then run uvx heinzel@latest again."
)
DOCTOR_PROBLEM = (
    f"{APP} is installed, but hz system doctor reports a problem.\n"
    "Run hz system doctor; uvx heinzel@latest opens the app once it is green."
)
INTERRUPTED = "Stopped. What finished stays; {command} continues."
NO_USABLE_APP = "Installation did not leave a usable standard app. Retry `{command}`."
NOT_STARTED = "Heinzel could not start. Check your uv installation and connection, then retry `{command}`."
PROFILE_OVER_CHANGE = (
    "An installation change ended without finishing. Run `{command}` without HZ_APP_PROFILE: "
    "the latest standard app finishes it."
)
UNVERIFIED = "hz is installed but could not be verified.\nRun hz system doctor."
KEPT_PLUGINS = (
    "An installation change ended without finishing, and the latest standard app would replace newer or explicitly "
    "selected plugins ({plugins}). Nothing was changed. To finish the change with the standard plugins, run "
    "`{command}`."
)
"""The refusal that keeps a person's own plugins; the caller fills in their names and the fitting installer."""

FAILURES = (APP_DOWNLOAD_FAILED, SERVICE_NOT_STARTED, DOCTOR_PROBLEM, INTERRUPTED, UNVERIFIED)


def with_start_command(message: str) -> str:
    """`message` with the command that starts Heinzel again and fits this computer's channel and kept data."""
    return message.format(command=repair_command(__version__, launcher=True))

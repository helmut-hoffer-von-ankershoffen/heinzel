"""A turn never begins on the files of another hz than the one that runs: it waits for the restart.

Another process may replace the files beneath a running hz, as `hz system update` does beneath the web server. The first
turn after that would load its parts from the new files, beside the older classes this process holds, and end somewhere
in the middle: nobody can say then what it had done, and what the person writes later waits behind it for ever. So
nothing begins. The question stays in the chat as sent, this process asks for its restart (`_replaced_files`), and the
hz that starts answers it (`_taken_up.py`).

A process that loaded all of hz before it replaced the files itself goes on: it needs nothing from them. An hz before
0.9.99rc40 has no `_replaced_files` in memory, so the new one is asked here, and that one takes the new files for its
own. There the version that runs tells it; the person hears that hz has to be started again, and the question waits.

A file of its own, which no published hz has loaded (ADR 0180).
"""

from importlib.metadata import PackageNotFoundError, version

import heinzel
from heinzel.services.install import _replaced_files


def require_own_files() -> None:
    """Refuse to go on in a process whose files were replaced beneath it, and have it restarted.

    Raises:
        RestartingError: Then; the text says what happens next.
    """
    if (_replaced_files.replaced() or _another_is_installed()) and not _replaced_files._loaded:  # noqa: SLF001 # pyright: ignore[reportPrivateUsage] - the older module in memory has no other word for it
        _replaced_files.notice()
        raise _replaced_files.RestartingError


def _another_is_installed() -> bool:
    """Whether the installed version is not the one that runs; never for a checkout."""
    try:
        return bool(_replaced_files.files().installed) and version("heinzel") != heinzel.__version__
    except PackageNotFoundError:  # halfway through an update
        return True


__all__ = ["require_own_files"]

"""Who takes pictures of the person's pages: the person, or a program they started themselves.

A page shows everything the person may see, so a picture is a way to read it. hz keeps what reads for the person from a
Heinzel by where a command exists: a Heinzel has the tools of the MCP head and no shell, so `hz shot` is on the command
line alone (`agents="never"`). A plugin's code runs inside hz and could call the operation: it is not the person at the
command line and is refused by that. It could also start `hz` as a program, so one that a service of hz started is
refused too, unless a terminal lies between them: hz's own terminal panel is the person's.
"""

from collections.abc import Callable, Iterable
from itertools import pairwise

import psutil

from heinzel import CurrentUser, HeinzelError

NOT_YOU = "Only you take pictures of your pages, with `hz shot PAGE` in a terminal or from a program you started."
SERVICES = frozenset(
    {
        ("daemon", "serve"),
        ("daemon", "tick"),
        ("daemon", "run-job"),  # a session of its own: the service above it may have gone
        ("serve", "api"),
        ("serve", "daemon"),
        ("serve", "mcp"),
        ("mcp", "serve"),
        ("ui", "serve"),
    }
)
"""Two words that follow each other in the command of what hz runs for the person: its services and their jobs."""


def require_person(user: CurrentUser) -> None:
    """Refuse a call that did not come from the command line.

    Raises:
        HeinzelError: If it came from inside hz: a job, a plugin or another head.
    """
    try:
        from_cli = user.context().authentication == "cli"
    except HeinzelError:
        from_cli = False
    if not from_cli:
        raise HeinzelError(NOT_YOU)


def require_no_service(server: int | None, processes: Callable[[], Iterable[psutil.Process]] | None = None) -> None:
    """Refuse a command that one of hz's own services started without a terminal; `server` is the web server's process.

    Raises:
        HeinzelError: If a service of hz is above this process with no terminal between them.
    """
    for process in (processes or _chain)():
        try:
            if process.pid == server or _service(process.cmdline()):
                raise HeinzelError(NOT_YOU)
            if process.terminal():
                return
        except psutil.Error:  # another user's process, or one that just ended: no service of this person's hz
            continue


def _chain() -> list[psutil.Process]:
    own = psutil.Process()
    return [own, *own.parents()]


def _service(command: list[str]) -> bool:
    words = [word for word in command if not word.startswith("-")]
    return any(pair in SERVICES for pair in pairwise(words)) and any(
        "heinzel" in word or word.rsplit("/", 1)[-1] == "hz" for word in words
    )

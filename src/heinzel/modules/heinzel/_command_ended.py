"""Tells a Heinzel that a command of it has ended in the background; private, no command of its own (ADR 0224).

The keeper of such a command becomes this program once it has written down the end. It runs
`python -P -m heinzel.modules.heinzel._command_ended SESSION COMMAND` with the environment of the hz that started the
command, so the profile, the home and the state folder are the same.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._command_ending",
    "heinzel.modules.heinzel._command_wakes",
    "heinzel.modules.heinzel._command_words",
    "heinzel.modules.heinzel._commands",
    "heinzel.modules.heinzel._session_crud",
    "heinzel.modules.heinzel._two_places",
]

import logging
import re
import sys
from pathlib import Path
from typing import TYPE_CHECKING, Final

from heinzel import CurrentUser, HeinzelError
from heinzel.kernel import boot
from heinzel.kernel._logging import get_logger, log_event
from heinzel.kernel.ai._agent_writes import Caller, calling
from heinzel.modules.heinzel._command_ending import FOLDER
from heinzel.modules.heinzel._command_wakes import wake
from heinzel.modules.heinzel._command_words import woken
from heinzel.modules.heinzel._commands import TOLD, Commands
from heinzel.modules.heinzel._session_crud import SessionCrud
from heinzel.modules.heinzel._two_places import led_from_outside
from heinzel.services.core._error_kind import broke

if TYPE_CHECKING:
    from collections.abc import Iterable

    from heinzel import Kernel
    from heinzel.modules.heinzel._command_models import Command

_EVENTS = get_logger("heinzel.commands")
_VALID: Final = re.compile(r"hz-[0-9A-HJKMNP-TV-Z]{26} c-[0-9a-z]{10}")


def tell(kernel: "Kernel", session: str, command: str) -> bool:
    """Note what the command changed, and wake its Heinzel; whether this was the one to tell it.

    Raises:
        HeinzelError: If there is no such command.
    """
    commands = Commands(kernel, kernel.resolve(SessionCrud), session)
    known = commands.get(command)
    if known.ended is None:
        return False
    # Before it counts as told: if the records can't be read now, somebody can still tell it.
    outside = known.about.outside > 0 or (
        known.later and led_from_outside(kernel.resolve(SessionCrud), session, known.about.turn)
    )
    if not commands.tell(command):
        return False
    changes = commands.note(known.about)
    if not known.later or known.ended.how in {"stopped", "retired", "off", "offline"}:
        return True  # an answer was waiting for it, or whoever stopped it knows
    about = commands.get(command).about  # its mark may have gone up
    text = woken(about, known.ended, commands.printed(about), changes)
    wake(kernel, session, text, outside=outside or about.outside > 0, private=about.read, mark=command)
    return True


def untold(kernel: "Kernel", crud: SessionCrud) -> list["Command"]:
    """The commands in the background that were cut off, and whose Heinzel has not heard of it yet."""
    folder = kernel.settings.state_dir.resolve() / FOLDER
    return [
        each.about
        for each in Commands(kernel, crud, "").everybodys()
        if each.later and each.ended and each.ended.how == "restarted" and not each.is_old()
        if not (folder / each.about.session / each.about.id / TOLD).exists()
    ]


def tell_cut_off(kernel: "Kernel", crud: SessionCrud, cut: "Iterable[Command]") -> None:
    """Tell of those just cut off and those left untold; one that can't be told now holds up no other."""
    for each in {about.id: about for about in (*cut, *untold(kernel, crud))}.values():
        try:
            tell(kernel, each.session, each.id)
        except (HeinzelError, OSError) as exc:
            _not_told(exc)


def _not_told(exc: Exception) -> None:
    log_event(_EVENTS, "heinzel.command.end_not_told", level=logging.ERROR, error=broke(exc))


def main(argv: list[str]) -> int:
    """Tell of one command; 2 for arguments that aren't a Heinzel and a command."""
    if len(argv) != 2 or _VALID.fullmatch(" ".join(argv)) is None:  # noqa: PLR2004 - the two
        return 2
    try:
        kernel = boot(cwd=Path.home())  # the background service's own folder
        with kernel.resolve(CurrentUser).local("daemon"), calling(Caller("daemon", "tick")):
            tell(kernel, *argv)
    except (HeinzelError, OSError) as exc:
        _not_told(exc)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

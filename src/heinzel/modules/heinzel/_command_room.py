"""What may run beside what, how many at once, and which folders touch each other (ADR 0224).

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._command_models",
]

from pathlib import Path
from typing import TYPE_CHECKING

from heinzel import HeinzelError
from heinzel.modules.heinzel._command_models import OF_ALL, OF_ONE

if TYPE_CHECKING:
    from collections.abc import Iterable

    from heinzel.modules.heinzel._commands import Known, Running


def apart(going: "Iterable[Known]", *, network: bool, private: bool) -> None:
    """Never let one that reaches the network run beside one that may put private things into the shared folder.

    What a command must not see is settled when it starts, and the other one could write there after that.

    Raises:
        HeinzelError: If such a one runs.
    """
    for each in going:
        theirs = each.about
        if (network and theirs.private and (theirs.lost or not theirs.network)) or (
            theirs.network and not network and private
        ):
            has = "sees private or marked things" if network else "has the network"
            msg = (
                f"“{theirs.name}” still runs and {has}, and the two may not run at the same time. Wait until it "
                "has ended, then try again"
            )
            raise HeinzelError(msg)


def room(going: "Iterable[Known]", started: "Iterable[Running]", session: str) -> None:
    """Hold to the limits of the background.

    Raises:
        HeinzelError: If it is full.
    """
    of = [each.about.session for each in going if each.later and each.ended is None]
    of += [each.about.session for each in started if each.about is not None and each.asked.background]
    if of.count(session) >= OF_ONE:
        msg = f"{OF_ONE} of yours run in the background already, and that is the most; stop one first, or wait"
        raise HeinzelError(msg)
    if len(of) >= OF_ALL:
        msg = f"{OF_ALL} commands run in the background on this Mac already, and that is the most; try it later"
        raise HeinzelError(msg)


def paths(*folders: str) -> list[Path]:
    return [Path(each) for each in folders if each]


def meets(folder: Path, others: "Iterable[Path]") -> bool:
    """Whether one of these lies in the folder, or it in one of them."""
    return any(folder.is_relative_to(each) or each.is_relative_to(folder) for each in others)


__all__ = ["apart", "meets", "paths", "room"]

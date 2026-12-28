"""The one command that is asked before a run of a job begins (ADR 0194).

It runs where every command of the run would and in the same fence (ADR 0224), without the network, with the job's
fixed words, and for a minute at most. No AI has been asked by then, so a no costs nothing. Where it can't be asked,
the run is left out as well: whoever wanted it asked did not want the run without it.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._command_may",
    "heinzel.modules.heinzel._command_models",
    "heinzel.modules.heinzel._command_words",
    "heinzel.modules.heinzel._job_setup",
]

from typing import TYPE_CHECKING, Final

from heinzel import HeinzelError
from heinzel.modules.heinzel._command_may import Turn
from heinzel.modules.heinzel._command_models import Asked
from heinzel.modules.heinzel._command_words import both_ends
from heinzel.modules.heinzel._job_setup import setup_of

if TYPE_CHECKING:
    from collections.abc import Callable

    from heinzel.modules.heinzel._command_models import Ended
    from heinzel.modules.heinzel._commands import Commands
    from heinzel.modules.heinzel._job_models import HeinzelJob

NAME: Final = "May this run begin?"
_MOST: Final = 300
"""How many characters of its answer stand in the reason."""
_PATIENCE: Final = 75.0
"""Seconds until hz ends it itself, should its keeper not have done so after a minute."""


def no_to(hands: "Commands | None", command: str, ends: "Callable[[], bool]") -> str:
    """Why this run shall not begin, for its person; empty when it may. `hands`: None where no command can run.

    `ends`: whether hz is about to stop; it raises when the person ended the run. Both end the command (`_job_stop`).

    Raises:
        HeinzelError: If hz is about to stop, or the person ended the run.
    """

    def over() -> bool:
        try:
            return ends()
        except HeinzelError:
            return True

    if hands is None:
        return "It was left out: a command has to be asked before each run, and commands are off on this computer."
    try:
        [asked] = hands.start([Asked(name=NAME, command=command, minutes=1)], Turn())
        why = asked.problem
    except HeinzelError as exc:
        asked, why = None, str(exc)
    if asked is None or asked.about is None:
        return f"It was left out: the command that is asked first did not run. {why.rstrip('.')}."
    hands.wait([asked], over, _PATIENCE)
    ended = asked.ended or hands.stop(asked.about.id)
    if ends():
        msg = "hz was stopped during this run"
        raise HeinzelError(msg)
    return "" if ended.well else _its_no(hands, asked.about.id, ended)


def no_to_job(hands: "Commands | None", job: "HeinzelJob", ends: "Callable[[], bool]") -> str:
    """The same for the command this job names, with the hands of its run; empty for a job that names none."""
    setup = setup_of(job)
    return no_to(hands, setup.ask_first, ends) if setup is not None and setup.ask_first else ""


def _its_no(hands: "Commands", command: str, ended: "Ended") -> str:
    if ended.how != "ended":
        return f"It was left out: the command that is asked first gave no answer; it {ended.words()}."
    # What may hold a stranger's words or private data never goes into the chat; the list of commands has it.
    about = hands.get(command).about
    said = "" if about.outside or about.read else " ".join(both_ends(hands.printed(about), _MOST)[0].split())
    said = said if len(said) <= _MOST else f"{said[: _MOST - 1].rstrip()}…"
    return f"It was left out: the command that is asked first said no{f': “{said}”' if said else ''}."


__all__ = ["NAME", "no_to", "no_to_job"]

"""Where the figures of process activity come from, in words for the (i) beside them (`About`).

Written from the code that counts them: the sampler (`services.core._activity`) and the process table (`_compute`).
"""

from datetime import datetime

from pydantic import Field

from heinzel import About
from heinzel.spec._activity import WindowSeconds
from heinzel.spec._model import BaseModel

_WATCHED = "Heinzel looks at its own work as it runs, up to ten times a second."
_TOTAL_ONLY = "This computer only tells the total, which is split evenly among the work found running."


class ActivityAbout(BaseModel):
    """What each part of process activity counts and leaves out, for the app, the terminal and agents."""

    work: About = Field(description="Where the CPU time goes: the kinds of work and their shares.")
    work_estimated: About = Field(description="The same for a process whose sampler says its shares are estimated.")
    heads: About = Field(description="Who asked: the shares by the way the work came in.")
    process: About = Field(description="The process itself: its child processes, threads and memory.")
    compute: About = Field(description="Compute by kind: everything Heinzel runs.")


def last(seconds: int) -> str:
    """`60` as `last minute`, `300` as `last 5 minutes`, `3600` as `last hour`."""
    named = {60: "last minute", 3600: "last hour"}
    return named.get(seconds, f"last {seconds // 60} minutes")


def activity_about(window: WindowSeconds, *, averaged: bool, read_at: datetime) -> ActivityAbout:
    """The words for one window.

    Args:
        window: The window the figures cover, in seconds.
        averaged: Whether compute by kind took some programs' average since they started (`ComputeBreakdown`).
        read_at: When the computer's list of programs was read; the sampler's own time is each process's.
    """
    work = About(
        where=_WATCHED,
        what=f"How busy one core was kept in the {last(window)}, and each kind of work's part of that time.",
        how="At each look, the time just used goes to the work found running, or else to “Native code”.",
        missing="Programs that Heinzel started, except those of its scheduled jobs.",
    )
    return ActivityAbout(
        work=work,
        work_estimated=work.model_copy(update={"how": _TOTAL_ONLY}),
        heads=About(
            where=_WATCHED,
            what="How the work was asked for: in the app, by a schedule, in a terminal or by another program.",
            how=f"Each part is its share of all the processor time this program used in the {last(window)}.",
            missing="Work that nobody asked for, so the parts may add up to less than 100%.",
        ),
        process=About(
            where="The computer's own list of running programs.",
            what="This program's threads, the programs it has started and the memory it holds itself, as of now.",
            missing="The memory of the programs it has started.",
            read_at=read_at,
        ),
        compute=About(
            where="The computer's own record of the processor time each program has used.",
            what=f"Processor time of Heinzel, its Mac app and every program they started, in the {last(window)}.",
            how="A program Heinzel had not looked at before is estimated from its average since it started."
            if averaged
            else f"The difference between now and Heinzel's first look at these programs in the {last(window)}.",
            missing="Programs that have already ended, and Heinzel open in an ordinary browser.",
            read_at=read_at,
        ),
    )


__all__ = ["ActivityAbout", "activity_about", "last"]

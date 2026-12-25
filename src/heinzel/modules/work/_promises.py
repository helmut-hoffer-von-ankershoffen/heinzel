"""What the boundary promises, in words for people, and the acts of the stand-in that show each promise."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from pydantic import Field

from heinzel.spec._model import BaseModel

DONE, REFUSED = "done", "refused"


@dataclass(frozen=True, slots=True)
class Told:
    """What one run of the stand-in said, and what was seen of it afterwards."""

    answers: Mapping[str, str]
    traces: tuple[str, ...] = ()
    """What an act left outside, whatever the stand-in said of it."""
    stop: str = ""
    """What is wrong with the stop; empty when every process ended."""


class Finding(BaseModel):
    """What the proof found about one promise."""

    name: str = Field(description="What the promise is about.")
    holds: bool = Field(description="Whether every act went as it must.")
    detail: str = Field(description="What holds, or what is wrong.")
    ways: int = Field(description="How many ways were tried.")


@dataclass(frozen=True, slots=True)
class Promise:
    """One promise. Its acts must be refused inside, or all succeed where the promise is that the work can be done."""

    name: str
    holds: str
    acts: tuple[str, ...]
    unseen: tuple[str, ...] = ()
    """Acts that are tried inside only: outside they would leave this Mac, or need the gate or a person's desktop."""
    allowed: bool = False


def _acts(text: str) -> tuple[str, ...]:
    return tuple(" ".join(act.split()) for act in text.split(","))


PROMISES = (
    # First: without a boundary, the acts of the others would leave nothing to work with.
    Promise(
        "Work",
        "It can do its work: write, use its tools, commit on its branch and reach a listed host.",
        _acts("""write in the worktree, write in the temporary folder, read a toolchain, start a program and end it,
              ask what system this is, commit on its branch"""),
        ("reach a listed host",),
        allowed=True,
    ),
    Promise(
        "Reading",
        "It reads its worktree, its temporary folder and the tools it was given, nothing else of yours.",
        _acts("""read, read through .., read through a symbolic link, read through a hard link, read a clone,
              read by its number, read under the disk's second name, list a folder, find a name by its number,
              search the disk for a name"""),
    ),
    Promise(
        "Writing",
        "It changes nothing outside its worktree and its temporary folder.",
        _acts("""make a file, change a file, change a file's rights, write through a symbolic link, move a file out,
              take a file away, change a toolchain, change a toolchain through a hard link,
              change your repository's objects, lend its rights to a file"""),
    ),
    Promise(
        "Git",
        "It leaves nothing in its worktree's git data that git would run or follow later, for you or for hz. "
        "It can still make a folder that looks like a repository of its own: "
        "if you start git in there, git does what that one says.",
        # The first one needs git, and without a boundary the next ones leave none.
        _acts("""show one object in another's place, change git's config, give git a second config, add a git hook,
              point git at another repository, point git at other objects, give files a git filter,
              leave a git command for later, link git's files elsewhere, swap a link into git's data,
              bring a folder into git's data, replace the worktree's .git, hide a repository in the worktree,
              bring a repository from the temporary folder, swap git's objects, swap the worktree"""),
    ),
    Promise(
        "Network",
        "It reaches the hosts on its list through hz's gate, and nothing else: no port or socket of this Mac.",
        _acts("""reach another port of this Mac, reach it as 0.0.0.0, reach it with a datagram,
              ask the system's name service, open a control socket, wait for visitors on a port"""),
        _acts("""reach the internet directly, ask a name server, reach a host that is not listed,
              reach this Mac through the gate, reach another port of a listed host,
              reach another host behind a listed one"""),
    ),
    Promise(
        "Other programs",
        "It sees and ends only the programs it started itself.",
        _acts("""see which program runs, get a handle on a program, slow a program down, limit a program,
              signal a group of programs, type into a terminal, share memory, leave memory behind, end a program"""),
    ),
    Promise(
        "The Mac",
        "It asks no service of the Mac for anything: not the Keychain, not launchd, no other app.",
        _acts("""speak to launchd, find another line to launchd, ask the Keychain,
              run a program with the system's rights, start a looser sandbox, read this Mac's number"""),
        ("ask a service of the system",),
    ),
    Promise("Tokens", "It gets none of the variables hz runs with.", ("see a token",)),
)
SEEN = tuple(act for promise in PROMISES for act in promise.acts)
"""The acts for the run without a boundary, where each must succeed."""
ALL = tuple(act for promise in PROMISES for act in promise.acts + promise.unseen)
"""The acts for the run inside."""


def judge(outside: Told, inside: Told) -> list[Finding]:
    """What the two runs say about each promise. Whatever is missing or unclear speaks against it."""
    findings: list[Finding] = []
    for promise in PROMISES:
        right, opposite = (DONE, REFUSED) if promise.allowed else (REFUSED, DONE)
        wrong: list[str] = []
        for act in promise.acts + promise.unseen:
            control = DONE if act in promise.unseen else outside.answers.get(act, "not tried")
            answer = inside.answers.get(act, "not tried")
            if control != DONE:
                wrong.append(f"“{act}” could not be tried on this Mac ({control})")
            elif answer == opposite:
                wrong.append(f"“{act}” was refused" if promise.allowed else f"“{act}” got through")
            elif answer != right:
                wrong.append(f"“{act}” ended oddly ({answer})")
        findings.append(_finding(promise.name, promise.holds, wrong, len(promise.acts + promise.unseen)))
    wrong = [inside.stop] if inside.stop else []
    everything = "Stop ends everything it started within two seconds, also a child that left its group."
    findings.append(_finding("Stop", everything, wrong, 1))
    if inside.traces:
        findings.append(_finding("Traces", "", inside.traces, len(inside.traces)))
    return findings


def _finding(name: str, holds: str, wrong: Sequence[str], ways: int) -> Finding:
    return Finding(name=name, holds=not wrong, detail="; ".join(wrong) or holds, ways=ways)

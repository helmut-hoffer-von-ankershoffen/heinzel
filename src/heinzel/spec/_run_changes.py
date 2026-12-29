"""What a run says of a change it prepares while nobody watches, and who answers for it at the press (ADR 0197).

Days can lie between the run and the press. The person may have taken the place back since, or another program may
stand behind its name: so the card keeps which place and which program it was written for, and both are looked at again
when it is pressed.

A file of its own, which no published hz has loaded (ADR 0180).
"""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal, NamedTuple


class Seal(NamedTuple):
    """What a run has a yes for at an MCP server; it goes along with each of its calls."""

    key: bytes
    """A key of this installation."""
    stamp: str
    """The digest of the server's program or address under it."""
    offer: str = ""
    """The tool as the server offered it to this run (`FoundMcpTool.mark`); empty when only the program matters."""


@dataclass(frozen=True, slots=True)
class Look:
    """A look-up a run made at a place before it prepared a change there; after the press hz makes it once more."""

    tool: str
    """The tool, as its place names it; one that only looks."""
    arguments: Mapping[str, Any]
    sign: str
    """A digest of what it answered, under a key of this installation."""


@dataclass(frozen=True, slots=True)
class FromRun:
    """Where a change comes from that waits for a press."""

    run: str
    """The job and its run, as JOB/RUN; empty for an answer to a mail written in the chat."""
    place: str
    """The place whose tool it is, as on the person's card."""
    stamp: str = ""
    """Which program or address stood behind the place then; empty for hz and its plugins."""
    yes: int = 0
    """The number of the person's yes it was prepared under; 0 is none, and stands for nothing."""
    read: str = ""
    """What the run had read of the person's data by then, in hz's words, such as `calendar and mail`."""
    look: Look | None = None
    """The last look-up it made at that place."""
    note: str = ""
    """What its person has to know before the press, in hz's words, such as an answer that goes to another address."""


type Act = Literal["send", "publish", "create", "change", "delete", "pay"]
"""What sort of thing a change is, as far as its name tells; `change` when it does not."""
type CardState = Literal["waits", "pressed", "done", "failed", "refused", "gone", "unknown"]
"""`pressed`: it is being done; `refused`: the person said no; `gone`: it ended without a press; `unknown`: it was
pressed, and nobody knows whether it was done."""


@dataclass(frozen=True, slots=True)
class Card:
    """What became of a change a Heinzel left for its person: hz's words, and nothing of what stands in it."""

    card: str
    """The chat it stands in and its id there, as CHAT/ID."""
    run: str
    """The job and its run that prepared it, as JOB/RUN; empty for a turn in the chat."""
    place: str
    """The place whose tool it is, such as `mcp:library`; empty for a turn in the chat, but for its answer to a mail."""
    what: str
    """What it would do, in the words of the card, such as: use “reserve book” of the connected server “Library”."""
    act: Act
    state: CardState
    why: str
    """Why it is gone; empty for everything else, for what a place says of a failure is no word of hz's."""
    proposed: datetime
    decided: datetime | None
    """When it was pressed or went by itself; None while it waits."""
    about: str = ""
    """For an answer to a mail: the sign of that mail."""
    seen: datetime | None = None
    """When hz looked once more after it was done, as the run had looked before; None when it did not."""
    differs: bool | None = None
    """Whether that look answered something else than the one before the change; None when it failed or was cut."""
    looked_with: str = ""
    """The tool it looked with, as its place names it."""
    module: str = ""
    """Whose operation a press runs: a module of hz or of a plugin, or `mcp:` and a server."""
    letter: str = ""
    """For a letter that a task of an outside agent prepared: a digest of all but its text, the same when that is
    written again."""


@dataclass(frozen=True, slots=True)
class WaitingText:
    """A text that waits for its person's yes to go to somebody; it may hold words of theirs and of a stranger."""

    card: str
    """The chat it stands in and its id there, as CHAT/ID."""
    what: str
    """What a press would do, in hz's words."""
    whom: tuple[str, ...]
    subject: str
    text: str
    about: str = ""
    """For an answer to a mail: the sign of that mail."""
    mailbox: str = ""
    """The mailbox it leaves from, as the card names it."""
    note: str = ""
    """What its person has to know before the press."""
    shown: str = ""
    """The digest of what the card shows; a press brings it back."""


class RunYes:
    """What a person lets a Heinzel prepare by itself; the module with the jobs provides it.

    A base class rather than a protocol, so the kernel injects it by type like any other service.
    """

    def refusal(self, session: str, place: str, stamp: str, yes: int) -> str | None:
        """Why a change a run of this Heinzel prepared under `yes` is not made now; None when that yes still holds."""
        raise NotImplementedError

    def look(self, session: str, place: str, stamp: str, tool: str, arguments: Mapping[str, Any]) -> str | None:
        """The sign of what a look-up of a run answers now, after its change was done; None when it can't be made.

        Raises:
            HeinzelError: If the person lets nobody make it any more, or it failed.
        """
        del session, place, stamp, tool, arguments
        return None

    def standing(self, session: str) -> Mapping[tuple[str, str], int]:
        """The places, each with its stamp, where this Heinzel may prepare changes now, and the number of the yes.

        The number stays while the yes holds without a break, and is another one after it, whatever a clock says. What
        was prepared under an older one does not wait any more. No server is asked for it.
        """
        raise NotImplementedError

    def ended(self, session: str, place: str, stamp: str, yes: int) -> datetime | None:
        """When the yes with this number stopped to hold there; None while it holds, or when nobody knows.

        It is the same moment at every call, for it ends what was prepared under that yes.
        """
        del session, place, stamp, yes
        return None


__all__ = ["Act", "Card", "CardState", "FromRun", "Look", "RunYes", "Seal", "WaitingText"]

"""What a run of a job can read, and nothing beside it: what the person approved is the list of its tools (ADR 0194).

Nobody watches a run, so it gets no tool of the chat but the operations that read a kind it may read, and of these
only the ones that carry no word out of hz: a list hz fetches as a whole is one, a search in a service is not.
Whatever hz learns later is not among them until somebody can approve it.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._data_journal",
    "heinzel.modules.heinzel._job_answers",
    "heinzel.modules.heinzel._job_place_models",
    "heinzel.modules.heinzel._turn_words",
]

from collections.abc import Collection
from typing import TYPE_CHECKING, Final

from heinzel import HeinzelError, Kernel
from heinzel.kernel import exposed
from heinzel.modules.heinzel._data_journal import WORDS
from heinzel.modules.heinzel._job_answers import can_answer
from heinzel.modules.heinzel._job_models import Access, MayFolder
from heinzel.modules.heinzel._job_place_models import MayTools
from heinzel.modules.heinzel._turn_words import activity_name
from heinzel.services.session._data_guard import kinds_behind
from heinzel.spec._chat_tool_contracts import HEAD
from heinzel.spec._lets import OperationLet
from heinzel.spec._own_turns import of_own_turns
from heinzel.spec._private_data import DataKind, DataRights, contained

if TYPE_CHECKING:
    from heinzel import ModuleRecord
    from heinzel.modules.heinzel._direct_tools import TurnToolbox


_LONGER: Final = frozenset({("org", "agenda"), ("org", "calendar")})
"""Reads a run is not offered, because `org coming` says the same shorter, for all calendars and all of today."""
_WHOLE_MAIL: Final = ("mail", "show")
"""Only for a run that answers it: every other one has enough in who wrote, about what and how it begins."""


def _kinds(record: "ModuleRecord", operation: OperationLet) -> frozenset[DataKind]:
    """The kinds of data `operation` reads; empty for one that changes something or may carry a word out."""
    if operation.read_only is not True or not contained(operation):
        return frozenset()
    return frozenset(kinds_behind(operation, record.module.lets)[0])


def readable(kernel: Kernel) -> frozenset[DataKind]:
    """The kinds of data for which hz, or a plugin that is installed, has such an operation."""
    return frozenset(kind for record, operation in kernel.lets(OperationLet) for kind in _kinds(record, operation))


def reads_by_name(kernel: Kernel) -> dict[str, frozenset[DataKind]]:
    """The operations that read named kinds of data and nothing else, by the name a turn's record has for them."""
    named = (
        (activity_name(f"mcp__hz__{item.name}"), _kinds(item.record, item.operation))
        for item in [*exposed(kernel, HEAD), *of_own_turns(exposed, kernel, rights=True)]
    )
    return {name: kinds for name, kinds in named if kinds}


def reading_tools(  # noqa: PLR0913 - whose run it is, and what it may read
    kernel: Kernel,
    session: str,
    owner: str,
    rights: DataRights,
    kinds: Collection[DataKind],
    *,
    answers: bool = False,
) -> "TurnToolbox | None":
    """The tools of a run that may read these kinds, picked one by one; None when there is none.

    No server hz found, no browser, no other reading and nothing that changes something, not even as a proposal.

    Raises:
        HeinzelError: If the Heinzel's actions chat can't be read.
    """
    if not kinds:
        return None
    from heinzel.modules.heinzel._direct_tools import TurnToolbox, turn_toolbox  # noqa: PLC0415 - only a run that reads

    box = turn_toolbox(kernel, session, owner, attended=False, rights=rights)
    if box is None:
        return None
    left_out = _LONGER if answers else {*_LONGER, _WHOLE_MAIL}
    allowed = {
        (record.qualname, operation.name)
        for record, operation in kernel.lets(OperationLet)
        if (found := _kinds(record, operation))
        and found <= set(kinds)
        and (record.qualname, operation.name) not in left_out
    }
    tools = [
        tool
        for tool in box.tools
        if (item := getattr(tool, "item", None)) is not None and (item.record.qualname, item.operation.name) in allowed
    ]
    return TurnToolbox(box.actions, tools, box.sessions, rights=rights) if tools else None


def refuse_unable(kernel: Kernel, access: Access) -> None:
    """Hold a question about access to what a run can use here now.

    Raises:
        HeinzelError: If there is no operation that reads a kind it names, hz has not looked at a place it names
            (`_job_places`), or no Heinzel can work in the folder it names.
    """
    can = readable(kernel)
    for may in access.may:
        if isinstance(may, MayFolder):
            from heinzel.modules.heinzel._job_person import folder_unable  # noqa: PLC0415 - it needs the commands

            if why := folder_unable(kernel, may):
                raise HeinzelError(why)
            continue
        if isinstance(may, MayTools):
            if not may.name:
                msg = f"hz has not looked at the place {may.place} yet, so nobody can say yes to it"
                raise HeinzelError(msg)
            continue
        if may.answers and not can_answer(kernel):
            msg = "No mailbox here can send an answer, so a Heinzel can't write any; connect one that can"
            raise HeinzelError(msg)
        if may.data not in can:
            msg = f"A Heinzel can't read your {WORDS[may.data]} by itself yet; leave it out, or ask for it in the chat"
            raise HeinzelError(msg)

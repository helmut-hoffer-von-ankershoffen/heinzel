"""What a person looks back on: the files, the ended work and every call of one of their Heinzels (ADR 0242).

One operation for each of the three lists; `open` brings one entry whole. Only the signed-in person uses them, never an
agent, and a Heinzel least of all: a call may hold private data that its other answers must not hear (ADR 0193).

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._command_operations",
    "heinzel.modules.heinzel._commands",
    "heinzel.modules.heinzel._done_calls",
    "heinzel.modules.heinzel._done_files",
    "heinzel.modules.heinzel._done_models",
    "heinzel.modules.heinzel._done_work",
    "heinzel.modules.heinzel._job_operations",
    "heinzel.modules.heinzel._session_crud",
    "heinzel.modules.heinzel._step_ends",
    "heinzel.modules.heinzel._turn_progress",
    "heinzel.modules.heinzel._workflow",
]

from typing import Annotated, Final

from pydantic import Field

from heinzel import CurrentUser, HeinzelError, Kernel, Module
from heinzel.modules.heinzel._command_operations import changes_kept
from heinzel.modules.heinzel._commands import Commands
from heinzel.modules.heinzel._done_calls import Calls
from heinzel.modules.heinzel._done_files import Files
from heinzel.modules.heinzel._done_models import Before, DoneCalls, DoneFiles, DoneWorks, Words
from heinzel.modules.heinzel._done_work import Works
from heinzel.modules.heinzel._job_operations import owner_only
from heinzel.modules.heinzel._session_crud import SessionCrud
from heinzel.modules.heinzel._session_models import SessionId
from heinzel.modules.heinzel._step_ends import commands_as
from heinzel.modules.heinzel._turn_progress import Titles
from heinzel.modules.heinzel._workflow import PersonalWorkflow, personal_workflow
from heinzel.services.core._identity import PRIVATE_READ

HEADS: Final = frozenset({"cli", "web", "api-private"})
"""Not MCP: what an agent may read of a chat it reads through its own tools."""
One = Annotated[SessionId, Field(description="Which Heinzel.")]
_ALL_FILES: Final = 100


def _person_only(current: CurrentUser) -> None:
    try:
        owner_only(current)
    except HeinzelError:
        msg = "Only you look back on what your Heinzels did, and no agent does it for you"
        raise HeinzelError(msg) from None


def _works(kernel: Kernel, crud: SessionCrud, session: str) -> Works:
    hands = Commands(kernel, crud, session) if Commands.its_owners(kernel, crud) else None
    if hands is not None:
        hands.settle()
    return Works(crud, session, kernel.settings.state_dir, hands)


def _workflow_reader(current: CurrentUser) -> None:
    _person_only(current)
    if PRIVATE_READ not in current.context().permissions:
        msg = "Reading this Heinzel's work needs private read access"
        raise HeinzelError(msg)


def _register_workflow(module: Module) -> None:

    @module.operation(private=True, heads={"web"}, audience="everyday")
    def workflow(kernel: Kernel, service: SessionCrud, current: CurrentUser, session_id: One) -> PersonalWorkflow:
        """Show the jobs, watched files, latest runs and recent file changes of one personal Heinzel."""
        _workflow_reader(current)
        return personal_workflow(kernel, service, session_id)


def register_done_operations(module: Module) -> None:
    """Declare the lists of what a Heinzel has done and the graph drawn from them."""
    _register_workflow(module)

    @module.operation(private=True, heads=HEADS, audience="everyday")
    def done_files(  # noqa: PLR0913, PLR0917 - whose, which part, and which one
        kernel: Kernel,
        service: SessionCrud,
        current: CurrentUser,
        session_id: One,
        before: Before = "",
        words: Words = "",
        file: Annotated[
            str, Field(max_length=40, description="All changes of one file instead: the `id` of any of them.")
        ] = "",
        open: Annotated[  # noqa: A002 - as the page and the terminal call it
            str, Field(max_length=40, description="Show this one instead: what is in it and what changed.")
        ] = "",
    ) -> DoneFiles:
        """List the files a Heinzel made, changed and removed, the newest first: who, when and how often."""
        _person_only(current)
        if not changes_kept(kernel, service):
            return DoneFiles(able=False)
        works = _works(kernel, service, session_id)
        files = Files(service, session_id, Commands(kernel, service, session_id), works.commands)
        if open:
            return DoneFiles(able=True, opened=files.opened(open))
        return files.page(before=before, words=words, file=file)

    @module.operation(private=True, heads=HEADS, audience="everyday")
    def done_work(  # noqa: PLR0913, PLR0917 - whose, which part, and which one
        kernel: Kernel,
        service: SessionCrud,
        current: CurrentUser,
        session_id: One,
        before: Before = "",
        words: Words = "",
        open: Annotated[  # noqa: A002 - as the page and the terminal call it
            str, Field(max_length=40, description="Show this one instead: all it printed or answered, and its steps.")
        ] = "",
        until: Annotated[int, Field(ge=0, description="With `open`: the lines before this one; 0 for the last.")] = 0,
    ) -> DoneWorks:
        """List the commands and sub-Heinzels of a Heinzel: how each ended, how long it took and what it cost."""
        _person_only(current)
        works = _works(kernel, service, session_id)
        if not open:
            return works.page(before=before, words=words)
        opened = works.opened(open, until)
        if any(each.about.id == open for each in works.commands):
            files = Files(service, session_id, Commands(kernel, service, session_id), works.commands)
            opened = opened.model_copy(update={"files": files.page(command=open, most=_ALL_FILES).files})
        else:
            steps = Calls(service, session_id, Titles(kernel), commands_as(works.commands)).of_helper(open)
            opened = opened.model_copy(update={"steps": steps})
        return DoneWorks(opened=opened)

    @module.operation(private=True, heads=HEADS, audience="everyday")
    def done_calls(  # noqa: PLR0913, PLR0917 - whose, which part, and which one
        kernel: Kernel,
        service: SessionCrud,
        current: CurrentUser,
        session_id: One,
        before: Before = "",
        words: Words = "",
        tool: Annotated[str, Field(max_length=300, description="Only this tool, as `tools` names it.")] = "",
        failed: Annotated[bool, Field(description="Only what failed.")] = False,
        open: Annotated[  # noqa: A002 - as the page and the terminal call it
            int, Field(ge=0, description="Show this one instead: what went in and what came back.")
        ] = 0,
        turn: Annotated[
            str, Field(max_length=100, description="Every call of this one answer instead, by the turn it names.")
        ] = "",
        all: Annotated[  # noqa: A002 - as the page and the terminal call it
            bool, Field(description="With `open`: all of it, up to a million letters.")
        ] = False,
    ) -> DoneCalls:
        """List every call a Heinzel made of a tool, under the answer it was for, the newest first."""
        _person_only(current)
        works = _works(kernel, service, session_id)
        calls = Calls(service, session_id, Titles(kernel), commands_as(works.commands))
        if open:
            return DoneCalls(opened=calls.opened(open, whole=all))
        if turn:
            return calls.of_answer(turn)
        return calls.page(before=before, words=words, tool=tool, failed=failed)


__all__ = ["register_done_operations"]

"""What a Heinzel goes by, for its person: to see it, to switch a file off, and to say yes to a changed one (ADR 0242).

Only the person uses these, in the app, and never an agent: which text counts as an instruction is theirs to say.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._goes_by",
    "heinzel.modules.heinzel._job_operations",
    "heinzel.modules.heinzel._session_crud",
]

from typing import Annotated, Final

from pydantic import Field

from heinzel import CurrentUser, HeinzelError, Kernel, Module
from heinzel.modules.heinzel._goes_by import GoesBy, GoesByReader, InstructionChanges
from heinzel.modules.heinzel._job_operations import owner_only
from heinzel.modules.heinzel._session_crud import SessionCrud
from heinzel.modules.heinzel._session_models import SessionId
from heinzel.services.core._heinzel_news import tell

HEADS: Final = frozenset({"web"})
Identity = Annotated[SessionId, Field(description="The Heinzel.")]
FolderPath = Annotated[str, Field(min_length=1, max_length=2000, description="The folder, as `goes-by` names it.")]
FilePath = Annotated[str, Field(min_length=1, max_length=1000, description="The file, from that folder on.")]


def _tell(current: CurrentUser) -> None:
    """Say to every window that a Heinzel goes by something else now: that stands beside the notes, in no journal."""
    tell(current.directory.parent, "", "mind")


def _person_only(current: CurrentUser) -> None:
    """Hold to the person whose hz it is.

    Raises:
        HeinzelError: If somebody else asks, or an agent.
    """
    try:
        owner_only(current)
    except HeinzelError:
        msg = "Only you see what your Heinzels go by and decide what counts, and no agent does it for you"
        raise HeinzelError(msg) from None


def register_goes_by_operations(module: Module) -> None:
    """Declare them."""

    @module.operation(private=True, heads=HEADS, audience="everyday")
    def goes_by(kernel: Kernel, current: CurrentUser, service: SessionCrud, session_id: Identity) -> GoesBy:
        """List all a Heinzel goes by, in the order it counts, down to the files in its folders."""
        _person_only(current)
        return GoesByReader(kernel, service, session_id).all()

    @module.operation(private=True, heads=HEADS, audience="everyday")
    def instructions_changes(  # noqa: PLR0913, PLR0917 - whose, and which file
        kernel: Kernel,
        current: CurrentUser,
        service: SessionCrud,
        session_id: Identity,
        folder: FolderPath,
        path: FilePath,
    ) -> InstructionChanges:
        """Show what an instruction file said when it was taken last, and what it says now."""
        _person_only(current)
        return GoesByReader(kernel, service, session_id).changes(folder, path)

    @module.operation(private=True, read_only=False, heads=HEADS, audience="everyday", agents="never")
    def instructions_switch(  # noqa: PLR0913, PLR0917 - whose, which file, and how
        kernel: Kernel,
        current: CurrentUser,
        service: SessionCrud,
        session_id: Identity,
        folder: FolderPath,
        path: FilePath,
        on: Annotated[bool, Field(description="Whether it goes by this file.")],
    ) -> GoesBy:
        """Let a Heinzel go by one instruction file, or not; the file itself stays as it is."""
        _person_only(current)
        reader = GoesByReader(kernel, service, session_id)
        top, _ = reader.one(folder, path)
        reader.instructions.book().switch(top, path, on=on)
        _tell(current)
        return GoesByReader(kernel, service, session_id).all()

    @module.operation(private=True, read_only=False, heads=HEADS, audience="everyday", agents="never")
    def instructions_yes(  # noqa: PLR0913, PLR0917 - whose, which file, and which text
        kernel: Kernel,
        current: CurrentUser,
        service: SessionCrud,
        session_id: Identity,
        folder: FolderPath,
        path: FilePath,
        digest: Annotated[str, Field(pattern=r"^[0-9a-f]{24}$", description="The text you saw, by its fingerprint.")],
    ) -> GoesBy:
        """Let the changed text of an instruction file count for a Heinzel: exactly the one you saw."""
        _person_only(current)
        reader = GoesByReader(kernel, service, session_id)
        top, each = reader.one(folder, path)
        reader.instructions.book().says_yes(top, each.file, digest)
        _tell(current)
        return GoesByReader(kernel, service, session_id).all()


__all__ = ["register_goes_by_operations"]

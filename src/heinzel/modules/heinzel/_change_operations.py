"""What changed about a Heinzel, and one press that takes it back (ADR 0194).

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._artifact_refresh",
    "heinzel.modules.heinzel._changes",
    "heinzel.modules.heinzel._crew",
    "heinzel.modules.heinzel._job_operations",
    "heinzel.modules.heinzel._job_reader",
    "heinzel.modules.heinzel._note_models",
    "heinzel.modules.heinzel._note_tools",
    "heinzel.modules.heinzel._place_undo",
    "heinzel.modules.heinzel._press_news",
    "heinzel.modules.heinzel._session_crud",
    "heinzel.modules.heinzel._skill_back",
    "heinzel.modules.heinzel._skill_shelf",
    "heinzel.modules.heinzel._undo_button",
]

from typing import Annotated

from pydantic import Field
from rich.console import RenderableType

from heinzel import CurrentUser, HeinzelError, Kernel, Module
from heinzel.modules.heinzel._artifact_refresh import brought_back
from heinzel.modules.heinzel._change_models import HeinzelChanges
from heinzel.modules.heinzel._changes import Changes
from heinzel.modules.heinzel._crew import done_elsewhere
from heinzel.modules.heinzel._job_operations import HEADS, Identity, owner_only
from heinzel.modules.heinzel._job_reader import is_the_owner
from heinzel.modules.heinzel._news_models import HeinzelNews
from heinzel.modules.heinzel._note_models import NoteBy
from heinzel.modules.heinzel._note_tools import or_none
from heinzel.modules.heinzel._place_undo import remember
from heinzel.modules.heinzel._press_news import changed_by_this
from heinzel.modules.heinzel._session_crud import SessionCrud
from heinzel.modules.heinzel._skill_back import SkillButtons
from heinzel.modules.heinzel._skill_shelf import SkillShelf
from heinzel.modules.heinzel._undo_button import UndoButtons
from heinzel.services.core import _jobs_changed

ChangeId = Annotated[str, Field(pattern=r"^change-[0-9]{1,12}$", description="The change, as `changes` names it.")]


def _render(result: HeinzelChanges) -> RenderableType:
    from heinzel.modules.heinzel import _job_render  # noqa: PLC0415 - only a terminal needs it

    return _job_render.render_changes(result)


def _person_only(current: CurrentUser) -> None:
    """Keep the list from agents: words that were taken back must not be heard again as if they counted.

    Raises:
        HeinzelError: If anybody but the person asks.
    """
    if not is_the_owner(current):
        msg = "Only you see what changed about a Heinzel, in the app or at a terminal"
        raise HeinzelError(msg)


def _skill_buttons(kernel: Kernel, service: SessionCrud, session: str) -> SkillButtons:
    return SkillButtons(service, SkillShelf(kernel), session)


def _with_the_others(
    kernel: Kernel, seen: HeinzelChanges, service: SessionCrud, session: str, news: HeinzelNews | None = None
) -> HeinzelChanges:
    """Add what its answers did with other Heinzels: their Undo stands below the answer too (ADR 0220).

    `news`: what the press that is answered has changed.
    """
    if "elsewhere" not in HeinzelChanges.model_fields:  # a class from before an update in place
        return seen
    more: dict[str, object] = {"elsewhere": done_elsewhere(service, session)}
    if "offered" in HeinzelChanges.model_fields:
        # The skills last, and never in the way: where they can't be read, everything else is still told.
        skills = or_none(_skill_buttons(kernel, service, session).seen) or []
        more["offered"] = [*UndoButtons(service, session).seen(), *skills]
    if "news" in HeinzelChanges.model_fields:
        more["news"] = news
    return seen.model_copy(update=more)


def register_change_operations(module: Module) -> None:
    """Declare the list of changes and Undo; no agent has either."""

    @module.operation(private=True, heads=HEADS, audience="everyday", render=_render)
    def changes(
        service: SessionCrud,
        kernel: Kernel,
        current: CurrentUser,
        session_id: Identity,
        limit: Annotated[int, Field(ge=1, le=200, description="How many, newest first.")] = 50,
    ) -> HeinzelChanges:
        """Show what changed about a Heinzel and its jobs: when, who did it, why, before and after.

        Raises:
            HeinzelError: If an agent asks.
        """
        _person_only(current)
        return _with_the_others(kernel, Changes(service, session_id).seen(limit), service, session_id)

    @module.operation(private=True, read_only=False, heads=HEADS, audience="everyday", agents="never", render=_render)
    def undo_change(  # noqa: PLR0913, PLR0917 - the change, and what the person saw go with it
        service: SessionCrud,
        kernel: Kernel,
        current: CurrentUser,
        session_id: Identity,
        change_id: ChangeId,
        also: Annotated[
            list[str] | None, Field(description="Every later change that goes with it, as `changes` names them.")
        ] = None,
        newest: Annotated[
            str,
            Field(max_length=64, description="The newest change you saw; refused when the same thing changed since."),
        ] = "",
    ) -> HeinzelChanges:
        """Take one change back; the old words, times or look count again at once."""
        owner_only(current)
        remember(kernel)
        with changed_by_this(kernel, service) as news:
            now = Changes(service, session_id, kernel).undo(change_id, also or [], newest=newest)
            brought_back(kernel, service, session_id, pressed=True)
        _jobs_changed.tell(kernel.settings.state_dir)
        return _with_the_others(kernel, now, service, session_id, news(session_id))

    @module.operation(private=True, read_only=False, heads=HEADS, audience="everyday", agents="never", render=_render)
    def undo_offered(  # noqa: PLR0913, PLR0917 - the button, as the person saw it
        service: SessionCrud,
        kernel: Kernel,
        current: CurrentUser,
        session_id: Identity,
        turn_id: Annotated[str, Field(min_length=1, max_length=128, description="The answer the button is under.")],
        digest: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$", description="As `changes` gave it with the button.")],
    ) -> HeinzelChanges:
        """Press the Undo button under an answer; refused when it says something else by now."""
        origin = owner_only(current)
        remember(kernel)
        buttons = UndoButtons(service, session_id)
        about = [each.session_id for each in buttons.seen()]
        with changed_by_this(kernel, service) as news:
            if not _skill_buttons(kernel, service, session_id).press(NoteBy(), turn_id, digest):
                buttons.press(kernel, origin, turn_id, digest)
        _jobs_changed.tell(kernel.settings.state_dir)
        seen = Changes(service, session_id).seen()
        return _with_the_others(kernel, seen, service, session_id, news(session_id, *about))

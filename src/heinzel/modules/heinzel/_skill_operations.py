"""The skills of your Heinzels in the app and at a terminal: look, write, take back, bring in, put away (ADR 0237).

Only the person whose hz it is, never an agent. What a Heinzel does with skills are its tools (`_skill_kit`). From
0.9.99rc88 on, an hz whose files are replaced beneath it may hold an older one of this file in memory (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._job_operations",
    "heinzel.modules.heinzel._session_crud",
    "heinzel.modules.heinzel._skill_between",
    "heinzel.modules.heinzel._skill_folder",
    "heinzel.modules.heinzel._skill_models",
    "heinzel.modules.heinzel._skill_shelf",
    "heinzel.modules.heinzel._skill_shown",
]

from pathlib import Path
from typing import Annotated, Final

from pydantic import Field

from heinzel import CurrentUser, HeinzelError, Kernel, Module
from heinzel.modules.heinzel._job_operations import owner_only
from heinzel.modules.heinzel._note_models import NoteBy
from heinzel.modules.heinzel._session_crud import SessionCrud
from heinzel.modules.heinzel._skill_between import SkillsBetween
from heinzel.modules.heinzel._skill_folder import from_place, given
from heinzel.modules.heinzel._skill_models import HeinzelSkills, SkillShown
from heinzel.modules.heinzel._skill_shelf import ChangedMeanwhileError, Known, SkillShelf, print_of
from heinzel.modules.heinzel._skill_shown import before_it_comes, listed, shown
from heinzel.spec._skill_declarations import MAX_DESCRIPTION, MAX_FILES, MAX_SKILL_FILE

HEADS: Final = frozenset({"cli", "web", "api-private"})
Which = Annotated[str, Field(min_length=1, max_length=100, description="The skill, by its name.")]
Saw = Annotated[str, Field(max_length=64, description="Its `print` as you saw it; refused if it changed since.")]
_YOU: Final = NoteBy()


def _shelf(current: CurrentUser, kernel: Kernel) -> SkillShelf:
    owner_only(current)
    return SkillShelf(kernel)


def _any(shelf: SkillShelf, name: str) -> Known:
    """A skill also when it is in the trash; one that is there goes first."""
    try:
        return shelf.named(name)
    except HeinzelError:
        return shelf.named(name, "retired")


def register_skill_operations(module: Module) -> None:
    """Declare how a person looks at skills, and changes them."""

    @module.operation(private=True, heads=HEADS, audience="everyday")
    def skills(
        current: CurrentUser,
        kernel: Kernel,
        service: SessionCrud,
        heinzel: Annotated[
            str, Field(max_length=100, description="For the page of this Heinzel: `learns` is about this one.")
        ] = "",
        away: Annotated[bool, Field(description="What is in the trash instead; it stays there for 30 days.")] = False,
    ) -> HeinzelSkills:
        """List the skills of your Heinzels: what each is for, who uses it, when, and how it went."""
        return listed(kernel, service, _shelf(current, kernel), away=away, heinzel=heinzel)

    @module.operation(private=True, heads=HEADS, audience="everyday")
    def skill(
        current: CurrentUser,
        kernel: Kernel,
        service: SessionCrud,
        name: Which,
        number: Annotated[int | None, Field(ge=1, description="With the text of this older version.")] = None,
    ) -> SkillShown:
        """Show one skill: its steps, its files, its versions and when it was used."""
        shelf = _shelf(current, kernel)
        return shown(service, shelf, _any(shelf, name), number)

    _register_writing(module)
    _register_the_rest(module)
    _register_the_trash(module)


def _register_writing(module: Module) -> None:
    @module.operation(private=True, read_only=False, heads=HEADS, audience="everyday", agents="never")
    def skill_save(  # noqa: PLR0913, PLR0917 - all a person can write
        current: CurrentUser,
        kernel: Kernel,
        service: SessionCrud,
        name: Which,
        text: Annotated[
            str | None, Field(max_length=MAX_SKILL_FILE, description="Its steps in Markdown; none: they stay.")
        ] = None,
        description: Annotated[
            str | None, Field(max_length=MAX_DESCRIPTION, description="What it is for and when to use it.")
        ] = None,
        files: Annotated[
            dict[str, str | None] | None,
            Field(max_length=MAX_FILES, description="Files beside it that differ, by their path; null removes one."),
        ] = None,
        new_name: Annotated[str, Field(max_length=100, description="What it is called from now on.")] = "",
        needs: Annotated[
            list[str] | None,
            Field(
                max_length=6,
                description="What its steps use: commands, web, calendar, mail, places, files. It gives none of it.",
            ),
        ] = None,
        saw: Saw = "",
        new: Annotated[bool, Field(description="Write a new one; refused if there is one of this name.")] = False,
    ) -> SkillShown:
        """Write a skill, or the next version of one."""
        shelf = _shelf(current, kernel)
        if new:
            there = {path: each for path, each in (files or {}).items() if each is not None}
            known = shelf.make(_YOU, name, description or "", text or "", there, needs=needs or ())
        else:
            known = shelf.change(
                _YOU,
                shelf.named(name),
                description=description,
                body=text,
                files=files,
                name=new_name,
                needs=needs,
                saw=saw,
            )
        return shown(service, shelf, known)

    @module.operation(private=True, read_only=False, heads=HEADS, audience="everyday", agents="never")
    def skill_undo(
        current: CurrentUser,
        kernel: Kernel,
        service: SessionCrud,
        name: Which,
        version: Annotated[
            int, Field(ge=0, description="The version you saw; refused if another one counts by now. 0: whichever.")
        ] = 0,
    ) -> SkillShown:
        """Take the last change of a skill back; taking back the first one puts it into the trash."""
        shelf = _shelf(current, kernel)
        return shown(service, shelf, shelf.undo(_YOU, _any(shelf, name), version))

    @module.operation(private=True, read_only=False, heads=HEADS, audience="everyday", agents="never")
    def skill_back_to(
        current: CurrentUser,
        kernel: Kernel,
        service: SessionCrud,
        name: Which,
        number: Annotated[int, Field(ge=1, description="The version that shall count again.")],
    ) -> SkillShown:
        """Go back to an older version of a skill; those after it are kept."""
        shelf = _shelf(current, kernel)
        return shown(service, shelf, shelf.back_to(_YOU, shelf.named(name), number))


def _register_the_rest(module: Module) -> None:
    @module.operation(private=True, read_only=False, heads=HEADS, audience="everyday", agents="never")
    def skill_bring_in(  # noqa: PLR0913, PLR0917 - from where, under which name, and what was seen
        current: CurrentUser,
        kernel: Kernel,
        service: SessionCrud,
        place: Annotated[
            str, Field(max_length=1000, description="A skill's folder, its SKILL.md, or a .skill or .zip file.")
        ] = "",
        files: Annotated[
            dict[str, str] | None, Field(max_length=MAX_FILES * 2, description="Or its files, by their path.")
        ] = None,
        name: Annotated[str, Field(max_length=100, description="What it is called here; empty: as it says.")] = "",
        seen: Annotated[
            str, Field(max_length=64, description="Its `print` once you have read it. Empty: it is only shown.")
        ] = "",
    ) -> SkillShown:
        """Bring in a skill from somewhere else, such as one of Claude's: first it is shown, then you say yes.

        Raises:
            ChangedMeanwhileError: If it is another one than you have read.
            HeinzelError: If there is no skill.
        """
        shelf = _shelf(current, kernel)
        if bool(place.strip()) == bool(files):
            msg = "Say where the skill is, or give its files"
            raise HeinzelError(msg)
        if place.strip():
            called, contents = from_place(Path(place.strip()))
            source = str(Path(place.strip()).expanduser())
        else:
            top = next(iter(files or {})).split("/")
            called, contents = top[0] if len(top) > 1 else "", given(files or {})
            source = "a file you chose" if len(files or {}) == 1 else "a folder you chose"
        called = shelf.called(name or "", contents, called)
        now = print_of(contents.texts)
        if not seen:
            return before_it_comes(called, contents, source, now)
        if seen != now:
            raise ChangedMeanwhileError(called)
        return shown(service, shelf, shelf.bring_in(called, contents, source))

    @module.operation(private=True, read_only=False, heads=HEADS, audience="everyday", agents="never")
    def skill_allow(
        current: CurrentUser,
        kernel: Kernel,
        service: SessionCrud,
        name: Which,
        saw: Annotated[str, Field(min_length=1, max_length=64, description="Its `print`, as you have read it.")],
    ) -> SkillShown:
        """Say yes to a skill that lies in the folder and waits: your Heinzels can use it from now on."""
        shelf = _shelf(current, kernel)
        return shown(service, shelf, shelf.say_yes(shelf.named(name), saw))

    @module.operation(private=True, read_only=False, heads=HEADS, audience="everyday", agents="never")
    def skill_switch(  # noqa: PLR0913, PLR0917 - which one, for whom, and what then
        current: CurrentUser,
        kernel: Kernel,
        service: SessionCrud,
        name: Which,
        heinzel: Annotated[str, Field(min_length=1, max_length=100, description="The Heinzel.")],
        on: Annotated[bool, Field(description="Whether it can use the skill.")],
    ) -> SkillShown:
        """Switch a skill off for one Heinzel, or on again."""
        shelf = _shelf(current, kernel)
        shelf.switch(known := shelf.named(name), heinzel, on=on)
        return shown(service, shelf, known)


def _register_the_trash(module: Module) -> None:
    @module.operation(private=True, read_only=False, heads=HEADS, audience="everyday", agents="never")
    def skill_retire(current: CurrentUser, kernel: Kernel, service: SessionCrud, name: Which) -> SkillShown:
        """Put a skill away: no Heinzel finds it any more, and it stays in the trash for 30 days."""
        shelf = _shelf(current, kernel)
        return shown(service, shelf, shelf.retire(_YOU, shelf.named(name)))

    @module.operation(private=True, read_only=False, heads=HEADS, audience="everyday", agents="never")
    def skill_bring_back(current: CurrentUser, kernel: Kernel, service: SessionCrud, name: Which) -> SkillShown:
        """Take a skill out of the trash."""
        shelf = _shelf(current, kernel)
        return shown(service, shelf, shelf.bring_back(_YOU, shelf.named(name, "retired")))

    @module.operation(private=True, read_only=False, heads=HEADS, audience="everyday", agents="never")
    def skill_drop(current: CurrentUser, kernel: Kernel, service: SessionCrud, name: Which) -> HeinzelSkills:
        """Delete a skill in the trash for good, with all its versions; this can't be taken back."""
        shelf = _shelf(current, kernel)
        shelf.drop(shelf.named(name, "retired"))
        return listed(kernel, service, shelf, away=True, heinzel="")

    @module.operation(private=True, read_only=False, heads=HEADS, audience="everyday", agents="never")
    def skill_deleted_there(
        current: CurrentUser,
        kernel: Kernel,
        service: SessionCrud,
        names: Annotated[
            list[str], Field(min_length=1, max_length=1000, description="The skills with `leaving`, as you saw them.")
        ],
        keep: Annotated[bool, Field(description="Keep them, here and on your other Macs; else they go here too.")],
    ) -> HeinzelSkills:
        """Say what happens here with skills that were deleted on another of your Macs."""
        shelf = _shelf(current, kernel)
        SkillsBetween(kernel).decide(names, keep=keep)
        return listed(kernel, service, shelf, away=False, heinzel="")


__all__ = ["register_skill_operations"]

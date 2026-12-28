"""The profile of the person in the app: look, write, take back, and bring in what already stands elsewhere (ADR 0218).

Only the person whose hz it is does this, never an agent: none of it is on MCP or in a chat's tools. What a Heinzel
writes when its person asks for it in a chat goes through `_profile_talk`.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._job_operations",
    "heinzel.modules.heinzel._note_book",
    "heinzel.modules.heinzel._note_models",
    "heinzel.modules.heinzel._note_profile",
    "heinzel.modules.heinzel._person_profile",
    "heinzel.modules.heinzel._profile_files",
]

import re
from collections.abc import Sequence
from functools import partial
from typing import Annotated, Final

from pydantic import Field

from heinzel import CurrentUser, HeinzelError, Kernel, Module
from heinzel.modules.heinzel._job_operations import owner_only
from heinzel.modules.heinzel._note_book import NoteBook
from heinzel.modules.heinzel._note_models import MAX_TEXT, NoteBy
from heinzel.modules.heinzel._note_profile import ABOUT_YOU, Profiles, section_of
from heinzel.modules.heinzel._person_profile import (
    MOST,
    beside_it,
    last_change,
    person_profile,
    undo_profile,
    write_profile,
)
from heinzel.modules.heinzel._profile_files import found_files, taken_file
from heinzel.modules.heinzel._profile_models import (
    FileOf,
    FoundFiles,
    KnownLine,
    KnownLines,
    KnownLineView,
    ProfileBeside,
    ProfileView,
    TakenFile,
)

HEADS: Final = frozenset({"cli", "web", "api-private"})
_MARK: Final = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+(?:\[[ xX]\]\s+)?")
Seen = Annotated[str, Field(max_length=64, description="The `version` you saw, empty for none; refused if it changed.")]


def _shown(kernel: Kernel) -> ProfileView:
    book, now = NoteBook(kernel), person_profile(kernel)
    with book.looking() as look:
        beside = beside_it(book, look)
    return ProfileView(
        text=now.text,
        letters=now.letters,
        most=MOST,
        over=now.over,
        keys=now.keys,
        on=now.on,
        file=now.file,
        note=now.note,
        workspace=now.workspace,
        version=now.version,
        at=now.at,
        by=now.by,
        undo=last_change(book) is not None,
        other=now.other,
        beside=ProfileBeside(note=beside.note.note, text=beside.text.strip(), version=beside.version)
        if beside is not None
        else None,
    )


def _refuse_too_long(text: str) -> None:
    """Refuse what no Heinzel would hear whole.

    Raises:
        HeinzelError: If it has too many letters.
    """
    if (over := len(text.strip()) - MOST) > 0:
        msg = f"{over:,} letters too many: a profile holds {MOST:,}"
        raise HeinzelError(msg)


def _known(kernel: Kernel) -> list[KnownLineView]:
    """What stands under “What I know about you” on the page of each Heinzel that lives here."""
    return [
        KnownLineView(heinzel=page.session, name=page.name, line=line, words=words, marked=page.marked)
        for page in Profiles(kernel).all()
        if page.mine
        for line in section_of(page.text, ABOUT_YOU).splitlines()
        if (words := _MARK.sub("", line).strip()) and not words.startswith("#")
    ]


def _without(gone: set[str], text: str) -> str:
    return "\n".join(line for line in text.splitlines() if line not in gone)


def _move(kernel: Kernel, chosen: Sequence[KnownLine], version: str) -> None:
    """Write the chosen lines into the profile, and then take them off the pages they stand on.

    Raises:
        HeinzelError: If one is not there any more, they are too many, or the profile changed; then nothing was moved.
    """
    there = {(each.heinzel, each.line): each.words for each in _known(kernel)}
    wanted = list(dict.fromkeys((each.heinzel, each.line) for each in chosen))
    if any(each not in there for each in wanted):
        msg = "One of these lines changed in the meantime, so nothing was moved; look at them again"
        raise HeinzelError(msg)
    now = person_profile(kernel).text
    stands = {_MARK.sub("", line).strip() for line in now.splitlines()}
    new = [words for words in dict.fromkeys(there[each] for each in wanted) if words not in stands]
    text = "\n".join([now, *([""] if now and not _MARK.match(now.splitlines()[-1]) else []), *(f"- {w}" for w in new)])
    _refuse_too_long(text)
    write_profile(NoteBook(kernel), NoteBy(), text, version)
    pages = Profiles(kernel)
    for heinzel in dict.fromkeys(each for each, _ in wanted):
        gone = {line for each, line in wanted if each == heinzel}
        pages.change_section(heinzel, ABOUT_YOU, partial(_without, gone))


def register_profile_operations(module: Module) -> None:
    """Declare how a person keeps their profile."""

    @module.operation(name="person-profile", private=True, heads=HEADS, audience="everyday")
    def person_profile_show(current: CurrentUser, kernel: Kernel) -> ProfileView:
        """Show what you want of every Heinzel: your taste, your tone, what to leave out."""
        owner_only(current)
        return _shown(kernel)

    @module.operation(
        name="person-profile-save", private=True, read_only=False, heads=HEADS, audience="everyday", agents="never"
    )
    def person_profile_save(
        current: CurrentUser,
        kernel: Kernel,
        text: Annotated[str, Field(max_length=MAX_TEXT, description="The whole text in Markdown; empty for none.")],
        version: Seen = "",
    ) -> ProfileView:
        """Write your profile; every Heinzel goes by it from its next answer on."""
        owner_only(current)
        _refuse_too_long(text)
        write_profile(NoteBook(kernel), NoteBy(), text, version)
        return _shown(kernel)

    @module.operation(
        name="person-profile-undo", private=True, read_only=False, heads=HEADS, audience="everyday", agents="never"
    )
    def person_profile_undo(current: CurrentUser, kernel: Kernel, version: Seen = "") -> ProfileView:
        """Take the last change of your profile back."""
        owner_only(current)
        undo_profile(NoteBook(kernel), NoteBy(), version)
        return _shown(kernel)

    @module.operation(name="person-profile-lines", private=True, heads=HEADS, audience="everyday")
    def person_profile_lines(current: CurrentUser, kernel: Kernel) -> KnownLines:
        """List what your Heinzels noted about you, each on its own page."""
        owner_only(current)
        return KnownLines(lines=_known(kernel))

    @module.operation(
        name="person-profile-move",
        private=True,
        read_only=False,
        heads={"web", "api-private"},
        audience="everyday",
        agents="never",
    )
    def person_profile_move(
        current: CurrentUser,
        kernel: Kernel,
        lines: Annotated[list[KnownLine], Field(min_length=1, max_length=500, description="Those you ticked.")],
        version: Seen = "",
    ) -> ProfileView:
        """Move what your Heinzels noted about you into your profile, so that all of them know it."""
        owner_only(current)
        _move(kernel, lines, version)
        return _shown(kernel)

    _register_files(module)


def _register_files(module: Module) -> None:
    """Declare how a person brings in what they told another program."""

    @module.operation(name="person-profile-found", private=True, heads=HEADS, audience="everyday")
    def person_profile_found(current: CurrentUser) -> FoundFiles:
        """Say whether Claude Code or Codex has a file of what you want of it, without reading one."""
        owner_only(current)
        return FoundFiles(files=found_files())

    @module.operation(
        name="person-profile-take", private=True, read_only=False, heads={"web"}, audience="everyday", agents="never"
    )
    def person_profile_take(
        current: CurrentUser,
        of: Annotated[FileOf, Field(description="Which of the two files.")],
    ) -> TakenFile:
        """Read one of these files for the field of your profile; nothing is saved."""
        owner_only(current)
        return taken_file(of)


__all__ = ["register_profile_operations"]

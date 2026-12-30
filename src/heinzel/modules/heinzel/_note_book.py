"""The notes of one person: write one, go on with one, rename, delete, bring back and take back (ADR 0218).

A file is written whole and under a lock, so two Heinzels never write into each other. Whoever replaces a text says
which one they had before them; a text that is another one by then is not written over. Only the folder of this
workspace is ever written: the other ones are copies of what other workspaces wrote.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._news_parts",
    "heinzel.modules.heinzel._note_change",
    "heinzel.modules.heinzel._note_fit",
    "heinzel.modules.heinzel._note_folder",
    "heinzel.modules.heinzel._note_lock",
    "heinzel.modules.heinzel._note_names",
    "heinzel.modules.heinzel._note_text",
    "heinzel.modules.heinzel._note_versions",
    "heinzel.modules.heinzel._okf_lists",
    "heinzel.modules.heinzel._shared_lists",
    "heinzel.modules.heinzel._shared_space",
    "heinzel.modules.heinzel._this_workspace",
    "heinzel.modules.heinzel._two_places",
]

import contextlib
import fcntl
import os
import secrets
from collections.abc import Callable, Collection, Generator, Iterable, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from functools import partial
from importlib import import_module
from typing import TYPE_CHECKING, Any, Final

from heinzel import CurrentUser, HeinzelError
from heinzel.modules.heinzel._news_parts import tell_pages
from heinzel.modules.heinzel._note_change import Change, new_id, with_changes, with_more, with_source
from heinzel.modules.heinzel._note_fit import fit
from heinzel.modules.heinzel._note_folder import ENDING, TRASH, NoteFolder, free_name, is_kept_name
from heinzel.modules.heinzel._note_head import Head, as_file, by_hand, print_of, taken_off, with_checks, without_check
from heinzel.modules.heinzel._note_index import PERSON, Indexed, Look, NoteIndex
from heinzel.modules.heinzel._note_lock import ChangedMeanwhileError, ThereAlreadyError, alone
from heinzel.modules.heinzel._note_models import Did, NoteBy, NoteMark, Whose, Written
from heinzel.modules.heinzel._note_names import number_them, title_again
from heinzel.modules.heinzel._note_text import (
    key_of,
    links_in,
    news_in,
    title_of,
    with_new_title,
)
from heinzel.modules.heinzel._note_versions import Kept, Versions, not_taken_back, since_when
from heinzel.modules.heinzel._okf_lists import MOST_LISTED, take_lists_back, write_lists
from heinzel.modules.heinzel._shared_lists import lists_wanted
from heinzel.modules.heinzel._shared_space import NOTES, shared_folder
from heinzel.modules.heinzel._this_workspace import workspace_name
from heinzel.modules.heinzel._two_places import theirs
from heinzel.services.core._private_control import private_directory

if TYPE_CHECKING:
    from heinzel import Kernel

PAGES: Final = "Heinzels"
"""The folder in this workspace with a page for each Heinzel."""
PAGE_OF: Final = "Heinzel"
IN_TRASH: Final = timedelta(days=30)
"""So long a deleted note can be brought back."""
_WAIT: Final = 15.0
_ALIASES: Final = 5
_MARK_OF_TEXT: Final = "x-heinzel-text: "


@dataclass(frozen=True, slots=True)
class Open:
    """A note with its text, as its file has it now."""

    note: Indexed
    head: Head
    text: str

    @property
    def version(self) -> str:
        """The text in a few letters."""
        return print_of(self.text)

    @property
    def count(self) -> int:
        """How often the profile of the person was written, on any of their Macs; by hand is once more."""
        said = self.head.facts.get("count")
        return (said if isinstance(said, int) and said > 0 else 0) + by_hand(self.head, self.text)


def between(kernel: "Kernel") -> Any:  # noqa: ANN401 - the service of ADR 0219, which this branch does not have yet
    """The other workspaces of the person; None in an hz that can't be connected to any."""
    with contextlib.suppress(ModuleNotFoundError):
        service = import_module("heinzel.modules.heinzel._between").Between
        return kernel.resolve(service) if kernel.provides(service) else None
    return None


def _trusts(kernel: "Kernel") -> Callable[[str], bool]:
    """What says whether copies from a workspace count as the crew's own (ADR 0219); without it none do."""
    if (there := between(kernel)) is None:
        return lambda _: False
    trusts: Callable[[str], bool] = there.of_the_crew
    return trusts


class NoteBook:
    """All notes of whoever is signed in, and those copied here from their other workspaces."""

    def __init__(self, kernel: "Kernel") -> None:
        """Look up where the notes of whoever asks are, and what this workspace is called.

        They are in the shared folder of this hz; somebody else who signs in to it has a folder of their own.
        """
        self.kernel = kernel
        current, settings = kernel.resolve(CurrentUser), kernel.settings
        person = current.principal()
        self.own = current.directory.parent / "heinzel-sessions" / person.id / "notes"
        """What hz keeps beside the notes: the index and the versions."""
        root = shared_folder(settings) / NOTES if person == current.owner() else self.own / "files"
        self.folder = NoteFolder(root, workspace_name(settings.state_dir))
        self.index = NoteIndex(self.folder, self.own / "index.sqlite", _trusts(kernel))
        self.versions = Versions(self.own / "versions")
        self._writes = False
        self._same = False
        """Whether whoever writes found that all of it stands there already, so that nobody is told."""
        self._pages = set[str]()
        """The Heinzels whose pages say something else now, for the news about them."""

    @contextlib.contextmanager
    def writing(self) -> Generator[None]:
        """Let one writer in at a time, in any process; the other Macs hear of it once all of it is written.

        Yields:
            Nothing, while nobody else writes.

        Raises:
            HeinzelError: If somebody else writes for too long.
        """
        private_directory(self.own)
        before, wrote = self.folder.changes, False
        self._same, self._pages = False, set[str]()
        try:
            with alone(self.own, _WAIT):
                self._writes = True
                try:
                    yield
                    wrote = not self._same
                finally:
                    self._writes = False
                    if self.folder.changes != before:
                        self._list()
        finally:
            if wrote or self.folder.changes != before:
                tell_pages(self.kernel.resolve(CurrentUser).directory.parent, self._pages)
            if self.folder.changes != before:
                self._nudge()

    def _list(self) -> None:
        """Bring the lists beside the notes up to date; that it can't be done never costs a note."""
        with contextlib.suppress(HeinzelError, OSError):
            self.index.moved = False
            if not lists_wanted():
                take_lists_back(self.folder)
                return
            with self.index.looking() as look:
                notes, kept = look.newest(MOST_LISTED)
            self.index.moved = False
            write_lists(self.folder, notes, kept)

    def _by_the_way(self, do: Callable[[], None]) -> None:
        """Do this for a look that found files somebody else changed; whoever writes now does it instead."""
        if self._writes:
            do()
            return
        with contextlib.suppress(OSError):
            descriptor = os.open(self.own / "lock", os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
            try:
                fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
                do()
            finally:
                os.close(descriptor)

    def tells_of(self, heinzel: str) -> None:
        """Whoever writes changed the page of this one, too; "" is no page."""
        self._pages |= {heinzel} - {""}

    def _nudge(self) -> None:
        """Have what changed go to the other workspaces now; that it can't never costs a note (ADR 0246)."""
        with contextlib.suppress(HeinzelError, OSError):
            if (there := between(self.kernel)) is not None:
                there.rounds.nudge()

    # Read -------------------------------------------------------------------------------------------------------------

    @contextlib.contextmanager
    def looking(self) -> Generator[Look]:
        """The notes as they are now, to search in and to walk along.

        Yields:
            What can be asked.
        """
        for first in (True, False):
            with self.index.looking() as look:
                if first and (called := look.called_as_lists()):
                    before = self.folder.changes
                    self._by_the_way(partial(number_them, self, called))
                    if self.folder.changes != before:
                        continue  # they are found under their new names
                yield look
            break
        if self.index.moved and not self._writes:
            self._by_the_way(self._list)

    def open(self, look: Look, note: str) -> Open:
        """A note with its text, by its id or its title.

        Raises:
            HeinzelError: If there is none, or its file can't be read.
        """
        found = look.by_id(note) or look.titled(note.strip().removeprefix("[[").removesuffix("]]"))
        if found is None:
            gone = self.deleted(note)
            when = ""
            if gone is not None and gone.head.away is not None:
                at, by = theirs(gone.head.away), gone.head.away_by or "your person"
                when = f" any more: {by} deleted it on {at:%d %B %Y at %H:%M}. It is in the trash and can come back"
            elif gone is not None:
                when = " any more: it lies in the trash and can come back"
            msg = f"There is no note “{note[:100]}”{when}"
            raise HeinzelError(msg)
        return self.opened(found)

    def opened(self, note: Indexed) -> Open:
        """A note of the index with its text."""
        head, text = taken_off(self.folder.read(note.path))
        return Open(note, head, text.strip("\n"))

    # Write ------------------------------------------------------------------------------------------------------------

    def make(  # noqa: PLR0913 - what a note begins with
        self, whose: Whose, title: str, text: str, tags: Iterable[str] = (), *, kind: str = "Note", source: str = ""
    ) -> Written:
        """Write a new note. `source`: the address of the page or the file it is from, if it is from one.

        Raises:
            ThereAlreadyError: If there is one with this title here.
            HeinzelError: If the title or the text is none.
        """
        title = free_name(title_of(title))
        with self.writing(), self.looking() as look:
            text = fit(text, look, self.folder.own, self.folder.root)
            there = look.titled(title)
            if there is not None and there.workspace == self.folder.own and key_of(there.title) == key_of(title):
                raise ThereAlreadyError(there)
            path = f"{self.folder.own}/{title}{ENDING}"
            if self.folder.there(path):
                msg = f"A file “{title}{ENDING}” is there already and can't be read as a note; take another title"
                raise HeinzelError(msg)
            its, new_tags = self._meant(tags, look)
            head = Head(note=new_id(), tags=its, kind=kind, mark=whose.mark)
            head = replace(head, more=with_source({}, source))
            self._put(path, title, head, text, whose, before=None)
            made = self._written(look, head.note, title, path, "made", text)
        news = news_in("", text) or title
        return self._after(whose, replace(made, new_tags=new_tags), news, head.tags, head.mark)

    def go_on(  # noqa: PLR0913 - everything that can be different about a note
        self,
        whose: Whose,
        note: str,
        *,
        text: str | None = None,
        changes: Sequence[Change] = (),
        add: str = "",
        title: str = "",
        tags: Iterable[str] | None = None,
        source: str = "",
        seen: str | None = None,
        checked: bool = False,
    ) -> Written:
        """Write the next version of a note: its whole text, or a few places of it, or something at its end.

        `seen`: the version the writer had before them (`Open.version`); None when they add only. `checked`: a person
        has read it and stands for it, so it no longer counts as holding a stranger's words. That it may repeat private
        data stays: a text that is right is no less private.

        Raises:
            ChangedMeanwhileError: If the text is another one by now.
            HeinzelError: If the note is a copy, or what is asked for does not fit it.
        """
        with self.writing(), self.looking() as look:
            before = self._mine(look, note)
            if seen is not None and seen != before.version:
                raise ChangedMeanwhileError(before.note)
            said = with_more(with_changes(before.text if text is None else text, changes), add)
            as_hz_wrote_it, now = not by_hand(before.head, before.text), before.text
            if not as_hz_wrote_it or said.strip("\n") != now:
                now = fit(said, look, before.note.folder, self.folder.root)
            stands = checked or before.text not in {said.strip("\n"), now}
            new_title = title_of(title) if title.strip() else before.note.title
            if new_title != before.note.title:
                free_name(new_title)
            if before.note.about and new_title != before.note.title:
                if before.note.about == PERSON:
                    msg = "Your profile keeps its name: by that hz and your other Macs know it"
                    raise HeinzelError(msg)
                msg = f"This page is called as its Heinzel; give {before.note.title} another name instead"
                raise HeinzelError(msg)
            its, new_tags = (before.head.tags, ()) if tags is None else self._meant(tags, look)
            lifts = checked and before.note.mark.strangers
            if checked:
                mark = NoteMark(private=before.head.mark.private)
                before = replace(before, head=replace(before.head, mark=mark))
            same = (new_title, now, its) == (before.note.title, before.text, before.head.tags)
            if same and checked and as_hz_wrote_it and not lifts and not before.note.about:
                return self._confirmed(look, before)
            if same and not lifts:
                self._same = True
                return self._written(look, before.note.note, new_title, before.note.path, "nothing", now)
            if source:
                before = replace(before, head=replace(before.head, more=with_source(before.head.more, source)))
            did = self._next(look, before, whose, new_title, now, its, stands=stands)
        did = replace(did, new_tags=new_tags)
        news = news_in(before.text, now) or (f"It is called “{new_title}” now" if did.did == "renamed" else "")
        return self._after(whose, did, news, {*before.head.tags, *its}, before.note.mark.with_(whose.mark))

    def _confirmed(self, look: Look, before: Open) -> Written:
        """Keep that the person said it is right as it stands; the text is the one it was, so it is no new version."""
        more = with_checks(before.head.more, datetime.now(UTC), person=True, same_text=True)
        self.folder.write(before.note.path, as_file(before.note.title, replace(before.head, more=more), before.text))
        return self._written(look, before.note.note, before.note.title, before.note.path, "nothing", before.text)

    def _next(  # noqa: PLR0913, PLR0917 - all of a version
        self,
        look: Look,
        before: Open,
        whose: Whose,
        title: str,
        text: str,
        tags: list[str],
        *,
        undoes: int | None = None,
        aliases: list[str] | None = None,
        stands: bool = True,
    ) -> Written:
        """Write the next version of `before`, under the lock; with a new title its links in other notes go along.

        `stands`: the text is the writer's, or they said that it is right; not so when only a tag or the title changes.

        Raises:
            ThereAlreadyError: If another note has the title.
            HeinzelError: If another file has it.
        """
        old, path, head, mended = before.note.title, before.note.path, before.head, 0
        aliases = head.aliases if aliases is None else aliases
        if title != old:
            there = look.titled(title)
            if there is not None and there.id != before.note.id and key_of(there.title) == key_of(title):
                raise ThereAlreadyError(there)
            path = f"{path.rpartition('/')[0]}/{title}{ENDING}".lstrip("/")
            if self.folder.there(path) and not self.folder.same_file(path, before.note.path):
                msg = f"A file “{title}{ENDING}” is there already; take another title"
                raise HeinzelError(msg)
            names = [name for name in (old, *aliases) if key_of(name) != key_of(title)]
            aliases = list(dict.fromkeys(names))[:_ALIASES]
        head = replace(head, tags=tags, aliases=aliases, note=head.note or before.note.note)
        linking = [each.note for each in look.linked_from(before.note) if each.note] if title != old else []
        if path != before.note.path and self.folder.same_file(path, before.note.path):
            self.folder.rename(before.note.path, path)
        over = self._over(look) if before.note.about == PERSON else None
        self._put(path, title, head, text, whose, before=before, over=over, undoes=undoes, stands=stands)
        if path != before.note.path and not self.folder.same_file(path, before.note.path):
            self.folder.take_away(before.note.path)
        for other in linking:
            mended += self.mend(other, before.note.path, path)
        did: Did = "undone" if undoes is not None else "renamed" if title != old else "changed"
        return replace(self._written(look, head.note, title, path, did, text), mended=mended)

    def _over(self, look: Look) -> Open | None:
        """The profile of the person as another of their Macs wrote it, while that is the one that counts."""
        from heinzel.modules.heinzel._person_profile import standing  # noqa: PLC0415 - it needs the notes itself

        found = standing(self, look)
        return found[0] if found and found[0].note.workspace != self.folder.own else None

    def _put(  # noqa: PLR0913 - the file, and what was there before it
        self,
        path: str,
        title: str,
        head: Head,
        text: str,
        whose: Whose,
        *,
        before: Open | None,
        over: Open | None = None,
        undoes: int | None = None,
        stands: bool = True,
    ) -> None:
        """Keep what stood there and what stands there now as versions, then write the file.

        `over`: the text of another Mac that stops counting with this; it is kept as well, for Undo has to find it.
        """
        kept, now = self.versions.all(head.note), whose.at or datetime.now(UTC)
        number = max([head.version, *(each.number for each in kept)], default=0)
        if before is not None and (not kept or by_hand(before.head, before.text) or kept[-1].text != before.text):
            number += 0 if number and not kept and not by_hand(before.head, before.text) else 1
            hand = by_hand(before.head, before.text)
            self.versions.add(
                head.note,
                Kept(
                    number=number,
                    title=before.note.title,
                    tags=before.head.tags,
                    text=before.text,
                    by=NoteBy() if hand else before.head.by,
                    at=before.note.at,
                    mark=before.head.mark,
                    found=hand and before.note.about == PERSON,
                ),
            )
        if over is not None:
            number += 1
            theirs = Kept(
                number=number,
                title=title,
                tags=over.head.tags,
                text=over.text,
                by=over.note.by,
                at=over.note.at,
                mark=over.head.mark,
                found=True,
            )
            self.versions.add(head.note, theirs)
        mark = head.mark.with_(whose.mark)
        version = Kept(
            number=number + 1, title=title, tags=head.tags, text=text, by=whose.by, at=now, undoes=undoes, mark=mark
        )
        self.versions.add(head.note, version)
        # Who writes a note themselves stands for it. A press on Undo says nothing about what comes back, and hz writes
        # on the page of a Heinzel without keeping a version, so nobody has confirmed all that is there. Another tag or
        # title from the person, or taking one back, leaves the text its writer's, with its day and its earlier checks.
        person = whose.by == NoteBy() and head.kind != PAGE_OF
        same = person and before is not None and before.text == text and not by_hand(before.head, before.text)
        by, at = (head.by, head.at or now) if same else (whose.by, now)
        more = head.more
        if undoes is not None:
            more = without_check(more, next(each.at for each in kept if each.number == undoes))
            if same and (first := since_when(kept, text)) is not None:
                by, at = first.by, first.at
        more = with_checks(more, now, person=person and stands and undoes is None, same_text=same)
        if head.facts.get(PERSON) is True:  # whichever Mac wrote it last has the highest count
            said = head.facts.get("count")
            counts = [each.count for each in (before, over) if each is not None]
            known = max([*counts, said if isinstance(said, int) else 0])
            head = replace(head, facts={**head.facts, "count": known + 1})
        head = replace(head, version=version.number, by=by, at=at, mark=mark, away=None, more=more)
        self.folder.write(path, as_file(title, head, text))

    def mend(self, other: Indexed, old: str, new: str) -> bool:
        """Let the links of another note lead to the new file; what is not written here stays as it is."""
        if other.workspace != self.folder.own:
            return False
        raw = self.folder.read(other.path)
        head, text = taken_off(raw)
        now = with_new_title(text, other.folder, old, new)
        if now == text or head.broken:
            return False
        before = raw[: len(raw) - len(text)] if raw.endswith(text) else ""
        if head.note and not by_hand(head, text):  # still hz's text, so it is not taken for one written by hand
            before = before.replace(f'{_MARK_OF_TEXT}"{print_of(text)}"', f'{_MARK_OF_TEXT}"{print_of(now)}"', 1)
        self.folder.write(other.path, before + now)
        return True

    def _mine(self, look: Look, note: str) -> Open:
        """A note that is written here.

        Raises:
            HeinzelError: If it is a copy, or its head can't be read.
        """
        found = self.open(look, note)
        if found.note.workspace != self.folder.own:
            msg = (
                f"“{found.note.title}” is written in {found.note.workspace}, and only read here. Write what is "
                "new into a note of this workspace with the same title: both are found together"
            )
            raise HeinzelError(msg)
        self._pages |= {found.note.about} - {""}
        return found

    def _written(  # noqa: PLR0913, PLR0917 - all a writer hears
        self, look: Look, note: str, title: str, path: str, did: Did, text: str
    ) -> Written:
        missing = tuple(
            dict.fromkeys(
                link.title
                for link in links_in(text, path.rpartition("/")[0])
                if key_of(link.title) != key_of(title) and look.titled(link.title) is None
            )
        )
        return Written(note, title, path, did, missing)

    def page_of(self, session: str) -> Open | None:
        """The page of a Heinzel that lives here, as it is now."""
        with self.looking() as look:
            found = look.page_of(session)
        return self.opened(found) if found is not None else None

    def page(
        self, session: str, name: str, make: Callable[[Head, str], tuple[Head, str]], whose: Whose, *, version: bool
    ) -> Open:
        """Change the page of a Heinzel, or make it; `make` gets it as it is now, while nobody else writes.

        `version`: keep what stood there, for Undo. Its title is the `name`, or that with a number if it is taken.

        Raises:
            HeinzelError: If the page can't be read or written.
        """
        with self.writing(), self.looking() as look:
            found = look.page_of(session)
            title = self._free(look, name, found)
            before = self.opened(found) if found is not None else None
            old = before.head if before is not None else Head(note=new_id(), kind=PAGE_OF, facts={"profile": session})
            head, text = make(old, before.text if before is not None else "")
            path = found.path if found is not None else f"{self.folder.own}/{PAGES}/{title}{ENDING}"
            text = fit(text, look, path.rpartition("/")[0], self.folder.root)
            head = replace(head, mark=head.mark.with_(whose.mark))
            if before is not None and (title, text, head) == (before.note.title, before.text, before.head):
                self._same = True
                return before  # nearly always: it is asked for at the beginning of each answer
            if before is None or (title, text, head.tags) != (before.note.title, before.text, before.head.tags):
                self._pages.add(session)  # not for what hz knows of it, as its look, which its journal has told
            if before is None:
                self._put(path, title, head, text, whose, before=None)
            elif title != before.note.title:
                did = self._next(look, replace(before, head=head), whose, title, text, head.tags)
                path = did.file
            elif version and (text, head.tags) != (before.text, before.head.tags):
                self._put(path, title, head, text, whose, before=before)
            else:
                self.folder.write(path, as_file(title, head, text))
        with self.looking() as look:
            now = look.page_of(session)
            if now is None:
                msg = "The page of this Heinzel could not be kept"
                raise HeinzelError(msg)
            return self.opened(now)

    def person(
        self,
        whose: Whose,
        title: str,
        make: Callable[[Look], tuple[Open | None, Head, str]],
        *,
        undoes: int | None = None,
    ) -> Written:
        """Write the profile of the person (`_person_profile`); nobody who follows a tag is told.

        `make` gives the file that stands here, the head and the text of the new one, while nobody else writes.
        """
        with self.writing(), self.looking() as look:
            before, head, text = make(look)
            title = before.note.title if before is not None else title
            path = before.note.path if before is not None else f"{self.folder.own}/{title}{ENDING}"
            head = replace(head, note=head.note or (before.note.note if before is not None else new_id()))
            self._put(path, title, head, text, whose, before=before, over=self._over(look), undoes=undoes)
            did: Did = "undone" if undoes is not None else "changed" if before is not None else "made"
            return self._written(look, head.note, title, path, did, text)

    def _free(self, look: Look, name: str, page: Indexed | None) -> str:
        """The name of a Heinzel as the title of its page; with a number while something else is called so."""
        title, number = title_of(name), 1
        if is_kept_name(title):
            title, number = f"{title} 2", 2
        while (there := look.titled(title)) is not None and there.workspace == self.folder.own:
            if page is not None and there.id == page.id and key_of(there.title) == key_of(title):
                break
            if key_of(there.title) != key_of(title):
                break  # only an old name of something else
            number += 1
            title = f"{title_of(name)} {number}"
        return title

    # Take back --------------------------------------------------------------------------------------------------------

    def undo(self, whose: Whose, note: str) -> Written:
        """Take the last version back that is not taken back yet; taking back the first one deletes the note.

        Raises:
            HeinzelError: If there is nothing to take back.
        """
        with self.looking() as look:
            found = self.open(look, note)
        # What stood before the last change of the profile may be the text of another Mac.
        if found.note.about == PERSON and found.note.workspace == self.folder.own:
            from heinzel.modules.heinzel._person_profile import undo_profile  # noqa: PLC0415 - as in `_over`

            return undo_profile(self, whose.by, found.version)
        with self.writing(), self.looking() as look:
            now = self._mine(look, note)
            kept = self.versions.all(now.head.note)
            if not now.head.note or not kept or by_hand(now.head, now.text):
                msg = f"“{now.note.title}” was written with an editor last; take that back there"
                raise HeinzelError(msg)
            stands = not_taken_back(kept)
            if len(stands) == 1:
                did, news = self._away(now, whose), "It was deleted"
            else:
                last, target = stands[-1], stands[-2]
                # A stranger's words that come back are a stranger's again, also when a person has cleared others since.
                now = replace(now, head=replace(now.head, mark=now.head.mark.with_(target.mark)))
                title = title_again(self, look, now, target.title)
                again = [name for name in now.head.aliases if key_of(name) != key_of(title)]
                did = self._next(look, now, whose, title, target.text, target.tags, undoes=last.number, aliases=again)
                news = news_in(now.text, target.text) and "Its last change was taken back"
        return self._after(whose, did, news, now.head.tags, now.note.mark.with_(now.head.mark))

    # Delete -----------------------------------------------------------------------------------------------------------

    def delete(self, whose: Whose, note: str) -> Written:
        """Take a note out of the folder and every list; it lies in the trash for 30 days.

        Raises:
            HeinzelError: If it is a copy, or the page of a Heinzel.
        """
        with self.writing(), self.looking() as look:
            found = self._mine(look, note)
            if found.note.about not in {"", PERSON}:
                msg = f"This is the page of {found.note.title}; it goes when {found.note.title} is retired"
                raise HeinzelError(msg)
            did = self._away(found, whose)
        return self._after(whose, did, "It was deleted", found.head.tags, found.note.mark)

    def texts(self, note: str) -> list[tuple[str, NoteMark]]:
        """What stands in every file of this note here, in the folder and in the trash, as it is on the disk now.

        With each text comes what it was written after: what its head says, and what hz knows of it. A head that can't
        be read may have said anything.

        Raises:
            HeinzelError: If one can't be read now.
        """
        with self.looking() as look:
            here = [each for each in look.all() if each.note == note and each.workspace == self.folder.own]
        there = [(each.path, each.mark) for each in here]
        there += [(path, gone.note.mark) for path, gone in self.trash() if gone.note.note == note]
        found = list[tuple[str, NoteMark]]()
        for path, known in there:
            head, text = taken_off(self.folder.read(path))
            found.append((text, known.with_(head.mark).with_(NoteMark(strangers=head.broken))))
        return found

    def leave(self, note: str, known: Collection[str]) -> bool:
        """Take the page or the diary of a Heinzel that moved out of this workspace, with every version of it.

        It is the same note there. Lying in the trash here, it would outlast being deleted for good where it lives.
        False when something stands there that is not `known` to its caller: then nothing goes.
        """
        with self.writing(), self.looking() as look:
            if any(text not in known for text, _ in self.texts(note)):
                return False
            here = [each.path for each in look.all() if each.note == note and each.workspace == self.folder.own]
            for path in (*here, *(path for path, gone in self.trash() if gone.note.note == note)):
                self.folder.take_away(path)
            self.versions.drop(note)
        return True

    def _meant(self, tags: Iterable[str], look: Look) -> tuple[list[str], tuple[str, ...]]:
        """The tags for these words, and the ones among them that are new."""
        from heinzel.modules.heinzel._note_tags import Tags  # noqa: PLC0415 - it needs the notes itself

        return Tags(self).meant(tags, look.tag_counts())

    def _after(self, whose: Whose, did: Written, news: str, tags: Iterable[str], mark: NoteMark) -> Written:
        """Once a note is written and nobody waits any more, those who follow one of its tags hear of it."""
        from heinzel.modules.heinzel._topics import tell  # noqa: PLC0415 - it needs the notes itself

        did = replace(did, news=news, tags=frozenset(tags), marked=bool(mark))
        tell(self.kernel, did, whose.by)
        return did

    def _away(self, found: Open, whose: Whose) -> Written:
        now, note = datetime.now(UTC), found.head.note or found.note.note
        title = found.note.title
        path = f"{TRASH}/{self.folder.own}/{title} {now:%Y-%m-%d %H%M%S} {secrets.token_hex(2)}{ENDING}"
        by, session = whose.by.name, whose.by.heinzel or ""
        aliases = [title, *found.head.aliases]
        head = replace(found.head, note=note, away=now, away_by=by, away_heinzel=session, aliases=aliases)
        if by_hand(found.head, found.text):  # so that it is still the person's text when it comes back
            head = replace(head, by=NoteBy(), at=found.note.at)
        self.folder.write(path, as_file(title, head, found.text))
        self.folder.take_away(found.note.path)
        self.tidy(now)
        return Written(note, title, path, "away")

    def trash(self) -> list[tuple[str, Open]]:
        """What lies in the trash, the newest first, each with its path there."""
        found = list[tuple[str, Open]]()
        for path in self.folder.in_trash():
            with contextlib.suppress(HeinzelError):
                raw = self.folder.read(path)
                head, text = taken_off(raw)
                title = head.aliases[0] if head.away and head.aliases else path.rpartition("/")[2][: -len(ENDING)]
                away = head.away or datetime.fromtimestamp((self.folder.root / path).stat().st_mtime, UTC)
                note = Indexed(
                    id=0,
                    path=path,
                    note=head.note,
                    workspace=self.folder.own,
                    title=title,
                    at=away,
                    by=head.by,
                    mark=head.mark,
                    tags=head.tags,
                    begins=text[:160],
                    kind=head.kind,
                )
                found.append((path, Open(note, head, text.strip("\n"))))
        return sorted(found, key=lambda each: each[1].note.at, reverse=True)

    def deleted(self, title: str) -> Open | None:
        """The note with this title or id that was deleted last, if it is still in the trash."""
        key = key_of(title)
        return next((each for _, each in self.trash() if key in {key_of(each.note.title), each.note.note}), None)

    def bring_back(self, whose: Whose, note: str) -> Written:
        """Take a note out of the trash; another one that has its title by now keeps it.

        Raises:
            HeinzelError: If it is not there.
        """
        from heinzel.modules.heinzel._note_erase import spare  # noqa: PLC0415 - it needs the notes itself

        with self.writing(), self.looking() as look:
            path, found = next(
                ((path, each) for path, each in self.trash() if note in {each.note.note, each.note.title}), ("", None)
            )
            if found is None:
                msg = "This note is not in the trash; after 30 days it is gone"
                raise HeinzelError(msg)
            title, number = found.note.title, 1
            while (
                is_kept_name(title)
                or look.titled(title) is not None
                or self.folder.there(f"{self.folder.own}/{title}{ENDING}")
            ):
                number += 1
                title = f"{found.note.title} {number}"
            head = replace(
                found.head,
                away=None,
                away_by="",
                away_heinzel="",
                note=found.note.note or new_id(),
                aliases=found.head.aliases[1:],
            )
            spare(self, head.note)  # before the file is back: what is called off too early harms nobody
            target = f"{self.folder.own}/{title}{ENDING}"
            self.folder.write(target, as_file(title, head, found.text))
            self.folder.take_away(path)
            did = self._written(look, head.note, title, target, "back", found.text)
        return self._after(whose, did, "It is back from the trash", head.tags, head.mark)

    def drop(self, note: str) -> None:
        """Delete one note of the trash for good, its versions too unless it is in the folder; only a person does that.

        Raises:
            HeinzelError: If it is not in the trash.
        """
        from heinzel.modules.heinzel._note_erase import drop_file  # noqa: PLC0415 - it needs the notes itself

        with self.writing():
            path = next((path for path, each in self.trash() if each.note.note == note), None)
            if path is None:
                msg = "This note is not in the trash"
                raise HeinzelError(msg)
            drop_file(self, path, note)

    def tidy(self, now: datetime | None = None) -> int:
        """Delete for good what has been in the trash for 30 days, and its versions with its last file; how many went.

        So do the copies from other workspaces, which have no versions here. What hz did not put there has no such
        moment in its head: it is the person's, and stays. While nobody can tell if a note has another file, it waits.
        """
        from heinzel.modules.heinzel._note_erase import drop_file  # noqa: PLC0415 - it needs the notes itself

        gone, until = 0, (now or datetime.now(UTC)) - IN_TRASH
        for path, each in self.trash():
            if each.head.away is not None and each.head.away < until:
                with contextlib.suppress(HeinzelError):
                    drop_file(self, path, each.note.note)
                    gone += 1
        return gone + self.folder.tidy_copies(until)


__all__ = ["IN_TRASH", "PAGES", "PAGE_OF", "ChangedMeanwhileError", "NoteBook", "Open", "ThereAlreadyError", "between"]

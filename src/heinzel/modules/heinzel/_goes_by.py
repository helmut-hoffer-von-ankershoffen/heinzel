"""All that a Heinzel goes by, in the order it counts, and the instruction files one by one (ADR 0242).

What its person says in the chat comes before all of it. Then come their profile, hz's rules, what it is there for, what
it learned and its skills; last the instruction files of each folder it was given, from the top down. Nothing here is
written: to look at the files takes none of them.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._about_itself",
    "heinzel.modules.heinzel._context",
    "heinzel.modules.heinzel._context_had",
    "heinzel.modules.heinzel._dream_heard",
    "heinzel.modules.heinzel._given_folders",
    "heinzel.modules.heinzel._instruction_kept",
    "heinzel.modules.heinzel._instruction_turn",
    "heinzel.modules.heinzel._instructions",
    "heinzel.modules.heinzel._job_journal",
    "heinzel.modules.heinzel._job_records",
    "heinzel.modules.heinzel._note_book",
    "heinzel.modules.heinzel._older_in_memory",
    "heinzel.modules.heinzel._person_profile",
    "heinzel.modules.heinzel._skill_shelf",
    "heinzel.modules.heinzel._skill_tools",
    "heinzel.modules.heinzel._space_changes",
    "heinzel.modules.heinzel._turn_talk",
]

import contextlib
import json
import sqlite3
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from functools import cached_property
from pathlib import Path
from typing import TYPE_CHECKING, Literal

from pydantic import Field, ValidationError

from heinzel import HeinzelError, SessionEvent
from heinzel.modules.heinzel._about_itself import LEFT_OUT, about_itself
from heinzel.modules.heinzel._context import said_of_itself
from heinzel.modules.heinzel._context_had import Had, had_by, sum_of, words_of
from heinzel.modules.heinzel._dream_heard import learned
from heinzel.modules.heinzel._given_folders import folders_of
from heinzel.modules.heinzel._instruction_kept import HeardOf, Stands
from heinzel.modules.heinzel._instruction_turn import TurnInstructions, tops
from heinzel.modules.heinzel._instructions import Instructs, Why
from heinzel.modules.heinzel._job_journal import JobJournal
from heinzel.modules.heinzel._job_records import facts_of
from heinzel.modules.heinzel._note_book import NoteBook
from heinzel.modules.heinzel._older_in_memory import profile_of
from heinzel.modules.heinzel._person_profile import person_profile, profile_line
from heinzel.modules.heinzel._session_models import SessionId
from heinzel.modules.heinzel._skill_shelf import SkillShelf
from heinzel.modules.heinzel._skill_tools import skills_line
from heinzel.modules.heinzel._space_changes import YOU
from heinzel.modules.heinzel._turn_talk import line
from heinzel.spec._model import BaseModel

if TYPE_CHECKING:
    from heinzel import Kernel
    from heinzel.modules.heinzel._session_crud import SessionCrud
    from heinzel.modules.heinzel._space_changes import Change

type Whom = Literal["you", "heinzel", "hz", "unknown"]


class GoesByRow(BaseModel):
    """One thing it goes by."""

    kind: Literal["profile", "rules", "role", "learned", "skills", "file"] = Field(description="What it is.")
    name: str = Field(default="", description="The name of a file; the app has the words for everything else.")
    folder: str = Field(default="", description="Of a file: the folder you gave, with its whole path.")
    folder_name: str = Field(default="", description="What that folder is called.")
    path: str = Field(default="", description="Of a file: its place from that folder on.")
    named_in: str = Field(default="", description="The instruction file that names this one, where hz did not open it.")
    letters: int = Field(default=0, ge=0, description="How long the text is.")
    number: int | None = Field(default=None, ge=0, description="How many skills, or lessons.")
    at: datetime | None = Field(default=None, description="When it was changed last.")
    by: Whom = Field(
        default="unknown", description="Who changed it last; `unknown`: you or another program, as far as hz can tell."
    )
    by_name: str = Field(default="", description="The name of that Heinzel; empty when it is gone.")
    state: Literal["on", "off", "waits", "not-taken", "none"] = Field(
        description="`waits`: somebody else than you may have changed it, and that counts once you say yes. "
        "`none`: none there."
    )
    outside: bool = Field(
        default=False,
        description="While it waits and `by` is no Heinzel: whether it came from the web. "
        "If not, hz can't tell who made it.",
    )
    why: Why = Field(default="", description="Why a file is not taken.")
    same_as: str = Field(default="", description="The file with the same text, which counts instead.")
    goes_on: bool = Field(default=False, description="While it waits: whether its text from before goes on counting.")
    last: Literal["yes", "part", "no", "unknown"] = Field(
        default="unknown", description="Whether the last answer had it; `unknown`: hz has not kept that."
    )
    changed: bool = Field(default=False, description="Whether hz knows that the last answer had another text of it.")
    ref: str | None = Field(default=None, description="What `context-text` takes to show it word for word.")
    digest: str = Field(default="", description="The fingerprint of the text; a yes names it.")


class GoesByClosed(BaseModel):
    """A folder that can't be used now."""

    name: str = Field(description="What it is called.")
    why: str = Field(description="Why, in a sentence.")


class GoesBy(BaseModel):
    """What a Heinzel goes by, in the order in which it counts."""

    session_id: SessionId = Field(description="The Heinzel.")
    turn_id: str | None = Field(description="The turn of its last answer; null when there is none.")
    recorded: bool = Field(description="Whether hz kept what that answer had.")
    folders: int = Field(ge=0, description="How many folders you gave it.")
    whole: bool = Field(
        default=True, description="Whether hz looked through all of them; a very large one it does not."
    )
    closed: list[GoesByClosed] = Field(default=[], description="The folders that can't be used now.")
    rows: list[GoesByRow] = Field(description="The things, those that count most first; the files last, by folder.")


class InstructionChanges(BaseModel):
    """The text of an instruction file that counts for a Heinzel, and what the file says now."""

    session_id: SessionId = Field(description="The Heinzel.")
    folder: str = Field(description="The folder you gave.")
    path: str = Field(description="The file, from that folder on.")
    before: str = Field(description="What was taken last; empty when nothing was.")
    after: str = Field(description="What the file says now, without what looks like a key.")
    digest: str = Field(description="The fingerprint of `after`: a yes takes exactly this.")
    waits: bool = Field(description="Whether it waits for your yes.")


@dataclass
class GoesByReader:
    """Looks up what one Heinzel goes by; it changes nothing."""

    kernel: "Kernel"
    crud: "SessionCrud"
    session: str

    @cached_property
    def _events(self) -> list[SessionEvent]:
        return list(self.crud.repository.control_read(self.session).events)

    @cached_property
    def turn(self) -> str | None:
        """The turn of its last answer."""
        return next((each.turn for each in reversed(self._events) if each.kind == "message.replied"), None)

    @cached_property
    def instructions(self) -> TurnInstructions:
        """Its instruction files, as a turn would get them."""
        return TurnInstructions(self.kernel, self.crud, self.session, None, sees=lambda _whose: None)

    def all(self) -> GoesBy:
        """Everything, in its order."""
        given = folders_of(self.crud, self.session)
        own = [self._profile(), self._rules(), self._role(), self._learned(), self._skills()]
        rows, whole = [each.model_copy(update=self._last(each)) for each in own], True
        for folder in tops(each.path for each in given if not each.why):
            files, seen = self.instructions.files(folder).everywhere()
            whole = whole and seen
            rows += self._files(folder, files)
        return GoesBy(
            session_id=self.session,
            turn_id=self.turn,
            recorded=self._had is not None or self._heard is not None,
            folders=len(given),
            whole=whole,
            closed=[GoesByClosed(name=each.name, why=each.why) for each in given if each.why],
            rows=rows,
        )

    # hz's own ---------------------------------------------------------------------------------------------------------

    def _profile(self) -> GoesByRow:
        try:
            now = person_profile(self.kernel)
        except (HeinzelError, OSError, sqlite3.Error):
            return GoesByRow(kind="profile", state="none")
        if not now.text:
            return GoesByRow(kind="profile", state="none" if now.on else "off")
        by: Whom = "heinzel" if now.by.heinzel else "hz" if now.by.name else "you"
        return GoesByRow(
            kind="profile",
            letters=now.letters,
            at=now.at,
            by=by,
            by_name=now.by.name if now.by.heinzel else "",
            state="on" if now.on else "off",
            ref="profile",
            digest=sum_of(now.heard),
        )

    @cached_property
    def _had(self) -> Had | None:
        """What stood before the AI for the last answer, as far as hz has kept it."""
        return had_by(self.crud, self.session, self._events, self.turn) if self.turn is not None else None

    @cached_property
    def _said(self) -> list[str]:
        """Hz's sentences among it."""
        lines = [each.sum for each in self._had.lines if each.whose == "said"] if self._had is not None else []
        kept = (words_of(self.crud, self.session, self._events, each) for each in lines)
        return [str(json.loads(each)["text"]) for each in kept if each]

    def _last(self, row: GoesByRow) -> dict[str, object]:
        """Whether the last answer had this, and had it as it is now."""
        if self._had is None:
            return {}
        had, now = "", ""
        if row.kind == "rules":
            had = now = self._had.rules.sum  # they come with hz, and no row says that hz is another one
        elif row.kind == "profile":
            had = next((each.sum for each in self._had.lines if each.whose == "profile"), "")
            now = _sum_of_line(profile_line(self.kernel))
        elif row.kind == "learned":
            had = next((each.sum for each in self._had.lines if (each.whose, each.id) == ("notes", "learned")), "")
            lessons = learned(NoteBook(self.kernel), self.session) if had else None
            now = sum_of(line(lessons)) if lessons is not None else ""
        elif row.kind == "role":
            had = str(said_of_itself(self._said).get("you_are_there_for", ""))
            now = str(said_of_itself([about_itself(self.crud, self.session) or ""]).get("you_are_there_for", ""))
            if had == LEFT_OUT or had.endswith("(heinzel_read has the rest)"):
                now = had  # nobody can tell from this whether it was another one
        elif row.kind == "skills":
            now = skills_line(self.kernel, self.session) or ""
            begins = now.partition("\n- ")[0]
            had = next((each for each in self._said if begins and each.startswith(begins)), "")
        return {"last": "yes" if had else "no", "changed": bool(had and row.state == "on" and had != now)}

    @staticmethod
    def _rules() -> GoesByRow:
        return GoesByRow(kind="rules", by="hz", state="on", ref="rules")

    def _role(self) -> GoesByRow:
        text, said = "", facts_of(self._events).role
        with contextlib.suppress(HeinzelError, OSError, ValidationError):
            text = JobJournal(self.crud).standing(self.session).role
        if said is None or not text:
            return GoesByRow(kind="role", state="none")
        by: Whom = "heinzel" if said.turn else "you"
        name = self._called(self.session) if said.turn else ""
        return GoesByRow(kind="role", letters=len(text), at=said.ts, by=by, by_name=name, state="on", ref="role")

    def _learned(self) -> GoesByRow:
        with contextlib.suppress(HeinzelError, OSError, sqlite3.Error):
            book = NoteBook(self.kernel)
            page, said = book.page_of(self.session), learned(book, self.session)
            lessons = said["lessons"] if said is not None else None
            if page is not None and isinstance(lessons, list) and lessons:
                return GoesByRow(
                    kind="learned",
                    letters=sum(len(str(each)) for each in lessons),
                    number=len(lessons),
                    at=page.note.at,
                    by="heinzel" if page.note.by.heinzel else "hz" if page.note.by.name else "you",
                    by_name=page.note.by.name if page.note.by.heinzel else "",
                    state="on",
                    ref=f"note:{page.note.note}",
                )
        return GoesByRow(kind="learned", number=0, state="none")

    def _skills(self) -> GoesByRow:
        number = 0
        with contextlib.suppress(HeinzelError, OSError, sqlite3.Error):
            number = len(SkillShelf(self.kernel).for_(self.session))
        return GoesByRow(kind="skills", number=number, state="on" if number else "none")

    # The files --------------------------------------------------------------------------------------------------------

    @cached_property
    def _heard(self) -> dict[str, HeardOf] | None:
        """The files the last answer had, by their places; None when hz has not kept it."""
        found = self.instructions.book().heard(self.turn) if self.turn is not None else None
        if found is None:  # an answer that is kept and says nothing of files had none
            return {} if self._had is not None else None
        return {each.place: each for each in found}

    def _files(self, folder: Path, files: list[Instructs]) -> Iterator[GoesByRow]:
        for each in self.instructions.book().stands(folder, files):
            yield self._file(folder, each)
            for named in each.file.named:
                yield GoesByRow(
                    kind="file",
                    name=named.path.rpartition("/")[2],
                    folder=str(folder),
                    folder_name=folder.name,
                    path=named.path,
                    named_in=each.file.path,
                    state="not-taken",
                    why=named.why,
                )

    def _file(self, folder: Path, each: Stands) -> GoesByRow:
        file, taken = each.file, each.state != "not-taken"
        change, heard = self._changed(folder, file), (self._heard or {}).get(str(folder / file.path))
        by = next((one for one in change.whose if one.session != YOU), None) if change is not None else None
        return GoesByRow(
            kind="file",
            name=file.path.rpartition("/")[2],
            folder=str(folder),
            folder_name=folder.name,
            path=file.path,
            letters=len(file.text),
            at=datetime.fromtimestamp(file.at, UTC) if file.at is not None else None,
            by="heinzel" if by is not None else "unknown",
            by_name=self._called(by.session) if by is not None else "",
            state=each.state,
            outside=each.outside,
            why=file.why,
            same_as=file.same_as,
            goes_on=each.state == "waits" and bool(each.text),
            last="unknown" if self._heard is None else "no" if heard is None else "yes" if heard.whole else "part",
            changed=taken and heard is not None and heard.digest != file.digest,
            ref=f"instructions:{file.digest}" if taken else None,
            digest=file.digest if taken else "",
        )

    def _changed(self, folder: Path, file: Instructs) -> "Change | None":
        """The change by a Heinzel that made it what it is, or one of the files it takes in."""
        makers = self.instructions.makers
        if makers is None or file.why:
            return None
        found = (makers.of(folder / part).change for part in dict.fromkeys((file.path, *file.parts)))
        with contextlib.suppress(HeinzelError):
            return next((each for each in found if each is not None), None)
        return None

    def _called(self, session: str) -> str:
        """What a Heinzel is called now; empty when it is gone."""
        try:
            return profile_of(self.crud, session).name if session else ""
        except (HeinzelError, OSError, ValidationError):
            return ""

    # One file ---------------------------------------------------------------------------------------------------------

    def one(self, folder: str, path: str) -> tuple[Path, Stands]:
        """One instruction file of a folder this Heinzel has.

        Raises:
            HeinzelError: If it has no such folder, or there is no such file.
        """
        top = next(
            (e for e in tops(e.path for e in folders_of(self.crud, self.session) if not e.why) if str(e) == folder),
            None,
        )
        if top is None:
            msg = "This Heinzel doesn't have this folder"
            raise HeinzelError(msg)
        files = self.instructions.files(top).on_the_way(path.rpartition("/")[0])
        found = next((each for each in files if each.path == path), None)
        if found is None:
            msg = f"There is no instruction file “{path}” in this folder now"
            raise HeinzelError(msg)
        return top, self.instructions.book().stands(top, [found])[0]

    def changes(self, folder: str, path: str) -> InstructionChanges:
        """What counted before, and what the file says now."""
        top, each = self.one(folder, path)
        book = self.instructions.book()
        took = book.took(top, path)
        return InstructionChanges(
            session_id=self.session,
            folder=folder,
            path=path,
            before=(book.text(took.digest) or "") if took is not None else "",
            after=each.file.text,
            digest=each.file.digest,
            waits=each.state == "waits",
        )


def _sum_of_line(text: str | None) -> str:
    return sum_of(line({"role": "system", "text": text})) if text else ""


__all__ = ["GoesBy", "GoesByClosed", "GoesByReader", "GoesByRow", "InstructionChanges"]

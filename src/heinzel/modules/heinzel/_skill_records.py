"""What hz keeps of a skill: a version whole, its line in the list, and what may stand in one (ADR 0237).

A file of its own, which no published hz has loaded (ADR 0180).
"""

import json
import sqlite3
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Final

from pydantic import AwareDatetime, Field

from heinzel import HeinzelError
from heinzel.modules.heinzel._note_models import NoteBy
from heinzel.modules.heinzel._skill_folder import Contents
from heinzel.modules.heinzel._skill_models import SkillHow, SkillNeed, SkillState, SkillVersion
from heinzel.modules.heinzel._skill_text import SkillText, cleaned, needs_in, taken_apart
from heinzel.spec._model import BaseModel
from heinzel.spec._skill_declarations import (
    MAX_FILE,
    MAX_FILES,
    MAX_SKILL_FILE,
    SECRETS,
    SKILL_FILE,
    relative_path,
)

_THEIRS: Final = 200
"""The most letters of a stranger's description that go along with every talk."""


MOST_SAID: Final = 3
"""So many messages of the person a version can rest on."""


class SkillSaid(BaseModel):
    """Where the person said what a version rests on: the place of the message, never its words."""

    session: str
    seq: int


@dataclass(frozen=True, slots=True)
class Reason:
    """Whose idea a version was, whether it had the person's yes on a card, and where they said what it rests on."""

    how: SkillHow = ""
    yes: bool = False
    said: tuple[SkillSaid, ...] = ()


NO_REASON: Final = Reason()


class Kept(BaseModel):
    """One version, whole."""

    number: int
    name: str
    files: dict[str, str]
    by: NoteBy
    at: AwareDatetime
    what: str
    why: str = ""
    undoes: int | None = None
    after_reading: bool = False
    """Whether its writer had read private data or a stranger's words: it may repeat them, also after the yes."""
    how: SkillHow = ""
    yes: bool = False
    said: list[SkillSaid] = Field(default_factory=list[SkillSaid], max_length=MOST_SAID)
    """These three are empty in a version from before they were kept, and in one that took something back."""

    def seen(self) -> SkillVersion:
        """The same without its text."""
        return SkillVersion(
            number=self.number,
            by=self.by,
            at=self.at,
            what=self.what,
            why=self.why,
            undoes=self.undoes,
            after_reading=self.after_reading,
            how=self.how,
            yes=self.yes,
        )


@dataclass(frozen=True, slots=True)
class Known:
    """A skill as hz knows it."""

    id: str
    name: str
    state: SkillState
    version: int
    print: str
    description: str
    files: tuple[str, ...]
    needs: tuple[SkillNeed, ...]
    left_out: tuple[str, ...]
    by: NoteBy
    at: datetime
    source: str
    gone: datetime | None
    was: SkillState = "on"
    """In the trash: what it was before."""
    after_reading: bool = False
    """Whether the version that counts was written after reading something private or from outside."""

    @property
    def brief(self) -> str:
        """What it is for, as every Heinzel hears it unasked: only the beginning where somebody else wrote it."""
        most = _THEIRS if self.source else len(self.description)
        return self.description if len(self.description) <= most else f"{self.description[: most - 1].rstrip()}…"


@dataclass(frozen=True, slots=True)
class Opened:
    """A skill with all it says."""

    known: Known
    text: SkillText
    texts: dict[str, str]
    """The files beside its SKILL.md."""


class ThereAlreadyError(HeinzelError):
    """A skill of this name is there, so whoever writes goes on with that one."""

    def __init__(self, known: Known) -> None:
        super().__init__(f"There is a skill “{known.name}” already")
        self.known = known


class ChangedMeanwhileError(HeinzelError):
    """The skill is another one than its writer had before them."""

    def __init__(self, name: str) -> None:
        super().__init__(f"Somebody changed “{name}” in the meantime, so nothing was written over")


def print_of(files: Mapping[str, str]) -> str:
    """These very files in a few letters."""
    from heinzel.services.ai._skill_files import fingerprint  # noqa: PLC0415 - only where a skill is read

    return fingerprint({path: text.encode(errors="replace") for path, text in files.items()})


def checked(files: Mapping[str, str]) -> dict[str, str]:
    """The files somebody writes, as they may stand in a skill.

    Raises:
        HeinzelError: If a path leaves the folder, or a text is too long or holds a key.
    """
    if len(files) > MAX_FILES + 1:
        msg = f"A skill has at most {MAX_FILES} files beside its steps"
        raise HeinzelError(msg)
    found = dict[str, str]()
    for path, text in files.items():
        try:
            relative_path(path)
        except ValueError:
            msg = f"“{path}” is no path in the folder of the skill, such as references/list.md"
            raise HeinzelError(msg) from None
        if any(part.startswith(".") or not part for part in path.split("/")) or "\\" in path:
            msg = f"“{path}” is hidden or no plain path; name it like references/list.md"
            raise HeinzelError(msg)
        now = cleaned(text)
        if len(now.encode(errors="replace")) > (MAX_SKILL_FILE if path == SKILL_FILE else MAX_FILE):
            msg = f"“{path}” is too long for a skill"
            raise HeinzelError(msg)
        if SECRETS.search(now):
            msg = f"“{path}” looks like it holds a key or password; a skill only says where such a thing is"
            raise HeinzelError(msg)
        found[path] = now
    return found


def opened_of(known: Known, files: Mapping[str, str]) -> Opened:
    """A skill from its files."""
    rest = {path: text for path, text in sorted(files.items()) if path != SKILL_FILE}
    return Opened(known, taken_apart(files[SKILL_FILE]), rest)


def written(description: str, body: str, head: Mapping[str, Any]) -> SkillText:
    """What somebody wrote, as it can stand in a SKILL.md.

    Raises:
        HeinzelError: If it says not what it is for, or how it is done.
    """
    said = SkillText(" ".join(cleaned(description).split()), cleaned(body).strip("\n"), dict(head))
    if not said.description:
        msg = "Say in `description` what the skill is for and when to use it"
        raise HeinzelError(msg)
    if not said.body.strip():
        msg = "Write in `steps` how it is done"
        raise HeinzelError(msg)
    return said


def about_of(text: SkillText, found: Contents, *, marked: bool = False) -> str:
    """What the list tells of a skill without opening it."""
    files = [path for path in sorted(found.texts) if path != SKILL_FILE]
    return json.dumps(
        {
            "description": text.description,
            "files": files,
            "needs": needs_in(text.head, files),
            "left_out": found.left_out,
            "after_reading": marked,
        },
        ensure_ascii=False,
    )


def known_of(row: sqlite3.Row) -> Known:
    """A skill from its line in the list."""
    about = json.loads(row["about"])
    return Known(
        id=row["id"],
        name=row["name"],
        state=row["state"],
        version=row["version"],
        print=row["print"],
        description=about["description"],
        files=tuple(about["files"]),
        needs=tuple(about["needs"]),
        left_out=tuple(about["left_out"]),
        by=NoteBy.model_validate_json(row["writer"]),
        at=datetime.fromisoformat(row["at"]),
        source=row["source"],
        gone=datetime.fromisoformat(row["gone"]) if row["gone"] else None,
        was=row["was"],
        after_reading=about["after_reading"],
    )


__all__ = [
    "NO_REASON",
    "ChangedMeanwhileError",
    "Kept",
    "Known",
    "Opened",
    "Reason",
    "SkillSaid",
    "ThereAlreadyError",
    "about_of",
    "checked",
    "known_of",
    "opened_of",
    "print_of",
    "written",
]

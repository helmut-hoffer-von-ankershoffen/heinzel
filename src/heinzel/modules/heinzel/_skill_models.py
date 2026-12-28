"""A skill as the person sees it, and what a Heinzel asks about one (ADR 0237).

The record of a skill itself is the one every AI path of hz reads, `Skill` (ADR 0061). Here is what stands beside it:
who wrote it, where it came from, who uses it and how that went. From 0.9.99rc88 on, an hz whose files are replaced
beneath it may hold an older one of this file in memory (ADR 0180).
"""

from typing import Annotated, Final, Literal

from pydantic import AwareDatetime, ConfigDict, Field, StringConstraints

from heinzel.modules.heinzel._note_models import NoteBy
from heinzel.modules.heinzel._skill_reason import SkillHow
from heinzel.spec._model import BaseModel
from heinzel.spec._skill_declarations import MAX_DESCRIPTION, MAX_NAME, MAX_SKILL_FILE, SKILL_NAME

SkillState = Literal["on", "waits", "retired"]
"""`waits`: it lies in the folder or was brought in, and its person has not said yes to it."""
SkillNeed = Literal["commands", "web", "calendar", "mail", "places", "files"]
"""What a skill asks for in its head or by the files beside it. It gets none of it by that."""
Went = Literal["well", "wrong", "unknown"]
Learns = Literal["on", "told", "off"]
MAX_WHY: Final = 300
PAGE: Final = "/heinzel/skill/"
"""Where a skill stands in the app, before its name."""

SkillWord = Annotated[str, StringConstraints(pattern=SKILL_NAME, max_length=MAX_NAME)]


class SkillUse(BaseModel):
    """One time a skill was used."""

    heinzel: str = Field(description="The Heinzel that used it.")
    name: str = Field(default="", description="What it was called then.")
    at: AwareDatetime = Field(description="When.")
    version: int = Field(description="The version it used.")
    turn: str = Field(default="", description="The answer in its chat it was used in.")
    job: str = Field(default="", description="The job whose run used it; empty in a chat.")
    run: str = Field(default="", description="That run.")
    went: Went = Field(default="unknown", description="How the run ended; in a chat nobody says.")
    why: str = Field(default="", description="What went wrong, in hz's words.")


class SkillUser(BaseModel):
    """A Heinzel and one skill."""

    heinzel: str = Field(description="The Heinzel.")
    name: str = Field(default="", description="Its name.")
    times: int = Field(default=0, description="How often it used the skill.")
    last: AwareDatetime | None = Field(default=None, description="When it did last; null for never.")
    jobs: list[str] = Field(default_factory=list[str], description="Its jobs that name this skill.")
    off: bool = Field(default=False, description="Whether you switched the skill off for it.")
    well: int = Field(default=0, description="How many runs of its jobs with the skill went well; a chat never counts.")
    wrong: int = Field(default=0, description="How many of them did not.")


class SkillVersion(BaseModel):
    """One version of a skill."""

    number: int = Field(description="Its number.")
    by: NoteBy = Field(description="Who wrote it.")
    at: AwareDatetime = Field(description="When.")
    what: str = Field(description="`made`, `changed`, `by-hand`, `undone`, `brought-in`, `back` or `came`.")
    why: str = Field(default="", description="Why, in the writer's words, never in yours.")
    undoes: int | None = Field(default=None, description="The version it took back.")
    after_reading: bool = Field(
        default=False,
        description="Whether its writer had read private data or a stranger's words, which it may repeat.",
    )
    how: SkillHow = Field(
        default="",
        description="Whose idea it was: `asked`: you wanted a skill; `own`: the Heinzel's own; `night`: suggested at "
        "night. Empty: not recorded, as in an older one or one you wrote yourself.",
    )
    yes: bool = Field(default=False, description="Whether it counts because you said yes on a card.")
    session: str = Field(default="", description="The Heinzel whose chat `cursor` leads into.")
    cursor: str | None = Field(
        default=None,
        description="The place in that chat it came from: what you wrote there, or else the answer or the report. Null "
        "when that is not known, the chat is gone, or it was written elsewhere.",
    )
    yours: bool = Field(
        default=False,
        description="Whether you wrote what stands at that place; else it is an answer, a report or another's words.",
    )


class SkillRow(BaseModel):
    """A skill in the list."""

    name: str = Field(description="Its name, which is also the name of its folder.")
    title: str = Field(description="The name as people write it.")
    description: str = Field(description="What it is for and when to use it, in one line.")
    state: SkillState = Field(description="`on`; `waits` for your yes; or `retired`, in the trash.")
    workspace: str = Field(default="", description="Your other Mac it came from; empty for one of this Mac.")
    leaving: str = Field(default="", description="Your other Mac where it was deleted; here it waits for a press.")
    comes_with: str = Field(
        default="",
        description="What brings it: `hz`, a plugin's name, or `personal` for your own skill folder. It is only read "
        "here.",
    )
    source: str = Field(default="", description="Where it was brought in from; empty when it was written here.")
    after_reading: bool = Field(
        default=False,
        description="Whether it was written after reading private data or a stranger's words. It may repeat them, so a "
        "command with the network can't read it.",
    )
    by: NoteBy = Field(default_factory=NoteBy, description="Who wrote the version that counts.")
    at: AwareDatetime | None = Field(default=None, description="When that was.")
    version: int = Field(default=1, description="Its number.")
    files: list[str] = Field(default_factory=list[str], description="The files beside its SKILL.md.")
    needs: list[SkillNeed] = Field(
        default_factory=list[SkillNeed], description="What it asks for. It gives none of it."
    )
    users: list[SkillUser] = Field(default_factory=list[SkillUser], description="Who used it, or is kept from it.")
    times: int = Field(default=0, description="How often it was used.")
    well: int = Field(default=0, description="How many runs of a job with it went well.")
    wrong: int = Field(default=0, description="How many did not.")
    last: SkillUse | None = Field(default=None, description="The last time it was used.")
    goes: AwareDatetime | None = Field(default=None, description="When it leaves the trash for good.")
    made: SkillVersion | None = Field(
        default=None,
        description="Its first version: who made it. Null for one that comes with something, or that can't be read.",
    )
    now: SkillVersion | None = Field(
        default=None, description="The version that counts; the same as `made` when nobody changed it."
    )


class SkillShown(SkillRow):
    """One skill with all it says."""

    text: str = Field(description="Its steps in Markdown, without the head of the file.")
    head: dict[str, str] = Field(
        default_factory=dict[str, str], description="What else stands in its head, such as `allowed-tools`. Only shown."
    )
    texts: dict[str, str] = Field(default_factory=dict[str, str], description="The files beside it, by their path.")
    left_out: list[str] = Field(default_factory=list[str], description="What hz does not use of its folder, and why.")
    versions: list[SkillVersion] = Field(default_factory=list[SkillVersion], description="The newest first.")
    uses: list[SkillUse] = Field(default_factory=list[SkillUse], description="The last times it was used.")
    print: str = Field(description="This very text in a few letters: whoever writes over it says which one they saw.")
    folder: str = Field(default="", description="Where its folder is.")


class HeinzelSkills(BaseModel):
    """All skills."""

    skills: list[SkillRow] = Field(description="In the order of their names.")
    folder: str = Field(description="The folder they are in.")
    problems: list[str] = Field(default_factory=list[str], description="Folders there that can't be read as a skill.")
    learns: Learns = Field(
        default="on",
        description="Whether a Heinzel makes skills from what you say: `on`; `told`: you told this one in its chat to "
        "make none by itself; `off`: switched off in Settings, for all of them.",
    )


class SkillAsk(BaseModel):
    """What a Heinzel would write, change or retire, for one press."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    did: Literal["new", "change", "retire"] = Field(description="What a yes does.")
    name: SkillWord = Field(description="The skill.")
    new_name: str = Field(default="", max_length=MAX_NAME, description="What it would be called; empty: as before.")
    description: str = Field(default="", max_length=MAX_DESCRIPTION, description="What it would be for.")
    text: str = Field(default="", max_length=MAX_SKILL_FILE, description="All its steps as they would be.")
    files: dict[str, str] = Field(default_factory=dict[str, str], description="The files beside it that would differ.")
    was_description: str = Field(default="", description="What stands there today.")
    was_text: str = Field(default="", description="The steps of today; empty for a new one.")
    was_files: dict[str, str] = Field(default_factory=dict[str, str], description="Those files as they are today.")
    needs: list[SkillNeed] = Field(default_factory=list[SkillNeed], description="What it asks for and does not get.")
    saw: str = Field(default="", max_length=64, description="The version it was written over.")
    runs: list[str] = Field(
        default_factory=list[str], max_length=5, description="The runs that went wrong with it, as the reason."
    )


__all__ = [
    "MAX_WHY",
    "PAGE",
    "HeinzelSkills",
    "Learns",
    "SkillAsk",
    "SkillNeed",
    "SkillRow",
    "SkillShown",
    "SkillState",
    "SkillUse",
    "SkillUser",
    "SkillVersion",
    "SkillWord",
    "Went",
]

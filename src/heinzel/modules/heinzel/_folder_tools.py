"""What a run in a folder can do: run commands there, and tell its person once. Nothing else of hz (ADR 0224).

It hears no notes, writes no message, asks no other Heinzel and searches no web by hz's own tools: they would be a way
out of a rehearsal, and a way for a stranger's words in the folder to the rest of hz.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel",
    "heinzel.modules.heinzel._command_models",
    "heinzel.modules.heinzel._command_tools",
    "heinzel.modules.heinzel._folder_commands",
    "heinzel.modules.heinzel._turn_stop",
]

from collections.abc import Callable, Mapping
from functools import cached_property
from typing import TYPE_CHECKING, Any, Final, override

from pydantic import BaseModel, ConfigDict, Field, JsonValue

from heinzel import HeinzelError
from heinzel.modules.heinzel import _command_words as words
from heinzel.modules.heinzel._command_models import Asked
from heinzel.modules.heinzel._command_tools import RUN
from heinzel.modules.heinzel._folder_commands import FolderCommands, Works
from heinzel.modules.heinzel._skill_tools import RunSkillTools
from heinzel.modules.heinzel._turn_stop import StopWatch
from heinzel.spec._untrusted import framed

if TYPE_CHECKING:
    from heinzel.modules.heinzel._commands import Commands, Running
    from heinzel.modules.heinzel._note_kit import NoteKit

AT_ONCE: Final = 4
_TELL: Final = "job_tell"


class _One(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=80)
    command: str = Field(min_length=1, max_length=20_000)
    folder: str = Field(default="", max_length=1000)
    minutes: int = Field(default=60, ge=1, le=60)


class _Run(BaseModel):
    model_config = ConfigDict(extra="forbid")

    commands: list[_One] = Field(min_length=1, max_length=AT_ONCE)


class FolderTools(RunSkillTools):
    """The tools of a run that works in a folder."""

    def __init__(self, *args: Any, works: Works, leaving: Callable[[], bool], **kwargs: Any) -> None:  # noqa: ANN401 - what `RunSkillTools` takes
        """`works`: where and how. `leaving`: whether the process of the run is about to end."""
        super().__init__(*args, **kwargs)
        self.works, self._leaving = works, leaving
        if self._kernel is not None:
            self._hands = FolderCommands(self._kernel, self._journal.crud, self._session, works)
        self.ran = 0
        """How many commands ran."""

    @override
    def sets(self, words: "Mapping[str, str]") -> None:
        """Give every command of this run these words of the environment, in the folder as elsewhere."""
        if self._kernel is not None:
            self._hands = FolderCommands(self._kernel, self._journal.crud, self._session, self.works, words)

    @property
    @override
    def names(self) -> frozenset[str]:
        """The tools this run has. A notice goes to a phone, so a rehearsal sends none of its own words."""
        tells = self._notice is not None and not self.works.rehearsal
        return frozenset({RUN, _TELL} if tells else {RUN})

    @override
    def schemas(self) -> "list[dict[str, JsonValue]]":
        """How the model sees them."""
        own = [each for each in super().schemas() if each["name"] in self.names and each["name"] != RUN]
        return [_schema(self.works), *own]

    @override
    def _do(self, name: str, arguments: "dict[str, JsonValue]") -> str:
        if name not in self.names or self._hands is None:
            msg = "A run in a folder has no such tool"
            raise HeinzelError(msg)
        if name != RUN:
            return super()._do(name, arguments)
        asked = _Run.model_validate(arguments).commands
        self.ran += len(asked)
        return self._start(
            self._hands, [Asked(**each.model_dump(), network=not self.works.rehearsal) for each in asked]
        )

    @staticmethod
    @override
    def _told(hands: "Commands", one: "Running", room: int) -> str:
        about = one.about
        if about is None or one.ended is None:
            why = one.problem or "hz could not follow it to its end"
            return f"“{one.asked.name}”: not started. {why}."
        text, whole = words.both_ends(hands.printed(about), room)
        said = framed(text.strip("\n"), "command-output") if text.strip() else "It printed nothing."
        cut = "" if whole else "\nThe middle is left out. For all of it write the output into a file and look there."
        return f"“{about.name}”: {one.ended.words()}.\n{said}{cut}"

    @override
    def _stops(self) -> Callable[[], bool]:
        """Whether the person pressed Stop, took the folder back, or the process ends; asked while a command runs."""
        pressed = StopWatch(self._journal.crud.repository, self._session, self._turn or "").wanted

        def wanted() -> bool:
            if self._leaving() or pressed():
                return True
            try:
                self.still()
            except HeinzelError:
                return True
            return False

        return wanted

    @override
    def notes_for(self, said: str) -> str:
        """Its job and the steps of the job's skill; no notes, and no list of skills it could go by.

        Raises:
            HeinzelError: If the steps of that skill are not its person's own words: such a run follows them with their
                rights, so no Heinzel and nobody else may have written them (`refuse_own_words` holds for the job).
        """
        if not self._skill or self._skills is None:
            return super().notes_for(said) if self._skill else said
        shelf = self._skills.shelf
        name = shelf.now_called().get(self._skill, self._skill)
        known = next((each for each in shelf.all() if each.name == name), None)
        if known is not None and (known.by.heinzel or known.source or known.after_reading):
            msg = (
                f"This job goes by the skill “{name}”, whose newest steps are not yours, and it works in a folder with "
                "your rights. Read it on the page Skills and save it there yourself, or take it off the job"
            )
            raise HeinzelError(msg)
        return super().notes_for(said)

    @cached_property
    def _kit(self) -> "NoteKit | None":  # a run in a folder has no notes, also not behind a skill
        return None


def _schema(works: Works) -> "dict[str, JsonValue]":
    net = "There is no network." if works.rehearsal else "It reaches web servers, and git the folder's own remotes."
    one: JsonValue = {
        "type": "object",
        "properties": {
            "name": {"type": "string", "maxLength": 80, "description": "What it does, in a few plain words."},
            "command": {"type": "string", "description": "The line for bash."},
            "folder": {"type": "string", "description": "Where it begins, below the folder; empty: the folder itself."},
            "minutes": {"type": "integer", "minimum": 1, "maximum": 60, "description": "How long it may take at most."},
        },
        "required": ["name", "command"],
        "additionalProperties": False,
    }
    return {
        "name": RUN,
        "description": (
            f"Run commands in {works.folder}, with your person's rights there. {net} Up to {AT_ONCE} of one call run "
            "side by side, and each gets its own answer when it has ended. Nothing goes on after its command: for what "
            "takes long, start one command that waits for it."
        ),
        "schema": {
            "type": "object",
            "properties": {"commands": {"type": "array", "minItems": 1, "maxItems": AT_ONCE, "items": one}},
            "required": ["commands"],
            "additionalProperties": False,
        },
    }


__all__ = ["FolderTools"]

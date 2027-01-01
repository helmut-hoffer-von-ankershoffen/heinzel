"""The text files of a task, in a run that nobody watches: read one, add a line, or replace words (ADR 0264).

“Track when I leave and arrive in commute.md” needs no commands on this Mac. A run reaches only the shared `Files`,
and only plain text; each change is noted there as this Heinzel's, and its person can undo it beside the report. What
is written after a stranger's words carries their mark, as with a command (ADR 0224).

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._commands",
    "heinzel.modules.heinzel._made_files",
    "heinzel.modules.heinzel._make_file",
    "heinzel.modules.heinzel._make_place",
    "heinzel.modules.heinzel._shared_space",
    "heinzel.modules.heinzel._space_record",
    "heinzel.modules.heinzel._thing_folder",
    "heinzel.modules.heinzel._thing_mark",
]

from collections.abc import Callable
from secrets import token_hex
from typing import TYPE_CHECKING, Final, Literal

from pydantic import ConfigDict, Field, JsonValue

from heinzel import HeinzelError
from heinzel.modules.heinzel._commands import Commands
from heinzel.modules.heinzel._made_files import MadeThings
from heinzel.modules.heinzel._make_file import Swap, replaced
from heinzel.modules.heinzel._make_place import name_for
from heinzel.modules.heinzel._shared_space import FILES
from heinzel.modules.heinzel._space_record import STRANGER, Whose
from heinzel.modules.heinzel._thing_folder import SharedFolder
from heinzel.modules.heinzel._thing_mark import read_marked
from heinzel.spec._model import BaseModel
from heinzel.spec._untrusted import framed

if TYPE_CHECKING:
    from heinzel import Kernel
    from heinzel.modules.heinzel._session_crud import SessionCrud

NAME: Final = "own_file"
_ENDINGS: Final = frozenset({"md", "txt", "csv", "json", "yaml", "yml"})
_MOST: Final = 1_000_000
_SHOWN: Final = 40_000
"""How many signs of a file a run reads at once; of a longer one, the end."""


class _Ask(BaseModel):
    model_config = ConfigDict(extra="forbid")

    do: Literal["read", "add", "replace", "weather"]
    topic: str = Field(default="", max_length=61)
    file: str = Field(min_length=1, max_length=300)
    text: str = Field(default="", max_length=100_000)
    old: str = Field(default="", max_length=100_000)


class RunFiles:
    """The tool of one run."""

    def __init__(  # noqa: PLR0913 - whose run, and what it has heard
        self,
        kernel: "Kernel",
        crud: "SessionCrud",
        session: str,
        turn: str,
        *,
        heard: Callable[[], None],
        strangers: Callable[[], bool],
        private: Callable[[], bool],
        observations: tuple[str, ...] = (),
        check_topic: Callable[[str], None] | None = None,
        post: Callable[[str, str], str] | None = None,
    ) -> None:
        """`heard`: told before the run sees a stranger's words. `strangers`, `private`: what is in this run by now."""
        self.pending_weather = set[tuple[str, str]]()
        self._check_topic = check_topic
        self._observations, self._post = observations, post
        self._crud, self._session, self._turn = crud, session, turn
        self._hands, self._heard, self._strangers, self._private = (
            Commands(kernel, crud, session),
            heard,
            strangers,
            private,
        )

    @staticmethod
    def schema(*, weather: bool = False) -> dict[str, JsonValue]:
        """How the model sees it."""
        extra: dict[str, JsonValue] = {}
        if weather:
            extra["topic"] = {"type": "string", "description": "Only for weather, if asked: the task's #topic."}
        return {
            "name": NAME,
            "description": f"A text file in the shared `{FILES}`, such as commute.md, for a task that keeps one: read "
            "it, add text at its end, or replace words. A file that is not there yet begins with add. Read it before "
            "you work something out of it or replace anything."
            + (" Use weather to append each observed change once, with time. Supply no text." if weather else ""),
            "schema": {
                "type": "object",
                "properties": {
                    **extra,
                    "do": {"type": "string", "enum": ["read", "add", "replace", *(["weather"] if weather else [])]},
                    "file": {"type": "string", "description": f"Its name in `{FILES}`, like commute.md."},
                    "text": {"type": "string", "description": "With add: whole lines. With replace: the new words."},
                    "old": {"type": "string", "description": "With replace: the words as they stand there, once."},
                },
                "required": ["do", "file"],
                "additionalProperties": False,
            },
        }

    def do(self, arguments: dict[str, JsonValue]) -> str:
        """Do what the model says.

        Raises:
            HeinzelError: If it can't be done; the text is for the model.
        """
        asked = _Ask.model_validate(arguments)
        path = self._path(asked.file)
        if asked.do == "weather":
            return self._record(path, asked)
        if asked.topic:
            msg = "Only weather can post to a topic"
            raise HeinzelError(msg)
        there = self._read(path)
        if asked.do == "read":
            return self._shown(there, path)
        if not asked.text and asked.do == "add":
            msg = "Say in text what to add"
            raise HeinzelError(msg)
        if there is None and asked.do == "replace":
            msg = f"There is no “{path}” in `{FILES}` yet; add begins it"
            raise HeinzelError(msg)
        before = there[0] if there is not None else ""
        if asked.do == "add":
            after = f"{before}{'' if not before or before.endswith(chr(10)) else chr(10)}{asked.text.rstrip()}\n"
        else:
            after = replaced(before, [Swap(old=asked.old, new=asked.text)])
        return self._write(there[1] if there is not None else path, after, before if there is not None else None)

    @staticmethod
    def _path(file: str) -> str:
        name = file.strip().removeprefix("~/Heinzel/").strip("/").removeprefix(f"{FILES}/")
        if ".." in name.split("/"):
            msg = f"It works in `{FILES}` alone"
            raise HeinzelError(msg)
        path = "/".join(name_for(part) for part in name.split("/") if part)
        if not path:
            msg = "Give the file a name"
            raise HeinzelError(msg)
        if "." not in path.rpartition("/")[2]:
            path = f"{path}.md"
        if path.rpartition(".")[2].casefold() not in _ENDINGS:
            msg = f"Here you work on plain text alone: {', '.join(sorted(_ENDINGS))}"
            raise HeinzelError(msg)
        return path

    def _record(self, path: str, asked: _Ask) -> str:
        if not self._observations or asked.text or asked.old or not path.casefold().endswith(".md"):
            msg = "Log a weather change in a Markdown file during the triggered run, without text or old"
            raise HeinzelError(msg)
        post = self._post if asked.topic else None
        if asked.topic:
            if post is None or self._check_topic is None:
                msg = "This task cannot post to a topic"
                raise HeinzelError(msg)
            self._check_topic(asked.topic)
        self.pending_weather.add((path, asked.topic))
        there = self._read(path)
        before = there[0] if there is not None else ""
        known = set(before.splitlines())
        new = [line for line in self._observations if line not in known]
        if new:
            beginning = before + ("\n" if before and not before.endswith("\n") else "")
            self._write(there[1] if there else path, beginning + "\n".join(new) + "\n", before if there else None)
        said = f"Recorded {len(new)} new weather changes in {path}."
        if post is not None:
            for line in self._observations:
                post(asked.topic, line)
            said += f" Posted to {asked.topic}."
        self.pending_weather.discard((path, asked.topic))
        return said

    def _read(self, path: str) -> tuple[str, str] | None:
        """What stands in the file, and how its name is written there; None if there is none.

        Raises:
            HeinzelError: If it can't be read as plain text.
        """
        folder = SharedFolder(self._hands.files())
        try:
            raw, path, mark = read_marked(folder, path, self._hands.record)
        except HeinzelError:
            if (self._hands.files() / path).exists():
                raise
            return None
        if mark >= STRANGER:
            self._heard()
        try:
            return raw.decode("utf-8"), path
        except UnicodeDecodeError:
            msg = f"“{path}” is no plain text"
            raise HeinzelError(msg) from None

    @staticmethod
    def _shown(there: tuple[str, str] | None, path: str) -> str:
        if there is None:
            return f"There is no “{path}” in `{FILES}` yet."
        text = there[0]
        cut = f"It has {len(text)} signs; this is its end:\n" if len(text) > _SHOWN else ""
        return framed(f"{cut}{text[-_SHOWN:]}", "a-file") if text.strip() else f"“{path}” is empty."

    def _write(self, path: str, text: str, before: str | None) -> str:
        """Put the whole file in its place, as this Heinzel's, with what was there kept.

        Raises:
            HeinzelError: If it is too long, or somebody else changed it in the meantime.
        """
        if len(raw := text.encode()) > _MOST:
            msg = f"“{path}” would be too long. Begin another one"
            raise HeinzelError(msg)
        if text == before:
            return "It stands there like that already."
        kept, record = MadeThings(self._crud, self._session), self._hands.record()
        outside = STRANGER if self._strangers() else 0
        over = kept.digest(before.encode()) if before is not None else None
        with self._hands.safely(outside=outside, read=self._private()):
            change = record.placed(path, raw, Whose(self._session, "", "in a task"), outside=outside, over=over)
        kept.made(self._turn, f"m-{token_hex(6)}", [(record.folder, "", change)])
        return f"Done: `{FILES}/{change.path}` is {'changed' if before is not None else 'there now'}."


__all__ = ["NAME", "RunFiles"]

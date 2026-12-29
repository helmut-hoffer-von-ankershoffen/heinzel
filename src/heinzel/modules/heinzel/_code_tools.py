"""The tools of a Heinzel that works on code: a copy to work in, exact changes, a commit, and sending it (ADR 0224).

Reading, searching and running tests is `run`, beginning in the copy. These four are what a command can't do there, or
not as surely: `code_copy` makes the copy, `code_change` replaces words that stand in a file exactly once, `code_commit`
commits, for git's data is closed to commands, and `code_send` puts the commits on a card. Only a press sends them.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._code_send",
    "heinzel.modules.heinzel._given_folders",
    "heinzel.modules.heinzel._instruction_place",
    "heinzel.modules.heinzel._made_files",
    "heinzel.modules.heinzel._repository_copy",
    "heinzel.modules.heinzel._space_record",
    "heinzel.modules.heinzel._thing_folder",
    "heinzel.modules.heinzel._thing_mark",
]

import contextlib
import hashlib
from collections.abc import Callable, Iterator
from pathlib import Path
from secrets import token_hex
from typing import TYPE_CHECKING, Final

from pydantic import ConfigDict, Field, JsonValue

from heinzel import HeinzelError
from heinzel.modules.heinzel._code_send import leave
from heinzel.modules.heinzel._given_folders import folders_of
from heinzel.modules.heinzel._instruction_place import Place
from heinzel.modules.heinzel._made_files import MadeThings
from heinzel.modules.heinzel._make_file import MOST_TEXT, Swap, replaced
from heinzel.modules.heinzel._repository_copy import (
    CodeCopy,
    can_be_copied,
    commit,
    copies_of,
    copy_named,
    make_copy,
)
from heinzel.modules.heinzel._space_record import GIVEN, Whose
from heinzel.modules.heinzel._thing_folder import SharedFolder
from heinzel.modules.heinzel._thing_mark import read_marked
from heinzel.spec._model import BaseModel

if TYPE_CHECKING:
    from heinzel import Kernel
    from heinzel.modules.heinzel._command_may import Turn
    from heinzel.modules.heinzel._commands import Commands
    from heinzel.modules.heinzel._given_folders import GivenTo
    from heinzel.modules.heinzel._session_crud import SessionCrud

COPY: Final = "code_copy"
CHANGE: Final = "code_change"
COMMIT: Final = "code_commit"
SEND: Final = "code_send"
NAMES: Final = frozenset({COPY, CHANGE, COMMIT, SEND})
_LINES: Final = 60


class _Asked(BaseModel):
    model_config = ConfigDict(extra="forbid")

    copy_name: str = Field(default="", max_length=1000, alias="copy")


class _Copy(BaseModel):
    model_config = ConfigDict(extra="forbid")

    folder: str = Field(default="", max_length=1000)
    name: str = Field(default="", max_length=80)


class _Change(_Asked):
    path: str = Field(min_length=1, max_length=1000)
    replace: list[Swap] = Field(default_factory=list[Swap], max_length=50)
    content: str | None = Field(default=None, max_length=MOST_TEXT)


class _Commit(_Asked):
    message: str = Field(min_length=1, max_length=5000)


class _Send(_Asked):
    title: str = Field(min_length=1, max_length=200)
    text: str = Field(min_length=1, max_length=20_000)
    pull_request: bool = True


class CodeTools:
    """These tools for one turn; they are there where commands are and a code folder was given."""

    def __init__(  # noqa: PLR0913 - one turn, and what it may
        self,
        kernel: "Kernel | None",
        crud: "SessionCrud",
        session: str,
        hands: "Commands | None",
        *,
        turn: str | None,
        stands: "Callable[[], Turn]",
        heard: Callable[[int], None],
    ) -> None:
        """`stands`: who watches the turn and what it has heard; `heard`: told whose words the model is about to see."""
        self._kernel, self._crud, self._session, self._hands = kernel, crud, session, hands
        self._turn, self._stands, self._heard = turn or "", stands, heard

    @property
    def names(self) -> frozenset[str]:
        """The tools this turn has: to make a copy where there is a repository, the others as soon as there is one."""
        if self._kernel is None or self._hands is None:
            return frozenset()
        if copies_of(self._kernel.settings, self._crud, self._session):
            return NAMES
        given = folders_of(self._crud, self._session)
        # The others are there from the start: the tools of a turn stay the same while it goes on.
        return NAMES if any(can_be_copied(each.path) for each in given if not each.why) else frozenset()

    def knows(self, name: str) -> bool:
        """Whether it is one of these, and it is offered now."""
        return name in NAMES and name in self.names

    def schemas(self) -> list[dict[str, JsonValue]]:
        """How the model sees them."""
        return _schemas() if self.names else []

    def dispatch(self, name: str, arguments: dict[str, JsonValue]) -> str:
        """Do what one of `names` says; what the model hears.

        Raises:
            HeinzelError: If it can't be done, in words for the model.
        """
        # An answer keeps the tools it began with, so whether commands are still on is asked again.
        if self._kernel is None or self._hands is None or not self._hands.able(self._kernel, self._crud):
            msg = "You have no commands here, so there is no code to work on"
            raise HeinzelError(msg)
        if self._stands().watched is not True:
            msg = "Nobody watches this answer, so you do nothing with code here. Say what your person can do"
            raise HeinzelError(msg)
        if name == COPY:
            return self._make(self._kernel, _Copy.model_validate(arguments))
        if name == CHANGE:
            asked = _Change.model_validate(arguments)
            return self._change(self._hands, self._copy(self._kernel, asked), asked)
        if name == COMMIT:
            wish = _Commit.model_validate(arguments)
            return self._commit(self._hands, self._copy(self._kernel, wish), wish.message)
        send = _Send.model_validate(arguments)
        return leave(self._kernel, self._copy(self._kernel, send), send.title, send.text, ask=send.pull_request)

    def places_of(self, name: str, arguments: dict[str, JsonValue]) -> Iterator[Place]:
        """Where in the person's folder a call begins work or changes a file: their files say how, never the copy's.

        Yields:
            The place, if there is one.

        Raises:
            HeinzelError: If the call names no copy or folder of this Heinzel.
        """
        if self._kernel is None or self._stands().watched is not True:
            return
        if name == COPY:
            yield Place(self._to_copy(_Copy.model_validate(arguments)).path)
        elif name == CHANGE:
            asked = _Change.model_validate(arguments)
            copy, way = self._copy(self._kernel, asked), asked.path.strip().strip("/")
            if ".." not in way.split("/"):
                yield Place(Path(copy.folder, way), copy.place / way)

    def _copy(self, kernel: "Kernel", asked: _Asked) -> CodeCopy:
        return copy_named(kernel.settings, self._crud, self._session, asked.copy_name)

    def _to_copy(self, asked: _Copy) -> "GivenTo":
        given = [each for each in folders_of(self._crud, self._session) if not each.why and can_be_copied(each.path)]
        found = [each for each in given if asked.folder in {each.name, str(each.path)}] if asked.folder else given
        if len(found) != 1:
            names = ", ".join(f"“{each.path}”" for each in given)
            msg = f"Say in `folder` which one: {names}" if names else "No folder your person gave you is under git"
            raise HeinzelError(msg)
        return found[0]

    def _make(self, kernel: "Kernel", asked: _Copy) -> str:
        copy = make_copy(kernel.settings, self._crud, self._session, self._to_copy(asked), asked.name)
        return (
            f"Your copy “{copy.name}” is in {copy.path}, on its own branch {copy.branch}, begun at {copy.base[:10]}. "
            f"What your person has not committed is not in it. Work there with `run` and `folder` {copy.path!r}: read, "
            "search with rg, run the tests, look at `git diff`. Commands see only this copy and have no network. Git's "
            f"own data they only read: change files with `{CHANGE}`, and commit with `{COMMIT}`, not with git."
        )

    def _change(self, hands: "Commands", copy: CodeCopy, asked: _Change) -> str:
        """Replace words in one file of the copy, or write it whole; what was there is kept as for any change.

        Raises:
            HeinzelError: If the words are not there exactly once, or it is no text.
        """
        if bool(asked.replace) is (asked.content is not None):
            msg = "Give either `replace`, or the whole new `content`"
            raise HeinzelError(msg)
        record, path, over, mark = hands.record(copy.place), asked.path.strip().strip("/"), None, GIVEN
        text = asked.content or ""
        try:
            raw, path, its = read_marked(SharedFolder(copy.place), path, lambda: record)
        except HeinzelError as exc:
            if asked.replace:
                msg = f"{exc}: “{path}” in “{copy.name}”. A hidden file you change with `run`"
                raise HeinzelError(msg) from None
        else:
            over, mark = hashlib.sha256(raw).hexdigest(), max(GIVEN, its)
            if asked.replace:
                self._heard(GIVEN)
                self._heard(mark)
                try:
                    text = replaced(raw.decode("utf-8"), asked.replace)
                except UnicodeDecodeError:
                    msg = f"“{path}” is no text in UTF-8, so change it with `run`"
                    raise HeinzelError(msg) from None
        outside = max(mark, self._stands().heard)
        with hands.writing(f"change {path}"[:80], copy.place, outside=outside, read=True):
            mine = Whose(self._session, "", f"change {path}"[:80])
            change = record.placed(path, text.encode(), mine, outside=outside, over=over)
        if self._turn:
            with contextlib.suppress(HeinzelError, OSError):  # that it can't be shown never undoes the change
                MadeThings(self._crud, self._session).made(
                    self._turn, f"m-{token_hex(6)}", [(record.folder, copy.path, change)]
                )
        return f"{'Changed' if over else 'Made'} {change.path} in “{copy.name}”. Run its tests before you commit."

    def _commit(self, hands: "Commands", copy: CodeCopy, message: str) -> str:
        """Commit all that is different, while no command runs in there.

        Raises:
            HeinzelError: If one does, or there is nothing to commit.
        """
        with hands.writing("commit", copy.place, outside=GIVEN, read=True):  # nothing starts meanwhile
            if any(each.ended is None and each.about.given == copy.path for each in hands.everybodys()):
                msg = f"A command still works in “{copy.name}”. Wait until it has ended, or stop it, then commit"
                raise HeinzelError(msg)
            made = commit(copy, message)
            what = copy.git("show", "--stat=100", "--format=", "--no-ext-diff", made).splitlines()
        self._heard(GIVEN)
        self._heard(self._stands().heard)
        more = [f"… and {len(what) - _LINES} more lines"] if len(what) > _LINES else []
        return "\n".join(
            [
                f"Committed {made[:10]} on {copy.branch} in “{copy.name}”:",
                *what[:_LINES],
                *more,
                f"It is only on this Mac. `{SEND}` asks your person whether it may leave it.",
            ]
        )


def _schemas() -> list[dict[str, JsonValue]]:
    def words(said: str) -> JsonValue:
        return {"type": "string", "description": said}

    def tool(called: str, said: str, needs: list[JsonValue], **fields: JsonValue) -> dict[str, JsonValue]:
        shape: JsonValue = {"type": "object", "properties": fields, "required": needs, "additionalProperties": False}
        return {"name": called, "description": said, "schema": shape}

    which = words("Which copy, by its name; not needed if you have one.")
    swap: JsonValue = {
        "type": "object",
        "properties": {"old": words("Word for word, with its spaces."), "new": words("What stands there then.")},
        "required": ["old", "new"],
        "additionalProperties": False,
    }
    return [
        tool(
            COPY,
            "Begin work on code: make a copy of a folder your person gave you that is under git, with a branch of its "
            "own. Their folder stays as it is. Do this first, then use `run` in the copy, one copy for each task.",
            [],
            folder=words("Which given folder; not needed if there is one."),
            name=words("A short name for the task, such as the number of the issue."),
        ),
        tool(
            CHANGE,
            "Change a file in your copy exactly: `replace` words that stand there once, or give the whole `content` of "
            "a new file.",
            ["path"],
            copy=which,
            path=words("The file, seen from the top of the copy."),
            replace={"type": "array", "items": swap, "description": "The changes, one after the other."},
            content=words("All that is in the file, for a new one."),
        ),
        tool(
            COMMIT,
            "Commit everything that is different in your copy. Run the tests before, and look at `git diff`.",
            ["message"],
            copy=which,
            message=words("What changes and why; the first line at most 72 characters."),
        ),
        tool(
            SEND,
            "Ask your person whether your commits may leave this Mac: hz shows them on a card, and only their press "
            "pushes the branch to where their folder came from and opens a pull request.",
            ["title", "text"],
            copy=which,
            title=words("The title of the pull request."),
            text=words("What it changes, how you tested it, and what you did not test."),
            pull_request={"type": "boolean", "description": "false: only push the branch."},
        ),
    ]


__all__ = ["NAMES", "CodeTools"]

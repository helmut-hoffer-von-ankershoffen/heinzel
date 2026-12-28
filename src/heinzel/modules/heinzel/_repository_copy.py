"""A Heinzel's own copy of a code folder its person gave: where it lies, its git, and what is new in it (ADR 0224).

The copy is a clone with a branch of its own in `~/Heinzel/Code`, where its person can open it. Commands work in there
as they like, but its git data they only read (`_command_fence`): hz itself makes the commits. So a git that hz starts,
or the person at the top of the copy, obeys no setting and no hook that a command could have written. It is not so in a
folder further down: a command can make one that looks like git's own data under another name.

A copy lives by the folder it came from: once the person takes that back, the copy is closed as well.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._given_folders",
    "heinzel.modules.heinzel._shared_space",
]

import contextlib
import os
import re
import shutil
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Final

from pydantic import Field

from heinzel import HeinzelError
from heinzel.modules.heinzel._given_folders import GivenTo, folders_of
from heinzel.modules.heinzel._session_models import SessionId
from heinzel.modules.heinzel._shared_space import shared_folder
from heinzel.services.core._git import CommandFailed, GitRunner, git_command
from heinzel.services.core._private_control import private_read, private_write
from heinzel.spec._model import BaseModel

if TYPE_CHECKING:
    from heinzel import Settings
    from heinzel.modules.heinzel._session_crud import SessionCrud

CODE: Final = "Code"
"""In the shared folder, beside `Files` and `Notes`."""
COPIES: Final = "heinzel-code"
"""In hz's state folder: one file for each copy, which says whose it is."""
MOST: Final = 8
"""The most copies one Heinzel has at a time."""
_ALONE: Final = GitRunner(
    timeout=300.0,
    pinned=(
        ("GIT_CONFIG_GLOBAL", os.devnull),
        ("GIT_CONFIG_NOSYSTEM", "1"),
        ("GIT_ATTR_NOSYSTEM", "1"),
        ("GIT_OPTIONAL_LOCKS", "0"),
        ("GIT_NO_LAZY_FETCH", "1"),
        ("GIT_NO_REPLACE_OBJECTS", "1"),
    ),
)
"""git with nobody's settings: no hook, no filter and no helper of the person runs on what a command wrote."""
QUIET: Final = tuple(
    word
    for setting in (f"core.hooksPath={os.devnull}", "core.fsmonitor=false", "maintenance.auto=false", "gc.auto=0")
    for word in ("-c", setting)
)
"""No hook, no program that watches files, nothing in the background."""


class CodeCopy(BaseModel):
    """What hz writes down of a copy; no command can read or change it."""

    name: str = Field(pattern=r"^[a-z0-9][a-z0-9-]{0,59}$")
    session: SessionId
    folder: str
    """The folder of the person it was made from."""
    path: str
    base: str
    """The commit it began with."""
    made: datetime

    @property
    def branch(self) -> str:
        """Its own branch, which no branch of the person can be meant by."""
        return f"heinzel/{self.name}"

    @property
    def place(self) -> Path:
        """Where it lies."""
        return Path(self.path)

    def git(self, *words: str) -> str:
        """Run git on it, by its own git data and nobody's settings.

        Raises:
            HeinzelError: If git can't.
        """
        where = (f"--git-dir={self.path}/.git", f"--work-tree={self.path}")
        try:
            return _ALONE(git_command(*QUIET, *where, *words), Path("/")).rstrip("\n")
        except CommandFailed as exc:
            msg = f"git could not do this in the copy “{self.name}”: {exc.stderr[:500]}"
            raise HeinzelError(msg) from exc

    def head(self) -> str:
        """The newest commit in it."""
        return self.git("rev-parse", "--verify", "HEAD^{commit}")

    def difference(self, to: str = "", *, short: bool = False) -> str:
        """What is different from where it began: up to the commit `to`, or as the files are now."""
        how = ("--stat=100",) if short else ()
        return self.git(
            *("diff", "--no-ext-diff", "--no-textconv", "--no-color", "--ignore-submodules=all", *how, self.base),
            *([to] if to else []),
            "--",
        )

    def new_files(self) -> list[str]:
        """Files that no commit has yet and git was not told to leave out."""
        return [each for each in self.git("ls-files", "--others", "--exclude-standard", "-z").split("\0") if each]

    def commits(self, room: int = 1000) -> list[str]:
        """What was committed in it, the newest first, a line each, cut after `room` characters.

        Of a message only the first line is there, and it says so if there are more.
        """
        found = self.git("log", "-z", "--format=%h %s%x00%b", f"{self.base}..HEAD", "--").split("\0")
        return [
            (line if len(line) <= room else f"{line[:room]}…")
            + (" (its message has more lines)" if more.strip() else "")
            for line, more in zip(found[::2], found[1::2], strict=False)
        ]


def copies_of(settings: "Settings", crud: "SessionCrud", session: str) -> list[CodeCopy]:
    """The copies this Heinzel can work in: they are still there, and so is its person's yes to where they came from."""
    given = {str(each.path) for each in folders_of(crud, session) if not each.why}
    return [each for each in _all(settings.state_dir, session) if each.folder in given and _is_there(each.place)]


def copy_at(settings: "Settings", crud: "SessionCrud", session: str, at: Path) -> GivenTo | None:
    """The copy of this Heinzel that `at` lies in, as a folder it may change; None if it is in none."""
    if not at.is_relative_to(_home(settings)):
        return None
    found = next((each for each in copies_of(settings, crud, session) if at.is_relative_to(each.place)), None)
    return GivenTo(found.place, found.name, change=True, code=True) if found is not None else None


def copy_named(settings: "Settings", crud: "SessionCrud", session: str, name: str) -> CodeCopy:
    """One copy by its name or its place; without a name the only one.

    Raises:
        HeinzelError: If it isn't clear which, or there is none.
    """
    every = copies_of(settings, crud, session)
    found = [each for each in every if name in {each.name, each.path}] if name else every
    if len(found) == 1:
        return found[0]
    names = ", ".join(f"“{each.name}”" for each in every)
    msg = (
        f"Say in `copy` which one: {names}" if names else "There is no copy of a code folder; make one with `code_copy`"
    )
    raise HeinzelError(msg)


def can_be_copied(folder: Path) -> bool:
    """Whether a given folder is the top of a repository."""
    return (folder / ".git").exists()


def make_copy(settings: "Settings", crud: "SessionCrud", session: str, given: GivenTo, wish: str) -> CodeCopy:
    """Clone the branch that is checked out in a given folder, with a new branch in the copy.

    Only what is committed comes along, and nothing leads back: the copy knows no remote.

    Raises:
        HeinzelError: If it is no repository, there are too many copies, or git can't.
    """
    if given.why or not can_be_copied(given.path):
        msg = given.why or f"“{given.name}” is no code folder under git, so there is nothing to make a copy of"
        raise HeinzelError(msg)
    if len(copies_of(settings, crud, session)) >= MOST:
        msg = f"You have {MOST} copies already, and that is the most. Your person can remove one from `{CODE}`"
        raise HeinzelError(msg)
    home = _home(settings)
    home.mkdir(mode=0o700, parents=True, exist_ok=True)
    name, place = _free(home, wish or given.name)
    try:
        source = str(given.path)
        clone = ("clone", "--quiet", "--no-local", "--single-branch", "--no-tags", "--no-recurse-submodules")
        _ALONE(git_command(*QUIET, *clone, "--template=", "--", source, str(place)), Path("/"))
        found = CodeCopy(name=name, session=session, folder=source, path=str(place), base="", made=datetime.now(UTC))
        found = found.model_copy(update={"base": found.head()})
        found.git("remote", "remove", "origin")
        for key, otherwise in (("user.name", "Heinzel"), ("user.email", "heinzel@localhost")):
            found.git("config", key, _persons(given.path, key) or otherwise)
        found.git("switch", "--quiet", "--create", found.branch)
        folder = settings.state_dir / COPIES
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        private_write(folder / f"{name}.json", found.model_dump_json())
    except (CommandFailed, HeinzelError, OSError) as exc:
        shutil.rmtree(place, ignore_errors=True)
        why = exc.stderr[:500] if isinstance(exc, CommandFailed) else str(exc)
        msg = f"hz could not make a copy of “{given.name}”: {why}"
        raise HeinzelError(msg) from exc
    return found


def commit(copy: CodeCopy, message: str) -> str:
    """Commit everything that is different in the copy; the number of the commit. No command may run in it meanwhile.

    Raises:
        HeinzelError: If nothing is different, or a second repository lies in it.
    """
    if (inner := _repository_in(copy.place)) is not None:
        msg = f"“{inner}” is a repository of its own inside the copy, which hz doesn't commit. Remove it first"
        raise HeinzelError(msg)
    copy.git("add", "--all")
    if not copy.git("diff", "--cached", "--name-only", "--no-ext-diff"):
        msg = "Nothing is different since the last commit, so there is nothing to commit"
        raise HeinzelError(msg)
    copy.git("commit", "--quiet", "--no-gpg-sign", f"--message={message}")
    return copy.head()


def forget_copies(state: Path, session: str) -> None:
    """Take down whose the copies of a deleted chat are. The folders stay: they are their person's."""
    for each in _all(state, session):
        (state / COPIES / f"{each.name}.json").unlink(missing_ok=True)


def _home(settings: "Settings") -> Path:
    return Path(os.path.realpath(shared_folder(settings) / CODE))


def _all(state: Path, session: str) -> list[CodeCopy]:
    found = list[CodeCopy]()
    for place in (state / COPIES).glob("*.json"):
        with contextlib.suppress(HeinzelError, OSError, ValueError):  # one that can't be read opens nothing
            found.append(CodeCopy.model_validate_json(private_read(place)))
    return sorted((each for each in found if each.session == session), key=lambda each: each.made)


def _is_there(place: Path) -> bool:
    return place.is_dir() and Path(os.path.realpath(place)) == place and (place / ".git").is_dir()


def _free(home: Path, wish: str) -> tuple[str, Path]:
    """A name nothing in there has yet, close to the wish.

    Raises:
        HeinzelError: If there are too many alike.
    """
    plain = re.sub(r"[^a-z0-9]+", "-", wish.casefold()).strip("-")[:50].strip("-") or "code"
    for number in range(1, 1000):
        name = plain if number == 1 else f"{plain}-{number}"
        if not os.path.lexists(home / name):
            return name, home / name
    msg = f"There are too many copies called “{plain}”"
    raise HeinzelError(msg)


def _persons(folder: Path, key: str) -> str:
    """What the person's own commits in this folder carry; empty if git isn't told."""
    try:
        return GitRunner(timeout=20.0)(git_command("-C", folder, "config", "--get", key), None).strip()
    except CommandFailed:
        return ""


def _repository_in(place: Path) -> str | None:
    """A second repository below the copy: git would go in there and obey what its settings say."""
    for top, folders, files in os.walk(place):
        inner = [each for each in (*folders, *files) if each.casefold() == ".git"]
        if inner and Path(top) != place:
            return str(Path(top).relative_to(place))
        folders[:] = [each for each in folders if each.casefold() != ".git"]
    return None


__all__ = [
    "CODE",
    "CodeCopy",
    "can_be_copied",
    "commit",
    "copies_of",
    "copy_at",
    "copy_named",
    "forget_copies",
    "make_copy",
]

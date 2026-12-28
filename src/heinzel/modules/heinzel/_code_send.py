"""The commits of a Heinzel leave this Mac: on a card first, and only the press of its person sends them (ADR 0224).

The card names the commit, where it goes and what is different, all of it as hz found it, not as the Heinzel says. The
press looks again: another commit, another place or a folder that was taken back sends nothing. hz pushes that commit to
a branch of its own name, never with force, and opens the pull request with the person's own `gh`.

Nothing of the copy runs meanwhile: no hook, also none of the person's, which would obey files that a command wrote.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._repository_copy",
    "heinzel.modules.heinzel._session_crud",
    "heinzel.modules.heinzel._session_models",
]

import re
from pathlib import Path
from typing import TYPE_CHECKING, Annotated, Final

from pydantic import Field

from heinzel import CurrentUser, HeinzelError, Kernel, Module
from heinzel.kernel import ActionGate, McpChatSessions
from heinzel.modules.heinzel._repository_copy import QUIET, CodeCopy, copies_of, copy_named
from heinzel.modules.heinzel._session_crud import SessionCrud
from heinzel.modules.heinzel._session_models import SessionId
from heinzel.services.core._git import CommandFailed, GitRunner, check_repository_url, git_command
from heinzel.spec._model import BaseModel
from heinzel.spec._session_contracts import ProposedCall

if TYPE_CHECKING:
    from collections.abc import Sequence

OPERATION: Final = "code-send"
_READS: Final = "mcp-stdio"
"""Who writes a card: the identity with which each turn does (`_direct_tools`)."""
_ROOM: Final = 6000
_SHOWN: Final = 60_000
_GITHUB: Final = re.compile(r"(?:https://|ssh://git@|git@)github\.com[/:]([\w.-]+/[\w.-]+?)(?:\.git)?/?")
_OUT: Final = GitRunner()
"""git and gh as the person has them, with their own sign-in."""


class CodeWork(BaseModel):
    """A Heinzel's copy of a code folder, and what is different in it."""

    name: str = Field(description="What the copy is called.")
    folder: str = Field(description="Where the copy lies.")
    of: str = Field(description="Your folder it was made from.")
    branch: str = Field(description="Its own branch.")
    commits: list[str] = Field(description="What the Heinzel committed, the newest first.")
    changed: str = Field(description="Which files are different, and by how many lines.")
    new: list[str] = Field(description="New files that are not committed yet.")
    difference: str = Field(default="", description="The difference itself, when you asked for one copy.")


def where_to(copy: CodeCopy) -> str:
    """The address the person's folder sends to.

    Raises:
        HeinzelError: If it has none hz may use.
    """
    try:
        found = _OUT(git_command("-C", copy.folder, "remote", "get-url", "--push", "origin"), None).strip()
        return check_repository_url(found)
    except CommandFailed:
        msg = f"“{Path(copy.folder).name}” has no remote called origin, so there is nowhere to send this"
        raise HeinzelError(msg) from None
    except ValueError as exc:
        raise HeinzelError(str(exc)) from None


def leave(kernel: Kernel, copy: CodeCopy, title: str, text: str, *, ask: bool) -> str:
    """Put the commits of a copy on a card; what the Heinzel hears.

    Raises:
        HeinzelError: If there is nothing to send, no place for it, or no card here.
    """
    if not kernel.provides(McpChatSessions) or not kernel.provides(ActionGate):
        msg = "There are no cards here"
        raise HeinzelError(msg)
    to, commits = where_to(copy), copy.commits()
    if not commits:
        msg = f"Nothing is committed in “{copy.name}” yet, so there is nothing to send"
        raise HeinzelError(msg)
    _nothing_else(copy)
    head = copy.head()
    changes = f"{'\n'.join(commits)}\n\n{copy.difference(head, short=True)}"
    user = kernel.resolve(CurrentUser)
    with user.using(None), user.local_read(_READS):
        kernel.resolve(ActionGate).propose(
            ProposedCall(
                session=kernel.resolve(McpChatSessions).heinzel_actions(copy.session),
                module="heinzel",
                operation=OPERATION,
                tool="heinzel_code_send",
                arguments={
                    "session_id": copy.session,
                    "work": copy.name,
                    "to": to,
                    "title": title,
                    "text": text,
                    "commit": head,
                    "changes": changes if len(changes) <= _ROOM else f"{changes[:_ROOM]}\n…",
                    "pull_request": ask and _GITHUB.fullmatch(to) is not None,
                },
                command=title,
            )
        )
    return (
        "Not sent yet: it stands on a card right below your answer, with the commits and where they go. Say in a "
        f"sentence what is on it, and that all of it can be read in {copy.path}. Only your person's press sends it."
    )


def _nothing_else(copy: CodeCopy) -> None:
    """Refuse to send commits of the person's own along that nobody has outside of this Mac yet.

    Raises:
        HeinzelError: If there are any.
    """
    try:
        own = _OUT(git_command("-C", copy.folder, "rev-list", "--count", copy.base, "--not", "--remotes=origin"), None)
    except CommandFailed as exc:
        msg = f"hz can't tell which commits are only on this Mac, so nothing goes out: {exc.stderr[:300]}"
        raise HeinzelError(msg) from exc
    if own.strip() != "0":
        msg = (
            f"{own.strip()} commits of your person in “{Path(copy.folder).name}” are only on this Mac and would go "
            "along. They push those first, or say how else they want your work"
        )
        raise HeinzelError(msg)


def _sent(copy: CodeCopy, to: str, commit: str) -> str:
    """Push exactly this commit to the branch of the copy; where it is now.

    Raises:
        HeinzelError: If anything is not as the card said, or it could not be sent.
    """
    if where_to(copy) != to:
        msg = "Your folder sends to another place now than the card says, so nothing was sent"
        raise HeinzelError(msg)
    if copy.head() != commit:
        msg = "There are other commits in the copy now than the card says, so nothing was sent. Ask for a new card"
        raise HeinzelError(msg)
    _nothing_else(copy)
    push: Sequence[str | Path] = (f"--git-dir={copy.path}/.git", "push", "--quiet", "--", to)
    try:
        _OUT(git_command(*QUIET, *push, f"{commit}:refs/heads/{copy.branch}"), Path("/"))
    except CommandFailed as exc:
        msg = f"git could not push {copy.branch}: {exc.stderr[:500]}"
        raise HeinzelError(msg) from exc
    return f"The branch {copy.branch} is at {to} now."


def _opened(copy: CodeCopy, to: str, title: str, text: str) -> str:
    """Open the pull request for a branch that was pushed; where it is, or why there is none."""
    if (github := _GITHUB.fullmatch(to)) is None:
        return "It is not on GitHub, so open the merge request there yourself."
    asks = ("--repo", github[1], "--head", copy.branch, "--title", title, "--body", text)
    try:
        opened = _OUT(["gh", "pr", "create", *asks], Path("/")).strip().splitlines()
    except (CommandFailed, HeinzelError) as exc:
        why = exc.stderr[:300] if isinstance(exc, CommandFailed) else str(exc)
        return f"Its pull request could not be opened: {why}"
    return f"Its pull request: {opened[-1] if opened else 'opened'}"


def _person_only(current: CurrentUser) -> None:
    from heinzel.modules.heinzel._job_operations import owner_only  # noqa: PLC0415 - an hz in the middle of its update lacks it

    try:
        owner_only(current)
    except HeinzelError:
        msg = "Only you see and send what your Heinzels did with your code, and no agent does it for you"
        raise HeinzelError(msg) from None


def register_code_operations(module: Module) -> None:
    """Declare what a person sees of a Heinzel's work on code, and the press that sends it."""

    @module.operation(private=True, heads={"cli", "web"}, audience="everyday")
    def code_work(
        kernel: Kernel,
        service: SessionCrud,
        current: CurrentUser,
        session_id: Annotated[SessionId, Field(description="Which Heinzel.")],
        work: Annotated[str, Field(max_length=60, description="Only this copy, with the difference itself.")] = "",
    ) -> list[CodeWork]:
        """List the copies of your code a Heinzel works in, with its commits and what is different."""
        _person_only(current)
        settings = kernel.settings
        named = [copy_named(settings, service, session_id, work)] if work else []
        return [
            CodeWork(
                name=each.name,
                folder=each.path,
                of=each.folder,
                branch=each.branch,
                commits=each.commits(),
                changed=each.difference(short=True),
                new=each.new_files(),
                difference=each.difference()[:_SHOWN] if work else "",
            )
            for each in named or copies_of(settings, service, session_id)
        ]

    @module.operation(private=True, read_only=False, heads={"web"}, audience="everyday", agents="never")
    def code_send(  # noqa: PLR0913, PLR0917 - all that stands on the card, and nothing else, decides what is sent
        kernel: Kernel,
        service: SessionCrud,
        current: CurrentUser,
        session_id: Annotated[SessionId, Field(description="Whose work it is.")],
        work: Annotated[str, Field(min_length=1, max_length=60, description="Which copy of the code.")],
        to: Annotated[str, Field(min_length=1, max_length=2048, description="Where the branch goes.")],
        title: Annotated[str, Field(min_length=1, max_length=200, description="The title of the pull request.")],
        text: Annotated[str, Field(min_length=1, max_length=20_000, description="What the pull request says.")],
        commit: Annotated[str, Field(pattern=r"^[0-9a-f]{40,64}$", description="The commit that is sent.")],
        changes: Annotated[str, Field(max_length=_ROOM + 10, description="What is different.")] = "",  # noqa: ARG001 - only to read
        pull_request: Annotated[bool, Field(description="Whether a pull request is opened.")] = False,
    ) -> str:
        """Send a Heinzel's commits to where your code folder sends its own, as a branch or a pull request.

        Raises:
            HeinzelError: If something is not as the card says, or it can't be sent.
        """
        _person_only(current)
        found = copy_named(kernel.settings, service, session_id, work)
        said = _sent(found, to, commit)
        return f"{said} {_opened(found, to, title, text)}" if pull_request else said


__all__ = ["OPERATION", "CodeWork", "leave", "register_code_operations", "where_to"]

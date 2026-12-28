"""The commits of a Heinzel leave this Mac: on a card first, and only the press of its person sends them (ADR 0224).

The card names the commit, where it goes and what is different, all of it as hz found it, not as the Heinzel says. The
press looks again: another commit, another place or a folder that was taken back sends nothing. It also asks that place
what it has, for all it lacks goes along at a push: if that is more than the card names, nothing is sent. hz pushes the
commit to a branch of its own name, never with force, and opens the pull request with the person's own `gh`.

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
from tempfile import TemporaryDirectory
from typing import TYPE_CHECKING, Annotated, Final
from urllib.parse import urlsplit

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
_WISH: Final = "send a Heinzel's commits"
"""How such a card begins: the first words of the operation, as `_card` of the chat says them."""
_MOST: Final = 3
"""How many of them wait at once for one Heinzel, as many as commands (`_command_card`)."""
_ROOM: Final = 20_000
"""So long is the list of what is different at most."""
_COMMITS: Final = 20
_LINE: Final = 100
"""So many commits it names, and so much of the first line of each."""
_SHOWN: Final = 60_000
_GITHUB: Final = re.compile(r"(?:https://|ssh://git@|git@)github\.com[/:]([\w.-]+/[\w.-]+?)(?:\.git)?/?")
_SCP: Final = re.compile(r"(?:[^@/]+@)?([^/:@]+):(.+)")
_SIGNED_IN: Final = re.compile(r"://\S*@")
_ASKED: Final = "hz-place"
"""What hz calls the place a branch goes to while it asks what is there."""
_THERE: Final = ("refs/heads/*", "refs/tags/*")
"""What counts as being at a place: what its branches and tags lead to."""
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
    """The address the person's folder sends to. One hz can't use is never repeated: a password may stand in it.

    Raises:
        HeinzelError: If it has none hz may use, or gets its own commits from another place.
    """
    name, asks = Path(copy.folder).name, ("-C", copy.folder, "remote", "get-url")
    try:
        comes_from = _OUT(git_command(*asks, "origin"), None).strip()
        to = check_repository_url(_OUT(git_command(*asks, "--push", "origin"), None))
    except CommandFailed:
        msg = f"“{name}” has no remote called origin, so there is nowhere to send this"
        raise HeinzelError(msg) from None
    except ValueError:
        msg = (
            f"hz can't use the address that “{name}” sends to. It takes one with https:// or ssh://, one like "
            "git@host:owner/name.git, or a folder on this Mac, and none with a password in it"
        )
        raise HeinzelError(msg) from None
    if _place(comes_from) != _place(to):
        msg = (
            f"“{name}” gets its commits from one place and sends them to another, so hz can't tell which of your "
            "person's own commits would go along. Nothing goes out from here; they push it themselves"
        )
        raise HeinzelError(msg)
    return to


def _place(address: str) -> tuple[str, str]:
    """The computer and the path an address means, however it is written: many get by https:// and send by ssh."""
    host, path = "", address
    if "://" in address:
        try:
            parts = urlsplit(address)
            host, path = f"{parts.hostname or ''}{f':{parts.port}' if parts.port else ''}", parts.path
        except ValueError:
            return "", address
    elif (short := _SCP.fullmatch(address)) is not None:
        host, path = short[1].lower(), short[2]
    return host, path.strip("/").removesuffix(".git")


def _said(failed: CommandFailed) -> str:
    """What git or gh said, without what somebody signs in with, should an address stand in it."""
    return _SIGNED_IN.sub("://", failed.stderr)[:500]


def _changes(copy: CodeCopy, head: str) -> str:
    """What the press sends, for the card: how many files and which, then the commits, a line each.

    A file that one commit changed and a later one put back is named as well, for it goes along in between. What finds
    no room is counted in the first line.
    """
    how = ("--no-ext-diff", "--no-textconv", "--no-renames", "--ignore-submodules=none")
    plain, span = ("-c", "core.quotePath=false"), f"{copy.base}..{head}"  # what could break a line is still quoted
    found = copy.git(*plain, "diff", "--numstat", *how, copy.base, head, "--").split("\n")
    files, more, less = dict[str, str](), 0, 0
    for new, old, path in (each.split("\t", 2) for each in found if each):
        text = new.isdecimal() and old.isdecimal()
        files[path] = f"{path}  +{new} -{old}" if text else f"{path}  (no text)"
        more, less = more + (int(new) if text else 0), less + (int(old) if text else 0)
    for path in copy.git(*plain, "log", "--format=", "--name-only", *how, span, "--").split("\n"):
        if path:
            files.setdefault(path, f"{path}  (changed and put back; its state in between goes along)")
    every = copy.commits(_LINE)
    commits = every[:_COMMITS]
    if len(every) > _COMMITS:
        commits.append(f"… and {len(every) - _COMMITS} older ones, not shown")
    below = "\n".join(["", f"{_many(len(every), 'commit')}, the newest first:", *commits])
    named, room = list[str](), _ROOM - len(below) - 300  # for the first line
    for line in files.values():
        if (room := room - len(line) - 1) < 0:
            break
        named.append(line)
    first = f"{_many(len(files), 'file')}, {_many(more, 'line')} added and {less} removed"
    if (left := len(files) - len(named)) > 0:
        first += f". {left} of them are NOT named here, for there are too many; read them in the copy “{copy.name}”"
    return "\n".join([f"{first}:", *named, below])


def _many(count: int, what: str) -> str:
    return f"{count} {what}" if count == 1 else f"{count} {what}s"


def leave(kernel: Kernel, copy: CodeCopy, title: str, text: str, *, ask: bool) -> str:
    """Put the commits of a copy on a card; what the Heinzel hears.

    Raises:
        HeinzelError: If there is nothing to send, no place for it, no card here, or three of them wait already.
    """
    if not kernel.provides(McpChatSessions) or not kernel.provides(ActionGate):
        msg = "There are no cards here"
        raise HeinzelError(msg)
    to, head = where_to(copy), copy.head()
    if head == copy.base:
        msg = f"Nothing is committed in “{copy.name}” yet, so there is nothing to send"
        raise HeinzelError(msg)
    _nothing_else(copy)
    changes = _changes(copy, head)
    user = kernel.resolve(CurrentUser)
    with user.using(None), user.local_read(_READS):
        sessions = kernel.resolve(McpChatSessions)
        waits = sum(card.what.startswith(_WISH) and card.state == "waits" for card in sessions.cards(copy.session))
        if waits >= _MOST:
            msg = f"{_MOST} cards with commits of yours wait already, so this one got none. Your person decides first"
            raise HeinzelError(msg)
        kernel.resolve(ActionGate).propose(
            ProposedCall(
                session=sessions.heinzel_actions(copy.session),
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
                    "changes": changes,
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
    """Refuse a card for work on commits of the person's own that nobody has outside of this Mac yet.

    By what their folder remembers, and without the network: only a press asks the place itself (`_all_there`).

    Raises:
        HeinzelError: If there are any.
    """
    try:
        own = _OUT(git_command("-C", copy.folder, "rev-list", "--count", copy.base, "--not", "--remotes=origin"), None)
    except CommandFailed as exc:
        msg = f"hz can't tell which commits are only on this Mac, so nothing goes out: {_said(exc)}"
        raise HeinzelError(msg) from exc
    if own.strip() != "0":
        msg = (
            f"{own.strip()} commits of your person in “{Path(copy.folder).name}” are only on this Mac and would go "
            "along. They push those first, or say how else they want your work"
        )
        raise HeinzelError(msg)


def _exactly(to: str) -> tuple[str, ...]:
    """Settings with which git goes to this very address: the person's may send a push elsewhere than a question."""
    return ("-c", f"url.{to}.insteadOf={to}", "-c", f"url.{to}.pushInsteadOf={to}")


def _all_there(copy: CodeCopy, to: str) -> None:
    """Refuse to send anything if the place lacks a commit the copy began with: it would go along, on no card.

    What the person's folder remembers of its origin can't tell: git keeps it when the address changes.

    Raises:
        HeinzelError: If it lacks any, or can't be asked.
    """
    try:
        lacks = _lacking(copy, to)
    except (CommandFailed, OSError, ValueError) as exc:
        why = _said(exc) if isinstance(exc, CommandFailed) else "its answer could not be read"
        msg = f"hz can't tell which commits {to} has already, so nothing was sent: {why}"
        raise HeinzelError(msg) from None
    if lacks:
        msg = (
            f"{to} does not have {_many(lacks, 'older commit')} this work is built on. They would go along, and the "
            "card doesn't name them, so nothing was sent. If they may go there, push them yourself first, then ask for "
            "a new card"
        )
        raise HeinzelError(msg)


def _lacking(copy: CodeCopy, to: str) -> int:
    """How many of the commits the copy began with no branch and no tag of the place leads to.

    If the place has commits the copy doesn't know, hz gets those into a folder of its own for as long as it counts,
    without their files where the place can leave them out.
    """
    asks = (*QUIET, *_exactly(to))
    there = _OUT(git_command(*asks, "ls-remote", "--quiet", "--", to, *_THERE), Path("/"))
    if copy.base in {line.split("\t")[0] for line in there.splitlines()}:
        return 0
    with TemporaryDirectory(prefix="heinzel-code-", ignore_cleanup_errors=True) as folder:
        own, known, it = Path(folder), Path(copy.path) / ".git", f"--git-dir={folder}"
        kind = f"--object-format={copy.git('rev-parse', '--show-object-format')}"
        _OUT(git_command(*QUIET, "init", "--quiet", "--bare", "--template=", kind, folder), own)
        (own / "objects/info").mkdir(exist_ok=True)
        (own / "objects/info/alternates").write_text(f"{known / 'objects'}\n", encoding="utf-8")
        if (known / "shallow").is_file():  # the person's folder has only the newest commits
            (own / "shallow").write_bytes((known / "shallow").read_bytes())
        get = ("fetch", "--quiet", "--no-tags", "--no-write-fetch-head", "--filter=tree:0", _ASKED)
        refs = [f"+{each}:{each}" for each in _THERE]
        _OUT(git_command(*asks, "-c", f"remote.{_ASKED}.url={to}", it, *get, *refs), own)
        return int(_OUT(git_command(*QUIET, it, "rev-list", "--count", copy.base, "--not", "--all"), own))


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
    _all_there(copy, to)
    alone = ("--no-follow-tags", "--recurse-submodules=no")  # whatever the person's settings add to a push
    push: Sequence[str | Path] = (f"--git-dir={copy.path}/.git", "push", "--quiet", *alone, "--", to)
    try:
        _OUT(git_command(*QUIET, *_exactly(to), *push, f"{commit}:refs/heads/{copy.branch}"), Path("/"))
    except CommandFailed as exc:
        msg = f"git could not push {copy.branch}: {_said(exc)}"
        raise HeinzelError(msg) from None
    return f"The branch {copy.branch} is at {to} now."


def _opened(copy: CodeCopy, to: str, title: str, text: str) -> str:
    """Open the pull request for a branch that was pushed; where it is, or why there is none."""
    if (github := _GITHUB.fullmatch(to)) is None:
        return "It is not on GitHub, so open the merge request there yourself."
    asks = ("--repo", github[1], "--head", copy.branch, "--title", title, "--body", text)
    try:
        opened = _OUT(["gh", "pr", "create", *asks], Path("/")).strip().splitlines()
    except (CommandFailed, HeinzelError) as exc:
        why = _said(exc) if isinstance(exc, CommandFailed) else str(exc)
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
        changes: Annotated[str, Field(max_length=_ROOM, description="What is different.")] = "",  # noqa: ARG001 - only to read
        pull_request: Annotated[bool, Field(description="Whether a pull request is opened.")] = False,
    ) -> str:
        """Send a Heinzel's commits to where your code folder sends its own, as a branch or a pull request.

        Raises:
            HeinzelError: If something is not as the card says, or it can't be sent.
        """
        _person_only(current)
        # Only for a press. By its old name: a running hz that is updated in place has that module loaded already.
        from heinzel.modules.heinzel._command_operations import _hands  # noqa: PLC0415 # pyright: ignore[reportPrivateUsage]

        try:
            _hands(kernel, service, current, session_id, starts=True)  # switched off since the card was made: no
        except HeinzelError as exc:
            msg = f"{str(exc).rstrip('.')}. Once commands are on again, ask your Heinzel for this anew"
            raise HeinzelError(msg) from None
        found = copy_named(kernel.settings, service, session_id, work)
        said = _sent(found, to, commit)
        return f"{said} {_opened(found, to, title, text)}" if pull_request else said


__all__ = ["OPERATION", "CodeWork", "leave", "register_code_operations", "where_to"]

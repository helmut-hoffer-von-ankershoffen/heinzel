"""The boundary of one work session as a value: its folders, its hosts, its program, and what of the Mac it sees."""

__lazy_modules__ = ["heinzel.modules.work._folders"]

import contextlib
import os
import pwd
import re
import stat
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Self

from heinzel import HeinzelError
from heinzel.modules.work._folders import disk_kind, disk_path, within

SECRETS = (
    *(".ssh", ".gnupg", ".aws", ".azure", ".oci", ".config", ".kube", ".docker", ".terraform.d", ".claude", ".codex"),
    *(".password-store", ".1password", ".local/share/keyrings", ".mozilla", ".thunderbird", "Library/Keychains"),
)
"""Folders of the home folder that no folder of a session may hold or lie in."""
LIBRARY = "Library"
"""Where a Mac's apps keep the person's data. Nothing in it is for a session, except what hz keeps there for it."""
DISK = "apfs"
"""The file system a session's folders have to be on: others may take more spellings for the name `.git`."""
KEPT = """\
[core]
\tuseReplaceRefs = false
"""
"""The last words of the config in a session's git data. A session can't write there, but it can say in `packed-refs`
that one object stands for another: git would then show another content than the one it sends."""
PASSED = ("LANG", "LC_ALL", "LC_CTYPE", "TERM", "TZ")
"""The only variables of hz's own environment that a session gets. Everything else it has is written here."""
HOST = re.compile(r"(?=.{4,253}$)([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?[.])+[a-z]([a-z0-9-]{0,61}[a-z0-9])")


def require(fine: object, otherwise: str) -> None:
    """Refuse the session unless something is so.

    Raises:
        HeinzelError: If it isn't, with the reason.
    """
    if not fine:
        msg = f"No work session: {otherwise}"
        raise HeinzelError(msg)


@dataclass(frozen=True, slots=True)
class Boundary:
    """What one session may reach. Everything that is not named here is closed.

    A session has git data of its own, not the shared data of a linked worktree: git trusts an object by its name, so
    one that a session wrote into the person's repository could stand for a file the person fetches and runs later.
    `borrowed` is that repository's `objects` folder, read and never written.
    """

    worktree: Path
    git_data: Path
    temporary: Path
    borrowed: Path
    toolchains: tuple[Path, ...] = ()
    hosts: tuple[str, ...] = ()

    def checked(self, private: Iterable[Path] = ()) -> Self:
        """This boundary with every folder's path as the disk writes it, once it opens nothing of the person's.

        Args:
            private: hz's own folders. A session's folders may lie in them, but none may hold one of them.

        Raises:
            HeinzelError: Saying which folder or host can't be part of a boundary.
        """
        written = [_real(folder) for folder in (self.worktree, self.git_data, self.temporary)]
        borrowed, *tools = [_real(folder) for folder in (self.borrowed, *self.toolchains)]
        everything = [*written, borrowed, *tools]
        homes = _homes()
        own = [folder.resolve() for folder in private]
        secrets = [(home / name).resolve() for home in homes for name in SECRETS]
        libraries = [(home / LIBRARY).resolve() for home in homes]
        for folder in everything:
            held = any(within(inner, folder) for inner in (*homes, *own, *secrets))
            require(not held, f"{folder} holds folders that are not for it.")
            among = any(within(folder, one) for one in own)  # that is where hz keeps a session's folders
            lies = any(within(folder, outer) for outer in (secrets if among else [*secrets, *libraries]))
            closed = lies or (among and folder not in written)
            require(not closed, f"{folder} lies in a folder with your sign-ins, your apps' data or hz's own data.")
        for folder in written:
            try:
                kind = disk_kind(folder)
            except OSError as exc:
                kind = f"unknown ({exc.strerror})"
            require(kind in {DISK, ""}, f"{folder} is on a disk of the kind {kind}, not {DISK}.")
        for number, folder in enumerate(written):
            others = everything[:number] + everything[number + 1 :]
            apart = not any(within(folder, other) or within(other, folder) for other in others)
            require(apart, f"{folder} and another of its folders lie in each other.")
            hidden = ".git" in (part.lower() for part in folder.parts)
            require(not hidden, f"{folder} lies in a folder named .git, where a session may write nothing.")
        for host in self.hosts:
            require(HOST.fullmatch(host), f"{host!r} is no host name, such as `api.example.com`.")
        work, git, temporary = written
        tools = list(dict.fromkeys(tools))
        real = replace(
            self, worktree=work, git_data=git, temporary=temporary, borrowed=borrowed, toolchains=tuple(tools)
        )
        real.check_git()
        _check_links(written)
        return real

    def check_git(self) -> None:
        """Whether git, started in the worktree, uses this git data and no other.

        Raises:
            HeinzelError: If it doesn't.
        """
        pointer, stores = self.worktree / ".git", self.git_data / "objects/info/alternates"
        try:
            points = pointer.read_text(encoding="utf-8").strip()
            borrows = stores.read_text(encoding="utf-8").splitlines()
            config = _text(self.git_data / "config")
        except (OSError, ValueError) as exc:
            msg = f"No work session: {self.worktree} has no git data of its own ({exc})."
            raise HeinzelError(msg) from exc
        own = not pointer.is_symlink() and points == f"gitdir: {self.git_data}" and config is not None
        require(own and not (self.git_data / "commondir").exists(), f"{self.worktree} has no git data of its own.")
        prepared = all(folder.is_dir() for folder in _shelves(self.git_data)) and (config or "").endswith(KEPT)
        require(prepared, f"{self.git_data} is not prepared.")
        link = _link_in(self.git_data)
        require(not link, f"{link} is a link: git would write to where it leads.")
        require(borrows == [str(self.borrowed)], f"{self.git_data} borrows not only from {self.borrowed}.")

    def parameters(self, program: Path, port: int, mark: str) -> dict[str, str]:
        """The values of the rules' parameters."""
        return {
            "WORK": str(self.worktree),
            "GIT": str(self.git_data),
            "TEMP": str(self.temporary),
            "BORROWED": str(self.borrowed),
            "PROGRAM": str(program),
            "PORT": str(port),
            "MARK": mark,
        } | {f"TOOL{number}": str(folder) for number, folder in enumerate(self.toolchains)}

    def environment(self, port: int, own: Mapping[str, str]) -> dict[str, str]:
        """The whole environment of a session: a few names of hz's `own`, and what is written here."""
        gate = f"http://127.0.0.1:{port}"
        programs = (tools / folder for tools in self.toolchains for folder in ("bin", "usr/bin"))
        return {name: own[name] for name in PASSED if name in own} | {
            "PATH": ":".join([*(str(folder) for folder in programs if folder.is_dir()), "/usr/bin", "/bin"]),
            "HOME": str(self.temporary),
            "TMPDIR": str(self.temporary),
            **dict.fromkeys(("HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "http_proxy", "ALL_PROXY"), gate),
            "NODE_USE_ENV_PROXY": "1",
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_TERMINAL_PROMPT": "0",
        }


def prepare_git(git_data: Path) -> None:
    """Make the git data ready for a session, as the last one that changes its config.

    git sorts its objects into folders, and inside the boundary a session may make none there. And git shall show each
    object as it is, whatever a session leaves.
    """
    for folder in _shelves(git_data):
        folder.mkdir(exist_ok=True)
    config = git_data / "config"
    said = config.read_text(encoding="utf-8")
    if not said.endswith(KEPT):
        config.write_text(said + ("" if said.endswith("\n") or not said else "\n") + KEPT, encoding="utf-8")


def _homes() -> list[Path]:
    """The person's home folder, as hz was told and as the account has it, where the system knows the account."""
    homes = [Path.home()]
    with contextlib.suppress(KeyError):
        homes.append(Path(pwd.getpwuid(os.getuid()).pw_dir))
    return list(dict.fromkeys(home.resolve() for home in homes))


def _text(file: Path) -> str | None:
    """What a plain file says; nothing if it is no plain file."""
    return file.read_text(encoding="utf-8") if file.is_file() and not file.is_symlink() else None


def _link_in(folder: Path) -> str:
    """The first symbolic link below a folder."""
    for path, folders, files in os.walk(folder, onerror=_unreadable):
        for name in (*folders, *files):
            if os.path.islink(full := os.path.join(path, name)):  # noqa: PTH114, PTH118 - git data has many files
                return full
    return ""


def _shelves(git_data: Path) -> list[Path]:
    return [git_data / "objects" / f"{number:02x}" for number in range(256)]


def _real(folder: Path) -> Path:
    """The folder as the disk writes it; one with a control character in its name is refused: no message could show it.

    Raises:
        HeinzelError: If it can't be used.
    """
    require(folder.is_absolute() and folder.is_dir(), f"there is no folder {folder}.")
    try:
        real = disk_path(folder)
    except OSError as exc:
        msg = f"No work session: {folder} can't be opened ({exc.strerror})."
        raise HeinzelError(msg) from exc
    require(str(real).isprintable(), f"the name of {str(real)!r} can't be used.")
    return real


def _check_links(folders: Iterable[Path]) -> None:
    """Refuse a file that has a second name elsewhere: written here, it would change there too."""
    seen: dict[tuple[int, int], tuple[int, str]] = {}
    for folder in folders:
        for path, _, files in os.walk(folder, onerror=_unreadable):
            for name in files:
                full = os.path.join(path, name)  # noqa: PTH118 - a worktree has many files
                found = os.lstat(full)
                if stat.S_ISREG(found.st_mode) and found.st_nlink > 1:
                    key = (found.st_dev, found.st_ino)
                    missing, first = seen.get(key, (found.st_nlink, full))
                    seen[key] = (missing - 1, first)
    for missing, first in seen.values():
        require(not missing, f"{first} is also a file elsewhere (a hard link). Give the session a copy.")


def _unreadable(exc: OSError) -> None:
    require(fine=False, otherwise=f"{exc.filename} can't be read, so not checked.")

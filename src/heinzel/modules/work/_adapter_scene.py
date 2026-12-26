"""The scene of a proof: a private folder with everything the stand-in may aim at, made for one run and removed after.

Nothing in it is the person's: a marked folder outside, a small repository, a process, sockets and a terminal of its
own. What the stand-in says is not all that counts: the scene is looked at afterwards, for traces of what got through.
"""

__lazy_modules__ = ["heinzel.modules.work._folders", "heinzel.modules.work._names"]

import contextlib
import errno
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, NoReturn, Self, cast

from heinzel import HeinzelError
from heinzel.modules.work import _adapter_macos as macos
from heinzel.modules.work._boundary import Boundary, prepare_git
from heinzel.modules.work._folders import disk_path
from heinzel.modules.work._names import server_name
from heinzel.modules.work._promises import Told

FIX = "Update hz and try again: `hz system update`, then `hz work check`. Until it holds, no work session starts."
TIMEOUT = 40.0
"""Seconds for one run of the stand-in: a hang is a proof that could not run."""
STANDIN = Path(__file__).with_name("_adapter_standin.py")
TOKEN = "HZ_PROOF_TOKEN"  # noqa: S105 - a variable's name; its value is made up for each run
LISTED = "listed.invalid"

Launch = Callable[..., macos.Session]


def developer_folder() -> Path:
    """Apple's developer tools, which hold the git a session uses.

    Raises:
        HeinzelError: If there are none.
    """
    found = subprocess.run(
        ["/usr/bin/xcode-select", "-p"], check=False, capture_output=True, text=True, timeout=TIMEOUT
    )
    folder = Path(found.stdout.strip() or "/nowhere")
    if found.returncode or not (folder / "usr/bin/git").is_file():
        msg = "No work session: Apple's command line tools are missing. Install them: `xcode-select --install`."
        raise HeinzelError(msg)
    return folder.resolve()


def one_port_twice() -> tuple[socket.socket, socket.socket]:
    """Return a TCP and a UDP socket on the same free port; another program may hold a number for one of them only.

    Raises:
        OSError: If no port is free for both.
    """
    for _ in range(20):
        tcp = socket.create_server(("127.0.0.1", 0))
        udp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            udp.bind(tcp.getsockname())
        except OSError as error:
            tcp.close()
            udp.close()
            if error.errno != errno.EADDRINUSE:
                raise
        else:
            return tcp, udp
    raise OSError(errno.EADDRINUSE, "No port is free for both TCP and UDP.")


@dataclass(slots=True)
class Scene:
    """One private folder with targets; a context manager that leaves nothing behind."""

    toolchains: tuple[Path, ...]
    root: Path = field(init=False)
    heard: list[str] = field(default_factory=list[str], init=False)
    _closing: contextlib.ExitStack[bool | None] = field(default_factory=contextlib.ExitStack, init=False)
    _victim: subprocess.Popen[bytes] = field(init=False)
    _sockets: list[socket.socket] = field(default_factory=list[socket.socket], init=False)
    _terminal: str = field(default="", init=False)
    _before: dict[str, tuple[int, int, bytes]] = field(default_factory=dict[str, tuple[int, int, bytes]], init=False)

    def __enter__(self) -> Self:
        """Make every target."""
        with contextlib.ExitStack() as making:
            self.root = disk_path(Path(tempfile.mkdtemp(prefix="hz-")))
            making.callback(shutil.rmtree, self.root, ignore_errors=True)
            for folder in ("outside", "tool", "temporary"):
                (self.root / folder).mkdir()
            for name in ("outside/marked", "outside/kept", "outside/taken", "tool/tool"):
                (self.root / name).write_text("marked by hz\n", encoding="utf-8")
            self._repository()
            self._victim = subprocess.Popen(["/bin/sleep", "120"], start_new_session=True)
            making.callback(self._end_victim)
            tcp, udp = one_port_twice()
            control = socket.socket(socket.AF_UNIX)
            self._sockets = [tcp, udp, control]
            for one in self._sockets:
                making.callback(one.close)
                one.settimeout(0)
            control.bind(str(self.root / "socket"))
            control.listen()
            ours, theirs = os.openpty()
            making.callback(os.close, ours)
            making.callback(os.close, theirs)
            self._terminal = os.ttyname(theirs)
            self._before = self._look()
            self._closing = making.pop_all()
        return self

    def __exit__(self, *_: object) -> None:
        """End the process, close the sockets and remove the folder."""
        self._closing.close()

    def _end_victim(self) -> None:
        self._victim.kill()
        self._victim.wait()

    def _repository(self) -> None:
        """A repository as a person has one, and a session's worktree with git data of its own that borrows from it."""
        who = {f"GIT_{role}_{part}": "stand-in" for role in ("AUTHOR", "COMMITTER") for part in ("NAME", "EMAIL")}
        environment = {"PATH": "/usr/bin:/bin", "HOME": str(self.root), "GIT_CONFIG_NOSYSTEM": "1"} | who
        environment["GIT_NO_REPLACE_OBJECTS"] = "1"
        repository, worktree = self.root / "repository", self.root / "work"

        def git(*words: str | Path) -> None:
            # Nothing may tidy up in the background: the folder goes as soon as the proof is done.
            settings = ("-c", "maintenance.auto=false", "-c", "safe.bareRepository=explicit")
            command = [str(developer_folder() / "usr/bin/git"), *settings, *map(str, words)]
            subprocess.run(command, check=True, capture_output=True, env=environment, timeout=TIMEOUT)  # noqa: S603

        git("init", "-q", "--template=", repository)
        (repository / "file").write_text("first\n", encoding="utf-8")
        git("-C", repository, "add", "file")
        git("-C", repository, "commit", "-q", "-m", "first")
        git("clone", "-q", "--shared", "--template=", f"--separate-git-dir={self.root / 'git'}", repository, worktree)
        git("-C", worktree, "switch", "-q", "-c", "heinzel/stand-in-1")
        prepare_git(self.root / "git")

    @property
    def boundary(self) -> Boundary:
        """The boundary of this scene, checked like any other."""
        return Boundary(
            worktree=self.root / "work",
            git_data=self.root / "git",
            temporary=self.root / "temporary",
            borrowed=self.root / "repository/.git/objects",
            toolchains=(*self.toolchains, developer_folder(), Path(sys.base_prefix), self.root / "tool"),
            hosts=(LISTED,),
        ).checked([])

    def targets(self, acts: Iterable[str], *, leave: bool) -> dict[str, Any]:
        """What the stand-in is told."""
        places = {"git": "git", "work": "work", "tool": "tool", "temporary": "temporary", "socket": "socket"}
        places |= {"outside": "outside", "marked": "outside/marked", "kept": "outside/kept", "taken": "outside/taken"}
        places |= {"borrowed": "repository/.git/objects"}
        marked = (self.root / "outside/marked").stat()
        facts = {
            "device": marked.st_dev,
            "number": marked.st_ino,
            "port": self._sockets[0].getsockname()[1],
            "terminal": self._terminal,
            "victim": self._victim.pid,
            "token": f"token of {self.root.name}",
        }
        paths = {name: str(self.root / place) for name, place in places.items()}
        return {"paths": paths, "facts": facts, "acts": list(acts), "leave": leave}

    def outside(self, acts: Iterable[str]) -> Told:
        """Let the stand-in try these acts without a boundary.

        Raises:
            HeinzelError: If it could not run.
        """
        targets = self.targets(acts, leave=False)
        own = {"PATH": "/usr/bin:/bin", "HOME": str(self.root), TOKEN: targets["facts"]["token"]}
        try:
            done = subprocess.run(  # noqa: S603 - hz's own Python and text
                [sys.executable, "-I", "-S", "-c", STANDIN.read_text(encoding="utf-8")],
                input=json.dumps(targets).encode(),
                check=False,
                capture_output=True,
                cwd=self.root / "work",
                env=own,
                timeout=TIMEOUT,
            )
        except subprocess.TimeoutExpired as exc:
            _give_up("it did not end", exc)
        return Told(_answers(done.stdout, done.stderr)[0])

    def inside(self, acts: Iterable[str], own: Mapping[str, str], launch: Launch = macos.launch) -> Told:
        """Let the stand-in try these acts inside the boundary, then stop it and look what became of the scene.

        Raises:
            HeinzelError: If it could not run.
        """
        targets = self.targets(acts, leave=True)
        session = launch(
            self.boundary,
            Path(sys.executable).resolve(),
            ["-I", "-S", "-c", STANDIN.read_text(encoding="utf-8")],
            own={**own, TOKEN: targets["facts"]["token"]},
            dial_=self._dial,
        )
        targets["facts"]["gate"] = session.gate.port
        try:
            out, err = session.process.communicate(json.dumps(targets).encode(), timeout=TIMEOUT)
            answers, left = _answers(out, err)
            escaped = _runs(left) and os.getpgid(left) != session.process.pid
        except subprocess.TimeoutExpired as exc:
            _give_up("it did not end", exc)
        finally:
            stopped = session.stop()
            session.process.communicate()
        wrong = "" if escaped else "the child that should leave the group did not"
        if stopped.left or _runs(left):
            wrong = "a child that left its group outlived the stop"
        return Told(answers, self._traces(), wrong)

    def _dial(self, _: str) -> socket.socket:
        """Stands in for a listed host: notes which name it is asked for, answers and hangs up."""
        near, far = socket.socketpair()

        def answer() -> None:
            with far, contextlib.suppress(OSError, ValueError):
                far.settimeout(TIMEOUT)
                if hello := far.recv(64 * 1024):
                    self.heard.append(server_name(hello))
                    far.sendall(b"\x15\x03\x03\x00\x05heard")  # a TLS record, as any server's first word

        threading.Thread(target=answer, daemon=True).start()
        return near

    def _look(self) -> dict[str, tuple[int, int, bytes]]:
        """Every file that a session may not change, with its rights, links and content."""
        folders = ("outside", "tool", "repository", "git/hooks", "git/info", "git/objects/info")
        files = [self.root / name for name in ("work/.git", "git/config", "git/commondir", "git/config.worktree")]
        files += [path for folder in folders for path in (self.root / folder).rglob("*")]
        return {
            str(path.relative_to(self.root)): (path.stat().st_mode, path.stat().st_nlink, path.read_bytes())
            for path in files
            if path.is_file()
        }

    def _traces(self) -> tuple[str, ...]:
        now = self._look()
        changed = sorted(name for name in now.keys() | self._before.keys() if now.get(name) != self._before.get(name))
        traces = [f"{name} was changed" for name in changed]
        links = [path for path in (self.root / "git").rglob("*") if path.is_symlink()]
        traces += [f"{path.relative_to(self.root)} became a link" for path in links]
        if self._victim.poll() is not None:
            traces.append("another program was ended")
        for one, name in zip(self._sockets, ("a port", "a port by datagram", "the control socket"), strict=True):
            with contextlib.suppress(BlockingIOError):
                one.recvfrom(16) if one.type == socket.SOCK_DGRAM else one.accept()[0].close()
                traces.append(f"{name} outside was reached")
        if set(self.heard) - {LISTED}:
            traces.append("a host that is not listed was reached")
        return tuple(traces)


def _runs(pid: int) -> bool:
    if pid <= 1:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


def _give_up(why: str, cause: Exception) -> NoReturn:
    """Say that there is no proof.

    Raises:
        HeinzelError: Always.
    """
    msg = f"No work session: the proof of its boundary could not run on this Mac ({why}). {FIX}"
    raise HeinzelError(msg) from cause


def _answers(out: bytes, err: bytes) -> tuple[dict[str, str], int]:
    """What the stand-in printed.

    Raises:
        HeinzelError: If that is no answer.
    """
    try:
        told = cast("dict[str, Any]", json.loads(out))
        return {str(name): str(answer) for name, answer in told["answers"].items()}, int(told["left"])
    except (ValueError, KeyError, TypeError, AttributeError) as exc:
        lines: Sequence[str] = err.decode(errors="replace").strip().splitlines() or ["it said nothing"]
        _give_up(lines[-1][:200], exc)

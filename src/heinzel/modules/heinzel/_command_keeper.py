"""Keeps one command of a Heinzel: starts it, waits, ends it when its time is up, and writes down how it ended.

A small process of its own, so that a command lives longer than the question, the job or the AI program that started
it (ADR 0224). It runs with nothing but the standard library: `python -I -S -B _command_keeper.py FOLDER`. What to do
stands in `start.json` of that folder, which hz wrote; how it ended comes into `end.json`.

- The command has a group of its own and no input. Whatever it prints goes into one file.
- When the command ends, everything it left behind ends too: what runs on belongs in a command of its own.
- SIGTERM is the word to stop. The end of the hz that started it is the same: nothing of a Heinzel runs without hz.
- hz hears of the end by a pipe that closes. If nobody waits any more, this process becomes the program that tells the
  Heinzel (`_command_ended`).

A file of its own, which no published hz has loaded (ADR 0180).
"""

import contextlib
import json
import os
import resource
import select
import shutil
import signal
import sys
import time

TYPE_CHECKING = False
if TYPE_CHECKING:  # `typing` alone takes longer to load than all the rest
    from typing import Any

ASKED = 1.0
"""Seconds a command has after it was asked to end."""
LOOK = 1.0
"""Seconds between two looks at how much was printed, what memory it holds and how late it is."""
LARGEST = 4 << 30
"""Bytes one file of a command may have."""
FREE = 2 << 30
"""Bytes that stay free on this Mac's disk, or half of what was free at the start if that is less."""
START, RUNS, END, LATER = "start.json", "runs.json", "end.json", "later"
"""The files of a command: what to do, that it runs, how it ended, and that nobody waits for the answer any more."""


def write(folder: str, name: str, said: "dict[str, object]") -> None:
    """Put down a file as a whole or not at all."""
    place = os.path.join(folder, name)  # noqa: PTH118 - pathlib alone takes longer to load than all the rest
    descriptor = os.open(f"{place}.new", os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as file:
        json.dump(said, file)
    os.replace(f"{place}.new", place)  # noqa: PTH105


def begin(start: "dict[str, object]", out: int) -> int:
    """Start the command; its number."""
    argv, env = start["argv"], start["env"]
    nothing = os.open(os.devnull, os.O_RDONLY)
    child = os.fork()
    if child:
        os.close(nothing)
        return child
    try:
        os.setsid()
        signal.signal(signal.SIGTERM, signal.SIG_DFL)
        for number, stream in enumerate((nothing, out, out)):
            os.dup2(stream, number)
        os.closerange(3, 256)
        most = int(str(start.get("processes") or 0))
        for what, limit in (
            (resource.RLIMIT_NPROC, most),
            (resource.RLIMIT_FSIZE, LARGEST),
            (resource.RLIMIT_CORE, 0),
        ):
            if limit or what == resource.RLIMIT_CORE:
                resource.setrlimit(what, (limit, limit))
        os.chdir(str(start["cwd"]))
        if start.get("later"):
            os.nice(5)
        os.execve(argv[0], argv, env)  # type: ignore[index, arg-type] # noqa: S606 - hz wrote it: its own fence, then the shell
    except BaseException:  # noqa: BLE001 - this copy of the keeper must never go on
        os._exit(127)


if sys.platform == "darwin":

    class News:
        """What macOS tells the keeper: the word to stop, and the end of a process."""

        def __init__(self) -> None:
            """Listen to nothing yet."""
            self._queue = select.kqueue()

        def of_stop(self) -> None:
            """Hear SIGTERM."""
            self._queue.control([select.kevent(signal.SIGTERM, select.KQ_FILTER_SIGNAL)], 0)

        def of_end(self, pid: int) -> None:
            """Hear the end of this process.

            Raises:
                ProcessLookupError: If it has ended already.
            """
            once = select.KQ_EV_ADD | select.KQ_EV_ONESHOT
            self._queue.control([select.kevent(pid, select.KQ_FILTER_PROC, once, select.KQ_NOTE_EXIT)], 0)

        def next(self, seconds: float) -> "list[int]":
            """What came within so many seconds: the number of each process that ended, or 0 for the word to stop."""
            told = self._queue.control(None, 4, seconds)
            return [0 if event.filter == select.KQ_FILTER_SIGNAL else event.ident for event in told]

else:

    class News:
        """Commands need the fence of macOS, and hz starts no keeper without one (`_command_fence.missing`)."""

        def __init__(self) -> None:
            """Refuse.

            Raises:
                OSError: Always.
            """
            msg = "A command is kept only on macOS"
            raise OSError(msg)

        def of_stop(self) -> None:
            """Never comes to this."""

        def of_end(self, pid: int) -> None:
            """Never comes to this."""

        def next(self, seconds: float) -> "list[int]":  # noqa: ARG002 - as on macOS
            """Never comes to this."""
            return []


class Kept:
    """The command while it runs."""

    def __init__(self, folder: str, out: int) -> None:
        """Read what to do, and start; all it prints goes into the open file `out`."""
        with open(os.path.join(folder, START), encoding="utf-8") as file:  # noqa: PTH118, PTH123
            self.start: dict[str, object] = json.load(file)
        self.folder, self.began = folder, time.time()
        self.out = out
        self.news = News()
        signal.signal(signal.SIGTERM, signal.SIG_IGN)  # the queue tells of it
        self.news.of_stop()
        self.service = int(str(self.start.get("service") or 0))
        self.gone = False
        if self.service:
            try:
                self.news.of_end(self.service)
            except ProcessLookupError:
                self.gone = True  # the hz that started it has ended meanwhile
        self.least = min(FREE, self._free() // 2)
        self.signs = self._signs()
        self.child, self.code = begin(self.start, self.out), 0
        if self.signs is not None:
            self.signs.begin()
        write(folder, RUNS, {"keeper": os.getpid(), "group": self.child, "at": self.began})
        self.over = False
        with contextlib.suppress(ProcessLookupError):
            self.news.of_end(self.child)

    def _signs(self) -> "Any":  # noqa: ANN401 - a module loaded by its place
        """What signs in for git outside the fence, where the command works in a folder (`_command_signs`)."""
        servers = self.start.get("signs")
        return beside("_command_signs").SignIn(self.start["home"], servers, self.start["git"]) if servers else None

    def _free(self) -> int:
        """Bytes free on the disk of what the command prints and writes."""
        disk = os.fstatvfs(self.out)
        return disk.f_bavail * disk.f_frsize

    def ended(self) -> bool:
        """Whether the command itself has ended."""
        if not self.over:
            pid, status = os.waitpid(self.child, os.WNOHANG)
            if pid:
                self.over, self.code = True, os.waitstatus_to_exitcode(status)
        return self.over

    def _over_a_limit(self) -> str:
        """Which limit it went over; empty when none."""
        if os.fstat(self.out).st_size > int(str(self.start["most"])):
            return "too-much"
        if self._free() < self.least:
            return "full"
        memory = int(str(self.start.get("memory") or 0))
        # The first look at the memory comes late: most commands have ended by then.
        if time.time() - self.began >= LOOK and 0 < memory < marks().memory(str(self.start["id"])):
            return "memory"
        return ""

    def wait(self) -> str:
        """Until it ends or has to; how it came to its end."""
        until = self.began + float(str(self.start["seconds"]))
        while not self.ended():
            if self.gone:
                return "restarted"
            if os.path.exists(os.path.join(self.folder, END)):  # noqa: PTH110, PTH118
                return "stopped"  # somebody took it for one that would never start
            if time.time() >= until:
                return "time"
            if over := self._over_a_limit():
                return over
            for process in self.news.next(max(0.0, min(LOOK, until - time.time()))):
                if not process:
                    return "stopped"
                self.gone = self.gone or process == self.service
        return "ended"

    def end(self) -> bool:
        """End it and all it started; whether nothing is left."""
        if not self.ended():
            with contextlib.suppress(ProcessLookupError, PermissionError):
                os.killpg(self.child, signal.SIGTERM)
            until = time.time() + ASKED
            while not self.ended() and time.time() < until:
                time.sleep(0.02)
        if not self.ended():  # it may not be in its fence yet, where the mark would find it
            with contextlib.suppress(ProcessLookupError, PermissionError):
                os.killpg(self.child, signal.SIGKILL)
        gone = bool(marks().end_inside(str(self.start["id"])))
        until = time.time() + ASKED
        while not self.ended() and time.time() < until:
            time.sleep(0.02)
        if self.signs is not None:
            self.signs.end()
        return gone


def beside(name: str) -> "Any":  # noqa: ANN401 - a module loaded by its place
    """One of the files next to this one, by its place: hz itself is not loaded here."""
    here = os.path.dirname(os.path.abspath(__file__))  # noqa: PTH100, PTH120
    if here not in sys.path:
        sys.path.insert(0, here)
    return __import__(name)


def marks() -> "Any":  # noqa: ANN401 - as above
    """What finds the programs of a command; only for one that takes a while or ends."""
    return beside("_command_mark")


def again(does: "object", path: str, _why: BaseException) -> None:
    """Remove what a command has locked against that."""
    with contextlib.suppress(OSError):
        for place in (os.path.dirname(path), path):  # noqa: PTH120
            if sys.platform == "darwin":
                os.chflags(place, 0, follow_symlinks=False)
        os.chmod(os.path.dirname(path), 0o700)  # noqa: PTH101, PTH120
        if os.path.isdir(path) and not os.path.islink(path):  # noqa: PTH112, PTH114
            os.chmod(path, 0o700)  # noqa: PTH101
            shutil.rmtree(path, ignore_errors=True)
        elif does is not os.rmdir:
            os.unlink(path)  # noqa: PTH108


def main(folder: str, out: int, heard: int) -> None:
    """Keep the command of `folder`; the pipe `heard` closes when its end is written down."""
    for each in (out, heard):
        os.set_inheritable(each, False)  # noqa: FBT003 - as Python names it
    kept = Kept(folder, out)
    how = kept.wait()
    gone = kept.end()
    said: dict[str, object] = {
        "how": how,
        "code": kept.code,
        "seconds": round(time.time() - kept.began, 2),
        "at": time.time(),
        "gone": gone,
    }
    write(folder, END, said)
    os.close(heard)
    if gone:  # else something could put a link in the way of what is tidied here, outside the fence
        shutil.rmtree(str(kept.start["home"]), onexc=again)
    after = kept.start.get("after")
    if after and os.path.exists(os.path.join(folder, LATER)):  # noqa: PTH110, PTH118
        os.chdir("/")
        os.execve(after[0], after, dict(os.environ))  # type: ignore[index, arg-type] # noqa: S606 - this interpreter and hz's own module


if __name__ == "__main__":
    main(sys.argv[1], int(sys.argv[2]), int(sys.argv[3]))

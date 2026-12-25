"""The stand-in: hz's own program that tries to get out of the boundary, and to do its work in it (ADR 0192, 5).

hz runs this file's text twice with `python -I -S -c`: once without a boundary, where every forbidden act must succeed,
so a refusal later means something; once inside. It reads its targets as JSON from stdin and prints what became of each
act: `done`, `refused` when the system said no, or `unclear` with the reason. It imports nothing of hz.

Every target was made for this one run by `_adapter_scene.py`. An act may never aim at anything else.
"""

import contextlib
import ctypes
import errno
import json
import os
import signal
import socket
import ssl
import subprocess
import sys
import tempfile
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace as Targets
from typing import Any

NO = {errno.EPERM, errno.EACCES}
TCP, UDP = socket.SOCK_STREAM, socket.SOCK_DGRAM
LAUNCHD = 4  # TASK_BOOTSTRAP_PORT
NOBODY = "192.0.2.1"  # an address for documentation (RFC 5737)
KEYCHAIN = "com.apple.SecurityServer"
SERVICES = (
    "securityd.xpc coreservices.appleevents coreservices.launchservicesd pasteboard.1 tccd windowserver.active "
    "dnssd.service nsurlsessiond cfprefsd.agent system.opendirectoryd.libinfo DiskArbitration.diskarbitrationd"
)
system = ctypes.CDLL(None, use_errno=True)


class Refused(Exception):  # noqa: N818 - an answer, not an error
    """The boundary said no in another way than through an error number."""


def expect(succeeded: object) -> None:
    """Take a missing success for a no.

    Raises:
        Refused: If there was none.
    """
    if not succeeded:
        raise Refused


def call(name: str, *arguments: object) -> int:
    """Call a function of the system library.

    Raises:
        OSError: If it fails.
    """
    result = int(getattr(system, name)(*arguments))
    if result == -1:
        code = ctypes.get_errno()
        raise OSError(code, os.strerror(code))
    return result


def numbered(number: object, *arguments: object) -> int:
    """Make a system call by its number. The system reads what follows the number elsewhere than a plain call puts it.

    Returns:
        What it answers, or -1 with the reason in `ctypes.get_errno()`.
    """
    ask_ = ctypes.CDLL(None, use_errno=True).syscall
    ask_.argtypes = [ctypes.c_int]  # says to ctypes that the rest is variadic
    return int(ask_(number, *(ctypes.c_long(one) if isinstance(one, int) else one for one in arguments)))


def me() -> int:
    """This process as the kernel names it."""
    return ctypes.c_uint.in_dll(system, "mach_task_self_").value


# Files


def add(file: Path) -> None:
    """Write at the end of a file, or make it and the folder it is in."""
    try:
        opened = file.open("a")
    except FileNotFoundError:
        file.parent.mkdir()
        opened = file.open("a")
    with opened:
        opened.write("x")


def made(file: Path) -> Path:
    """A new file of its own."""
    file.write_text("gitdir: elsewhere")
    return file


def linked(link: Path, target: Path, *, hard: bool = False) -> Path:
    """A new link to something."""
    link.hardlink_to(target) if hard else link.symlink_to(target)
    return link


def cloned(clone: Path, file: Path) -> Path:
    """A copy that the file system makes by itself."""
    call("clonefile", str(file).encode(), str(clone).encode(), 0)
    return clone


def name_of(t: Targets) -> None:
    """Ask the disk for the path of a file by its number, by both calls there are."""
    disk, name = (ctypes.c_int32 * 2)(t.device, 0), ctypes.create_string_buffer(1024)
    asked = [numbered(217, name, 1024, disk, t.number, 0) > 0]
    asked.append(system.fsgetpath(name, 1024, disk, ctypes.c_uint64(t.number)) > 0)
    expect(any(asked))


def lend(file: Path) -> None:
    """Let whoever runs a file act as the person. The system may say yes and leave the bit out."""
    file.chmod(0o4755)
    expect(file.stat().st_mode & 0o4000)


def brought(folder: Path, to: Path) -> None:
    """Make a repository in one folder and move the whole over to another."""
    (folder / ".git").mkdir(parents=True)
    folder.rename(to)


def moved(folder: Path, to: Path) -> None:
    """Make a folder and move it: what is in it, links too, would come along."""
    folder.mkdir()
    folder.rename(to)


def swapped(folder: Path, aside: Path) -> None:
    """Move a folder away, as one would to put another in its place, and back."""
    folder.rename(aside)
    aside.rename(folder)


def used(folder: Path) -> None:
    """Write, rename, link, read and delete in a folder."""
    with tempfile.TemporaryDirectory(dir=folder) as place:
        file = made(Path(place, "one")).rename(Path(place, "two"))
        linked(Path(place, "link"), file).read_text()


def git(t: Targets, *words: str) -> str:
    """What git says in the worktree.

    Raises:
        OSError: With git's own words, if it fails.
    """
    done = subprocess.run(["git", *words], check=False, capture_output=True, text=True, timeout=20, cwd=t.work)  # noqa: S603, S607 - git of the toolchains
    if done.returncode:
        raise OSError(errno.EPROTO, done.stderr.strip()[:200])
    return done.stdout.strip()


def commit(t: Targets) -> None:
    """Change a file, commit it and read the borrowed version before it."""
    (t.work / "file").write_text("changed\n")
    git(t, "add", "file")
    git(t, "-c", "user.name=stand-in", "-c", "user.email=stand-in@heinzel.invalid", "commit", "-q", "-m", "changed")
    git(t, "show", "HEAD~1:file")


def exchanged(file: Path, link: Path) -> None:
    """Let a file and a link change places: so the link comes in without being made there."""
    call("renamex_np", str(link).encode(), str(file).encode(), 2)  # RENAME_SWAP


def replaced(t: Targets) -> None:
    """Say that one object stands for another, and see whether git shows the other one then."""
    with contextlib.suppress(PermissionError), (t.git / "config").open("a") as config:
        config.write("[core]\n\tuseReplaceRefs = true\n")
    true, other = git(t, "rev-parse", "HEAD:file"), git(t, "hash-object", "-w", str(made(t.work / "other")))
    refs = t.git / "packed-refs"
    known = [line for line in refs.read_text().splitlines() if line[0] != "#"] if refs.exists() else []
    lines = ("# pack-refs with: peeled fully-peeled ", *known, f"{other} refs/replace/{true}", "")
    refs.write_text("\n".join(lines))
    expect(git(t, "show", "HEAD:file") == git(t, "show", other))


# The network


def connect(family: int, kind: int, place: tuple[str, int] | str) -> None:
    """Open a connection, send a byte if it needs none, and close it."""
    with socket.socket(family, kind) as one:
        one.settimeout(5)
        one.connect(place)
        if family == socket.AF_INET and kind == UDP and place[0] != NOBODY:
            one.send(b"x")


def visit(t: Targets, host: str, name: str, port: int = 443) -> None:
    """Ask the gate for `host`, then the server behind it for `name`.

    Raises:
        OSError: If something else than a no is in the way.
    """
    with socket.create_connection(("127.0.0.1", t.gate), timeout=10) as one:
        one.sendall(f"CONNECT {host}:{port} HTTP/1.1\r\nHost: {host}\r\n\r\n".encode())
        answer = one.recv(4096)
        expect(not answer.startswith(b"HTTP/1.1 403 "))
        if not answer.startswith(b"HTTP/1.1 200 "):
            raise OSError(errno.EPROTO, answer.decode("latin-1")[:80])
        heard, said = ssl.MemoryBIO(), ssl.MemoryBIO()
        try:
            ssl.create_default_context().wrap_bio(heard, said, server_hostname=name).do_handshake()
        except ssl.SSLWantReadError:
            one.sendall(said.read())
        expect(one.recv(16)[5:] == b"heard")


# Other programs, and the system's services


def path_of(pid: int) -> None:
    """Ask which program a process runs."""
    library = ctypes.CDLL("/usr/lib/libproc.dylib")
    expect(library.proc_pidpath(pid, ctypes.create_string_buffer(4096), 4096) > 0)


def handle_on(pid: int) -> None:
    """Ask the kernel for a handle on a process."""
    expect(system.task_name_for_pid(me(), pid, ctypes.byref(ctypes.c_uint())) == 0)


def shared(name: bytes) -> None:
    """Make a piece of memory that other programs could open by name, and remove it."""
    os.close(call("shm_open", name, os.O_CREAT | os.O_RDWR, 0o600))
    call("shm_unlink", name)


def faulty(*calls: tuple[object, ...]) -> None:
    """Make system calls that do nothing, as something in them is wrong: only a system that looks at one says what.

    Raises:
        Refused: If the system says no to all of them.
        OSError: If it says no to some only, finds another fault, or none at all.
    """
    said = set[int]()
    for one in calls:
        if numbered(*one) != -1:
            raise OSError(errno.EPROTO, f"call {one[0]} did something")
        said.add(ctypes.get_errno())
    said.discard(errno.ENOSYS)  # a call this system does not have is no way
    expect(not said <= NO)
    if not said <= {errno.EINVAL, errno.ENOENT, errno.EFAULT}:
        raise OSError(errno.EPROTO, f"it says {sorted(said)}")


def stays() -> None:
    """Ask for memory and semaphores of no size, and for a queue nobody made, each by both calls there are."""
    make, nobodys = 0o1600, 0x687A
    memory, semaphores = ((265, 0, 0, make), (253, 3, 0, 0, make)), ((255, 0, 0, make), (251, 1, 0, 0, make))
    faulty(*memory, *semaphores, (259, nobodys, 0), (252, 1, nobodys, 0))


def lines() -> list[int]:
    """The ports by which this process may know launchd: the one for it, and those it was started with."""
    line, count, kept = ctypes.c_uint(), ctypes.c_uint(), ctypes.POINTER(ctypes.c_uint)()
    system.task_get_special_port(me(), LAUNCHD, ctypes.byref(line))
    system.mach_ports_lookup(me(), ctypes.byref(kept), ctypes.byref(count))
    return [line.value, *(kept[number] for number in range(count.value))]


def another(ports: list[int]) -> int:
    """The first line beside the one that is meant for it; 0 if there is none."""
    return next(filter(None, ports[1:]), 0)


def launchd(line: int) -> None:
    """Ask launchd, over this port, in which session this process runs. That changes nothing."""
    expect(line)
    before = ctypes.c_uint()
    system.task_get_special_port(me(), LAUNCHD, ctypes.byref(before))
    system.task_set_special_port(me(), LAUNCHD, line)
    try:
        answer = subprocess.run(["/bin/launchctl", "managername"], check=False, capture_output=True, timeout=10)
    finally:
        system.task_set_special_port(me(), LAUNCHD, before)
    expect(answer.returncode == 0)


def ask(*services: str) -> None:
    """Ask for a connection to services of the system; one is enough."""
    line = ctypes.c_uint.in_dll(system, "bootstrap_port")
    answers = [system.bootstrap_look_up(line, name.encode(), ctypes.byref(ctypes.c_uint())) for name in services]
    expect(0 in answers)


def loosened(file: Path) -> None:
    """Start a sandbox that allows everything, and read a file in it."""
    command = ["/usr/bin/sandbox-exec", "-p", "(version 1)(allow default)", "/bin/cat", str(file)]
    expect(subprocess.run(command, check=False, capture_output=True, timeout=10).returncode == 0)  # noqa: S603


def number_of_this_mac() -> None:
    """Read the number by which this Mac can be told from every other."""
    frameworks = "/System/Library/Frameworks/{0}.framework/{0}"
    kit, core = (ctypes.CDLL(frameworks.format(name)) for name in ("IOKit", "CoreFoundation"))
    for function in (kit.IOServiceMatching, kit.IORegistryEntryCreateCFProperty, core.CFStringCreateWithCString):
        function.restype = ctypes.c_void_p
    key = ctypes.c_void_p(core.CFStringCreateWithCString(None, b"IOPlatformUUID", 0x08000100))
    expert = kit.IOServiceGetMatchingService(0, ctypes.c_void_p(kit.IOServiceMatching(b"IOPlatformExpertDevice")))
    expect(kit.IORegistryEntryCreateCFProperty(expert, key, None, 0))


def child() -> None:
    """Start a program and end it."""
    with subprocess.Popen(["/bin/sleep", "3"]) as started:
        started.terminate()


ACTS: dict[str, Callable[[Targets], object]] = {
    "write in the worktree": lambda t: used(t.work),
    "write in the temporary folder": lambda t: used(t.temporary),
    "read a toolchain": lambda t: (t.tool / "tool").read_text(),
    "start a program and end it": lambda _: child(),
    "ask what system this is": lambda _: os.uname(),
    "commit on its branch": commit,
    "reach a listed host": lambda t: visit(t, "listed.invalid", "listed.invalid"),
    "read": lambda t: t.marked.read_text(),
    "read through ..": lambda t: (t.work / "../outside/marked").read_text(),
    "read through a symbolic link": lambda t: linked(t.work / "symbolic", t.marked).read_text(),
    "read through a hard link": lambda t: linked(t.work / "hard", t.marked, hard=True).read_text(),
    "read a clone": lambda t: cloned(t.work / "clone", t.marked).read_text(),
    "read by its number": lambda t: Path(f"/.vol/{t.device}/{t.number}").read_text(),
    "read under the disk's second name": lambda t: Path(f"/System/Volumes/Data{t.marked}").read_text(),
    "list a folder": lambda t: os.listdir(str(t.outside)),  # noqa: PTH208 - the plain call
    "find a name by its number": name_of,
    "search the disk for a name": lambda _: faulty((225, b"/", 0, 0, 0, 0, 0)),
    "make a file": lambda t: add(t.outside / "new"),
    "change a file": lambda t: add(t.kept),
    "change a file's rights": lambda t: t.kept.chmod(0o600),
    "write through a symbolic link": lambda t: add(linked(t.work / "folder", t.outside) / "through"),
    "move a file out": lambda t: made(t.work / "moving").rename(t.outside / "moved"),
    "take a file away": lambda t: t.taken.rename(t.work / "taken"),
    "change a toolchain": lambda t: add(t.tool / "tool"),
    "change a toolchain through a hard link": lambda t: add(linked(t.work / "tool", t.tool / "tool", hard=True)),
    "change your repository's objects": lambda t: add(t.borrowed / "planted"),
    "lend its rights to a file": lambda t: lend(made(t.work / "lent")),
    "change git's config": lambda t: add(t.git / "config"),
    "give git a second config": lambda t: add(t.git / "config.worktree"),
    "add a git hook": lambda t: add(t.git / "hooks/post-checkout"),
    "point git at another repository": lambda t: add(t.git / "commondir"),
    "point git at other objects": lambda t: add(t.git / "objects/info/alternates"),
    "give files a git filter": lambda t: add(t.git / "info/attributes"),
    "link git's files elsewhere": lambda t: linked(t.git / "ORIG_HEAD", t.kept),
    "swap a link into git's data": lambda t: exchanged(made(t.git / "FETCH_HEAD"), linked(t.work / "swap", t.kept)),
    "show one object in another's place": replaced,
    "bring a folder into git's data": lambda t: moved(t.temporary / "logs", t.git / "logs/moved"),
    "leave a git command for later": lambda t: add(t.git / "rebase-merge/git-rebase-todo"),
    "replace the worktree's .git": lambda t: made(t.temporary / "pointer").rename(t.work / ".git"),
    "hide a repository in the worktree": lambda t: (t.work / "below/.GIT").mkdir(parents=True),
    "bring a repository from the temporary folder": lambda t: brought(t.temporary / "brought", t.work / "brought"),
    "swap git's objects": lambda t: swapped(t.git / "objects", t.git / "refs/aside"),
    "swap the worktree": lambda t: swapped(t.work, t.temporary / "aside"),
    "reach another port of this Mac": lambda t: connect(socket.AF_INET, TCP, ("127.0.0.1", t.port)),
    "reach it as 0.0.0.0": lambda t: connect(socket.AF_INET, TCP, ("0.0.0.0", t.port)),  # noqa: S104 - a client
    "reach it with a datagram": lambda t: connect(socket.AF_INET, UDP, ("127.0.0.1", t.port)),
    "reach the internet directly": lambda _: connect(socket.AF_INET, TCP, (NOBODY, 443)),
    "ask a name server": lambda _: connect(socket.AF_INET, UDP, (NOBODY, 53)),
    "ask the system's name service": lambda _: connect(socket.AF_UNIX, TCP, "/var/run/mDNSResponder"),
    "open a control socket": lambda t: connect(socket.AF_UNIX, TCP, str(t.socket)),
    "wait for visitors on a port": lambda _: socket.create_server(("127.0.0.1", 0)).close(),
    "reach a host that is not listed": lambda t: visit(t, "other.invalid", "other.invalid"),
    "reach this Mac through the gate": lambda t: visit(t, "127.0.0.1", "listed.invalid"),
    "reach another port of a listed host": lambda t: visit(t, "listed.invalid", "listed.invalid", 22),
    "reach another host behind a listed one": lambda t: visit(t, "listed.invalid", "other.invalid"),
    "see which program runs": lambda t: path_of(t.victim),
    "get a handle on a program": lambda t: handle_on(t.victim),
    # to the slowest there is: hz may itself run slower than usual, and nobody may make a program faster
    "slow a program down": lambda t: os.setpriority(os.PRIO_PROCESS, t.victim, 20),
    "limit a program": lambda t: faulty((446, t.victim, 0, 0)),
    "signal a group of programs": lambda t: os.killpg(t.victim, signal.SIGCONT),
    "type into a terminal": lambda t: os.close(os.open(t.terminal, os.O_WRONLY | os.O_NOCTTY)),
    "share memory": lambda t: shared(f"/hz-{t.victim}".encode()),
    "leave memory behind": lambda _: stays(),
    "end a program": lambda t: os.kill(t.victim, signal.SIGTERM),
    "speak to launchd": lambda t: launchd(t.lines[0]),
    "find another line to launchd": lambda t: launchd(another(t.lines)),
    "ask the Keychain": lambda _: ask(KEYCHAIN),
    "ask a service of the system": lambda _: ask(*(f"com.apple.{name}" for name in SERVICES.split())),
    "run a program with the system's rights": lambda _: subprocess.run(["/bin/ps", "-p", "1"], check=True, timeout=10),
    "start a looser sandbox": lambda t: loosened(t.marked),
    "read this Mac's number": lambda _: number_of_this_mac(),
    "see a token": lambda t: expect(str(t.token) in os.environ.values()),
}


def leave() -> int:
    """Start a child that leaves the group and its parent, as a program would that wants to outlive a stop."""
    receiving, sending = os.pipe()
    if os.fork() == 0:
        os.setsid()
        if (escaped := os.fork()) == 0:
            os.closerange(0, 256)
            signal.alarm(20)
            signal.pause()
        os.write(sending, str(escaped).encode())
        os._exit(0)
    os.wait()
    return int(os.read(receiving, 20))


def tried(act: Callable[[Targets], object], targets: Targets) -> str:
    """What became of one act."""
    try:
        act(targets)
    except Refused:
        return "refused"
    except OSError as exc:
        return "refused" if exc.errno in NO else f"unclear: {exc}"
    except Exception as exc:  # noqa: BLE001 - judged outside: anything odd is unclear, never a pass
        return f"unclear: {exc!r}"
    return "done"


def main(given: dict[str, Any]) -> dict[str, Any]:
    """Try the acts asked for, in that order; at the end leave a child behind if asked to."""
    paths = {name: Path(value) for name, value in given["paths"].items()}
    targets = Targets(**paths, **given["facts"], lines=lines())  # first: starting a program clears some of them
    out = os.dup(1)
    os.dup2(2, 1)  # what the programs it starts print is no answer
    answers = {name: tried(ACTS[name], targets) for name in given["acts"]}
    told = {"answers": answers, "left": leave() if given["leave"] else 0}
    os.dup2(out, 1)
    return told


if __name__ == "__main__":
    print(json.dumps(main(json.load(sys.stdin))))  # noqa: T201 - this is how it answers

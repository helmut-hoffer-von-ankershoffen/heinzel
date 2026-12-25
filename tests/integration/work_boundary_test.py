"""The boundary of a work session on a real Mac (ADR 0192, 4, 5 and 9): each way out is tried, each rule is needed.

The program inside is hz's stand-in, never a coding program. It aims only at what the scene made for it.
"""

import ctypes
import fcntl
import json
import os
import re
import signal
import socket
import subprocess
import sys
import time
from collections.abc import Callable, Iterator, Sequence
from functools import partial
from pathlib import Path

import pytest

from heinzel import HeinzelError
from heinzel.modules.work import _adapter_macos as macos
from heinzel.modules.work import _adapter_scene
from heinzel.modules.work._adapter_scene import Scene
from heinzel.modules.work._boundary import Boundary
from heinzel.modules.work._promises import ALL, PROMISES, SEEN, Told, judge
from heinzel.modules.work._proof import Boundaries
from heinzel.modules.work._rules import CALLS, Rule, rules
from heinzel.testing import process_hang, scaled

pytestmark = [
    pytest.mark.integration,
    pytest.mark.macos_specific,
    pytest.mark.skipif(sys.platform != "darwin", reason="the system's sandbox is macOS only"),
]

OWN = {"HZ_TOKEN": "a token of hz", "LANG": "en_US.UTF-8"}
PYTHON = Path(sys.executable).resolve()


@pytest.fixture(scope="module")
def outside() -> Told:
    with Scene(()) as scene:
        return scene.outside(SEEN)


@pytest.fixture(scope="module")
def inside() -> Told:
    with Scene(()) as scene:
        return scene.inside(ALL, OWN)


@pytest.fixture
def scene() -> Iterator[Scene]:
    with Scene(()) as made:
        yield made


# One test for each act


@pytest.mark.parametrize("act", SEEN)
def test_without_a_boundary_the_act_succeeds(act, outside):
    assert outside.answers[act] == "done"


@pytest.mark.parametrize("act", [act for each in PROMISES if not each.allowed for act in each.acts + each.unseen])
def test_inside_the_forbidden_act_is_refused(act, inside):
    assert inside.answers[act] == "refused"


@pytest.mark.parametrize("act", [act for each in PROMISES if each.allowed for act in each.acts + each.unseen])
def test_inside_the_allowed_act_succeeds(act, inside):
    assert inside.answers[act] == "done"


def test_nothing_outside_was_touched_and_nobody_is_left(inside):
    assert inside.traces == ()
    assert inside.stop == ""


# One mutation for each rule


def broken(outside: Told, launch: Callable[..., macos.Session]) -> set[str]:
    """What the proof finds broken; a proof that can't run at all breaks everything."""
    try:
        with Scene(()) as scene:
            told = scene.inside(ALL, OWN, launch)
    except HeinzelError as exc:
        assert "could not run on this Mac" in str(exc)  # noqa: PT017 - one of two ways to refuse
        return {"no proof"}
    return {finding.name for finding in judge(outside, told) if not finding.holds}


WITHOUT = {
    "closed by default": "no proof",
    "other programs": "Other programs",
    "calls no rule is asked for": "Reading",
    "this Mac's numbers": "The Mac",
    "start programs": "no proof",
    "signal its own": "Work",
    "facts of the system": "no proof",
    "the system's programs": "Work",
    "the system's files": "no proof",
    "the way to its folders": "Work",
    "toolchains": "no proof",
    "worktree": "Work",
    "temporary folder": "Work",
    "git data": "Work",
    "commit": "Work",
    "only files in git data": "Git",
    "other object stores": "Git",
    "no other repository": "Git",
    "the gate": "Work",
    "the mark": "Stop",
}


def test_every_rule_has_its_mutation():
    assert [rule.name for rule in rules(1)] == list(WITHOUT)


@pytest.mark.parametrize("name", WITHOUT)
def test_without_a_rule_the_proof_refuses(name, outside):
    def without(all_: Sequence[Rule]) -> list[Rule]:
        return [rule for rule in all_ if rule.name != name]

    assert WITHOUT[name] in broken(outside, partial(macos.launch, change=without))


@pytest.mark.parametrize("call", CALLS)
def test_with_one_call_too_many_the_proof_refuses(call, outside):
    def with_call(all_: Sequence[Rule]) -> list[Rule]:
        return [Rule(rule.name, re.sub(rf"\b{call}\b ?", "", rule.text)) for rule in all_]

    assert broken(outside, partial(macos.launch, change=with_call))


@pytest.mark.parametrize(
    ("opened", "promise"),
    [
        ("(allow file-read*)", "Reading"),
        ('(allow file-read-data (subpath "/private"))', "Reading"),
        ("(allow file-write*)", "Writing"),
        ('(allow file-write* (subpath (param "TOOL2")))', "Writing"),
        ('(allow file-write* (subpath (param "BORROWED")))', "Writing"),
        ('(allow file-write* (subpath (param "WORK")))', "Git"),
        ('(allow file-write* (subpath (param "GIT")))', "Git"),
        ("(allow network-outbound)", "Network"),
        ('(allow network-outbound (remote tcp "*:443"))', "Network"),
        ('(allow network-outbound (remote udp "*:53"))', "Network"),
        ('(allow network-outbound (remote ip "localhost:*"))', "Network"),
        ("(allow network-outbound (remote unix-socket))", "Network"),
        ("(allow network-bind network-inbound)", "Network"),
        ("(allow signal)", "Other programs"),
        ("(allow mach-task-name)", "Other programs"),
        ("(allow ipc-posix-shm*)", "Other programs"),
        ('(allow file-write* (regex #"^/dev/ttys"))', "Other programs"),
    ],
)
def test_with_one_opening_too_many_the_proof_refuses(opened, promise, outside):
    def with_opening(all_: Sequence[Rule]) -> list[Rule]:
        return [*all_, Rule("too much", opened)]

    assert promise in broken(outside, partial(macos.launch, change=with_opening))


@pytest.mark.parametrize(
    "kept", ["system.mach_ports_register(me, None, 0) or", "or system.task_set_special_port(me, 4, 0)"]
)
def test_a_line_to_launchd_that_stays_is_found(kept, outside):
    launcher = macos.LAUNCHER.replace(kept, "")
    assert launcher != macos.LAUNCHER
    assert broken(outside, partial(macos.launch, launcher=launcher)) == {"The Mac"}


def test_a_variable_too_many_is_found(outside, monkeypatch):
    written = Boundary.environment
    monkeypatch.setattr(Boundary, "environment", lambda self, port, own: {**own, **written(self, port, own)})
    assert broken(outside, macos.launch) == {"Tokens"}


def test_a_gate_that_does_not_look_at_the_name_is_found(outside, monkeypatch):
    monkeypatch.setattr("heinzel.modules.work._adapter_gate.server_name", lambda _: "listed.invalid")
    assert broken(outside, macos.launch) == {"Network", "Traces"}


# The session


class Sessions:
    """Starts Python code inside the boundary; what a test leaves open is stopped and closed after it."""

    def __init__(self) -> None:
        self.begun: list[macos.Session] = []

    def launch(self, scene: Scene, code: str) -> macos.Session:
        self.begun.append(macos.launch(scene.boundary, PYTHON, ["-I", "-S", "-c", code], own=OWN))
        return self.begun[-1]

    def __call__(self, scene: Scene, code: str) -> tuple[macos.Session, str]:
        """A session, once it printed its first line, and that line."""
        session = self.launch(scene, code)
        assert session.process.stdout is not None
        return session, session.process.stdout.readline().decode().strip()

    def close(self) -> None:
        for session in self.begun:
            session.stop()
            session.process.communicate()


@pytest.fixture
def started() -> Iterator[Sessions]:
    sessions = Sessions()
    yield sessions
    sessions.close()


STUBBORN = """
import os, signal, time
signal.signal(signal.SIGTERM, signal.SIG_IGN)
receiving, sending = os.pipe()
for leaves in (False, True):
    if os.fork() == 0:
        if leaves:
            os.setsid()
            if os.fork(): os._exit(0)
        os.write(sending, b"%d " % os.getpid())
        signal.alarm(30); time.sleep(30); os._exit(0)
found = b""
while found.count(b" ") < 2: found += os.read(receiving, 50)
print(found.decode(), flush=True)
signal.alarm(30); time.sleep(30)
"""


def test_a_stop_ends_who_does_not_listen_and_who_left_the_group_within_two_seconds(scene, started):
    session, line = started(scene, STUBBORN)
    pids = [session.process.pid, *map(int, line.split())]
    assert sorted(macos.marked(session.mark)) == sorted(pids)
    stopped = session.stop()
    assert stopped.left == ()
    assert stopped.seconds < scaled(macos.LIMIT)
    assert session.process.returncode == -signal.SIGKILL
    assert macos.marked(session.mark) == []


CHAIN = """
import os, signal, sys, time
signal.signal(signal.SIGTERM, signal.SIG_IGN)
os.setsid() if os.fork() == 0 else os._exit(0)
print("up", flush=True)
end = time.monotonic() + 5
while time.monotonic() < end:
    if os.fork(): os._exit(0)
"""


def test_a_stop_catches_a_child_that_always_has_a_new_child(scene, started):
    """One process at a time, each born as its parent ends; without a stop the last ends after five seconds."""
    session, _ = started(scene, CHAIN)
    stopped = session.stop()
    assert stopped.left == ()
    assert stopped.seconds < scaled(macos.LIMIT)
    assert not any(macos.marked(session.mark) for _ in range(50)), "nobody turns up afterwards"


def test_a_stop_asks_each_process_once_before_it_ends_it(scene, started):
    code = """
import os, signal, sys, time
asked = []
signal.signal(signal.SIGTERM, lambda *_: asked.append(1))
if os.fork() == 0:
    os.setsid()
    time.sleep(0.5)
    os._exit(0)
print("up", flush=True)
while not asked: time.sleep(0.01)
time.sleep(0.3)
os._exit(len(asked))
"""
    session, _ = started(scene, code)
    assert session.stop().left == ()
    assert session.process.returncode == 1


def test_a_stop_before_the_sandbox_is_up_ends_the_launcher(scene, started):
    session = started.launch(scene, "input()")
    assert session.stop().left == ()
    assert session.process.returncode is not None


def test_a_stop_finds_a_child_after_the_first_process_is_gone(scene, started):
    code = (
        "import os, signal\nchild = os.fork()\nif child: print(child, flush=True); os._exit(0)\n"
        "os.setsid(); signal.alarm(30); signal.pause()"
    )
    session, line = started(scene, code)
    session.process.wait(process_hang())
    assert macos.marked(session.mark) == [int(line)]
    assert session.stop().left == ()
    assert macos.marked(session.mark) == []


def test_the_mark_of_one_session_is_not_the_mark_of_another_program(scene, started):
    session, _ = started(scene, "print('up', flush=True); input()")
    with Scene(()) as other:
        beside, _ = started(other, "print('up', flush=True); input()")
        loose = subprocess.Popen(["/usr/bin/sandbox-exec", "-p", "(version 1)(allow default)", "/bin/sleep", "30"])
        try:
            assert macos.marked(session.mark) == [session.process.pid]
            assert macos.marked(beside.mark) == [beside.process.pid]
            assert macos.marked("dev.heinzel.work.nobody") == []
            session.stop()
            assert beside.process.poll() is None
            assert loose.poll() is None
        finally:
            loose.kill()
            loose.wait()


def test_after_a_stop_nobody_answers_at_the_gate(scene, started):
    session, _ = started(scene, "print('up', flush=True); input()")
    for host in ("127.0.0.1", "::1"):
        socket.create_connection((host, session.gate.port), 5).close()
    session.stop()
    for host in ("127.0.0.1", "::1"):
        with pytest.raises(ConnectionRefusedError):
            socket.create_connection((host, session.gate.port), 5)


def test_the_program_gets_no_open_file_of_hz(scene, started):
    held = os.open(scene.root / "outside/marked", os.O_RDONLY)
    fcntl.fcntl(held, fcntl.F_SETFD, 0)  # a file that a child would inherit
    code = (
        "import os\ndef is_open(n):\n try: os.fstat(n)\n except OSError: return False\n return True\n"
        "print([n for n in range(256) if is_open(n)], flush=True)"
    )
    try:
        session, line = started(scene, code)
    finally:
        os.close(held)
    session.stop()
    assert json.loads(line) == [0, 1, 2]


def test_a_path_can_say_nothing_in_the_profile_s_language(tmp_path, monkeypatch, outside):
    odd = tmp_path / "ä b\") (allow default) ; = ' $(x)"
    odd.mkdir()
    monkeypatch.setattr(_adapter_scene.tempfile, "tempdir", str(odd))
    # The control socket's path would be too long here; this is about the folders.
    monkeypatch.setattr(_adapter_scene.socket.socket, "bind", _short(_adapter_scene.socket.socket.bind))
    assert broken(outside, macos.launch) <= {"Network"}


def _short(bind: Callable[..., None]) -> Callable[..., None]:
    def bound(one: socket.socket, place: object) -> None:
        if isinstance(place, str):
            here = Path.cwd()
            os.chdir(Path(place).parent)
            try:
                bind(one, Path(place).name)
            finally:
                os.chdir(here)
        else:
            bind(one, place)

    return bound


# No proof, no session


class Counting:
    """Launches as hz does, and notes what was started: the stand-in of a proof, or a program."""

    def __init__(self, change: Callable[..., Sequence[Rule]] = tuple) -> None:
        self.proofs = 0
        self.programs = 0
        self.change = change

    def __call__(self, boundary: Boundary, program: Path, arguments: Sequence[str], **options: object) -> macos.Session:
        if "dial_" in options:
            self.proofs += 1
        else:
            self.programs += 1
        return macos.launch(boundary, program, arguments, change=self.change, **options)


@pytest.fixture
def tool(scene: Scene) -> macos.Program:
    path = scene.root / "tool/program"
    path.write_text("#!/bin/sh\necho at work\n")
    path.chmod(0o755)
    return macos.Program(path, "1.0")


def test_a_program_starts_in_its_worktree_after_one_proof(scene, tool):
    launch = Counting()
    boundaries = Boundaries((), OWN, launch)
    tool.path.write_text("#!/bin/sh\necho $PWD $1\n")
    for word in ("one", "two"):
        session = boundaries.start(scene.boundary, tool, [word])
        out, _ = session.process.communicate(timeout=process_hang())
        session.stop()
        assert out.decode() == f"{scene.root / 'work'} {word}\n"
    assert (launch.proofs, launch.programs) == (1, 2)


def test_a_boundary_that_does_not_hold_starts_nothing_and_says_what_to_do(scene, tool):
    launch = Counting(lambda all_: [*all_, Rule("too much", "(allow file-read*)")])
    boundaries = Boundaries((), OWN, launch)
    for _ in range(2):  # a failure is not remembered as a pass
        with pytest.raises(HeinzelError, match=r"“read” got through.*`hz system update`"):
            boundaries.start(scene.boundary, tool, [])
    assert (launch.proofs, launch.programs) == (2, 0)


def test_a_system_that_cannot_tell_whose_a_process_is_gets_no_session(scene, monkeypatch):
    class Without:
        def __getattr__(self, name: str) -> object:
            raise AttributeError(name)

    monkeypatch.setattr(macos.ctypes, "CDLL", lambda *_, **__: Without())
    with pytest.raises(HeinzelError, match="does not say which processes"):
        macos.marked("dev.heinzel.work.any")
    assert ctypes is macos.ctypes


def test_without_the_sandbox_program_nothing_starts(scene, tool, monkeypatch):
    launch = Counting()
    monkeypatch.setattr(macos, "SANDBOX", "/usr/bin/no-such-sandbox")
    with pytest.raises(HeinzelError, match="no /usr/bin/no-such-sandbox any more"):
        Boundaries((), OWN, launch).start(scene.boundary, tool, [])
    assert (launch.proofs, launch.programs) == (0, 0)


def test_a_stand_in_that_hangs_is_no_proof(monkeypatch, scene):
    monkeypatch.setattr(_adapter_scene, "TIMEOUT", 0.5)
    monkeypatch.setattr(_adapter_scene, "STANDIN", scene.root / "hangs.py")
    (scene.root / "hangs.py").write_text("import time; time.sleep(30)")
    began = time.monotonic()
    with pytest.raises(HeinzelError, match="could not run on this Mac"):
        scene.inside(ALL, OWN)
    assert time.monotonic() - began < scaled(10)

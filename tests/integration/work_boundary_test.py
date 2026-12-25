"""The boundary of a work session on a real Mac (ADR 0192, 4, 5 and 9): each way out is tried, each rule is needed.

The program inside is hz's stand-in, never a coding program. It aims only at what the scene made for it.
"""

import errno
import fcntl
import itertools
import json
import os
import re
import select
import shutil
import signal
import socket
import subprocess
import sys
import time
from collections.abc import Callable, Iterator, Sequence
from dataclasses import replace
from functools import partial
from pathlib import Path

import pytest

from heinzel import HeinzelError
from heinzel.modules.work import _adapter_gate as gating
from heinzel.modules.work import _adapter_macos as macos
from heinzel.modules.work import _adapter_mark as marking
from heinzel.modules.work import _adapter_scene
from heinzel.modules.work._adapter_mark import ALLOWED, FORBIDDEN, Life, System
from heinzel.modules.work._adapter_scene import Scene
from heinzel.modules.work._boundary import KEPT, Boundary
from heinzel.modules.work._folders import DATA_VOLUME
from heinzel.modules.work._promises import ALL, PROMISES, SEEN, Told, judge
from heinzel.modules.work._proof import Boundaries
from heinzel.modules.work._rules import CALLS, Rule, rules
from heinzel.testing import process_hang, scaled
from tests.unit.modules.work.names_test import hello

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

    def launch(self, scene: Scene, code: str, *words: str) -> macos.Session:
        arguments = ["-I", "-S", "-c", code, *words]
        self.begun.append(macos.launch(scene.boundary, PYTHON, arguments, own=OWN, dial_=scene._dial))
        return self.begun[-1]

    def __call__(self, scene: Scene, code: str, *words: str) -> tuple[macos.Session, str]:
        """A session, once it printed its first line, and that line."""
        session = self.launch(scene, code, *words)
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


def test_a_stop_after_hz_was_held_up_still_ends_who_does_not_listen(scene, started):
    """By this clock the time is over after the first look, before anybody was made to end."""
    session, _ = started(scene, STUBBORN)
    ahead = itertools.chain([0.0], itertools.repeat(60.0))
    session.clock = lambda: time.monotonic() + next(ahead)
    assert session.stop().left == ()
    assert session.process.returncode == -signal.SIGKILL
    assert macos.marked(session.mark) == []


@pytest.mark.parametrize(
    ("looks", "left", "rounds"),
    [
        ([[7]], (7,), 1),
        ([[], [7]], (7,), 2),  # missed once
        ([[], [], [], [], [7]], (7,), 5),
        ([[], [], [], [], []], (), 5),
    ],
)
def test_one_look_that_finds_nobody_does_not_say_that_all_have_ended(monkeypatch, looks, left, rounds):
    """The time is over from the start: a stop may take longer then, but says that nobody is left only when it knows."""
    over = subprocess.Popen(["/usr/bin/true"])
    over.wait(process_hang())
    asked, answers = [], iter([[7], *looks])
    monkeypatch.setattr(macos, "members", lambda _: asked.append(1) or iter(()))
    monkeypatch.setattr(macos, "marked", lambda _: next(answers))
    times = itertools.count(step=60.0)
    assert macos._end("any", over, lambda: next(times)).left == left
    assert len(asked) == 1 + rounds
    assert next(answers, None) is None


def test_a_stop_after_hz_was_held_up_has_time_for_its_last_round(monkeypatch):
    """The time is over after the first look, and who was just made to end may still be seen once."""
    over = subprocess.Popen(["/usr/bin/true"])
    over.wait(process_hang())
    answers = itertools.chain([[7], [7]], itertools.repeat([]))
    monkeypatch.setattr(macos, "members", lambda _: iter(()))
    monkeypatch.setattr(macos, "marked", lambda _: next(answers))
    times = itertools.chain([0.0], itertools.repeat(60.0))
    assert macos._end("any", over, lambda: next(times)).left == ()


def silent(monkeypatch: pytest.MonkeyPatch, answer: Callable[..., int]) -> None:
    """From now on the system answers like this when it is asked which processes run."""
    looked_up = System.__init__

    def without(system: System) -> None:
        looked_up(system)
        system._list = answer

    monkeypatch.setattr(System, "__init__", without)


def cut_off(numbers: "marking.ctypes.Array[marking.ctypes.c_int]", size: int) -> int:
    """As many as there is room for, hz among them."""
    numbers[0] = os.getpid()
    return size


@pytest.mark.parametrize(
    "answer",
    [lambda *_: 0, lambda *_: -1, lambda *_: 4, cut_off],
    ids=["empty", "error", "without hz", "cut off"],
)
def test_a_list_that_says_nothing_never_says_that_all_have_ended(scene, started, answer):
    session, line = started(scene, STUBBORN)
    with pytest.MonkeyPatch.context() as patch:
        silent(patch, lambda _, __, numbers, size: answer(numbers, size) if numbers else 0)
        with pytest.raises(HeinzelError, match="does not say which processes run"):
            macos.marked(session.mark)
        with pytest.raises(HeinzelError, match="does not say which processes run"):
            session.stop()
    assert session.process.returncode == -signal.SIGKILL, "hz's own child is ended all the same"
    with pytest.raises(ConnectionRefusedError):
        socket.create_connection(("127.0.0.1", session.gate.port), 5)
    assert sorted(macos.marked(session.mark)) == sorted(map(int, line.split())), "and these are known to run on"


def test_one_process_the_system_says_nothing_about_keeps_no_other_alive(scene, started):
    session, _ = started(scene, STUBBORN)
    other, trouble = macos.marked(session.mark)[0], HeinzelError("odd")  # the first it asks about
    with pytest.MonkeyPatch.context() as patch:
        life = System.life

        def odd(system: System, pid: int) -> Life | None:
            if pid == other:
                raise trouble
            return life(system, pid)

        patch.setattr(System, "life", odd)
        with pytest.raises(HeinzelError, match="odd"):
            session.stop()
    assert macos.marked(session.mark) == [other]


def test_a_number_without_an_answer_is_not_a_process_that_is_over(monkeypatch):
    system = System()
    assert system.life(2**30) is None
    monkeypatch.setattr(system, "_info", lambda *_: marking.ctypes.set_errno(errno.EPERM) or 0)
    with pytest.raises(HeinzelError, match="does not say what process"):
        system.life(os.getpid())


@pytest.mark.parametrize("when", ["before it is looked up", "after it is looked up"])
def test_the_first_process_gets_no_signal_once_somebody_else_has_collected_it(monkeypatch, when):
    """Its number is free then, and may be anybody's."""
    child = subprocess.Popen(["/bin/cat"], stdin=subprocess.PIPE)
    life, sent = System.life, []

    def meanwhile(system: System, pid: int) -> Life | None:
        found = life(system, pid) if when.startswith("after") else None
        child.communicate()
        return found or Life(pid, 1, system)  # whoever has the number next

    monkeypatch.setattr(System, "life", meanwhile)
    monkeypatch.setattr(System, "signal", lambda _, life, number: sent.append((life, number)) or True)
    for name in ("kill", "killpg"):
        monkeypatch.setattr(os, name, lambda *words: sent.append(words))
    assert macos._signal_first(child, signal.SIGKILL) == 0
    assert sent == []


def test_the_first_process_is_signalled_through_a_change_of_its_program(scene, started):
    """On its way into the sandbox it is another life twice, and one that is over gets nothing."""
    session, _ = started(scene, "print('up', flush=True); input()")
    life, asked = System.life, []

    def old_first(system: System, pid: int) -> Life | None:
        asked.append(pid)
        found = life(system, pid)
        return replace(found, version=found.version + 1) if len(asked) < macos.AGAIN else found

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(System, "life", old_first)
        assert macos._signal_first(session.process, signal.SIGKILL) == session.process.pid
    assert asked == [session.process.pid] * macos.AGAIN
    assert session.process.wait(process_hang()) == -signal.SIGKILL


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


ENTER = """
import ctypes, os, sys
def enter():
    rules = b"(version 1)(allow default)(deny mach-lookup)"
    if ctypes.CDLL(None).sandbox_init(rules, ctypes.c_uint64(0), ctypes.byref(ctypes.c_char_p())): os._exit(3)
"""
"""A stranger's way into a sandbox of its own, as browsers do it: first it may look up every name, then none."""


@pytest.fixture
def stranger() -> Iterator[Callable[[str], "subprocess.Popen[bytes]"]]:
    """Starts a program that has nothing to do with a session, in a login session of its own."""
    begun: list[subprocess.Popen[bytes]] = []

    def begin(code: str) -> "subprocess.Popen[bytes]":
        words, pipe = [PYTHON, "-I", "-S", "-c", ENTER + code], subprocess.PIPE
        begun.append(subprocess.Popen(words, stdin=pipe, stdout=pipe, start_new_session=True))
        return begun[-1]

    yield begin
    for each in begun:
        each.kill()
        each.communicate()


@pytest.fixture
def only(monkeypatch: pytest.MonkeyPatch) -> Callable[..., None]:
    """Shows hz nothing but these processes and their children: a rule that fails here must not hit this Mac's.

    It is asked for before `started`, which stops its sessions once more at the end.
    """

    def among(*mine: "subprocess.Popen[bytes]") -> None:
        every, ours = System.numbers, {each.pid for each in mine}

        def of_ours(pid: int) -> bool:
            try:
                return os.getsid(pid) in ours
            except ProcessLookupError:
                return False

        monkeypatch.setattr(System, "numbers", lambda system: [pid for pid in every(system) if of_ours(pid)])

    return among


@pytest.mark.parametrize("before", [1, 2, 3, 4])
def test_a_stop_leaves_a_stranger_that_enters_a_sandbox_of_its_own_between_two_questions(
    scene, only, started, stranger, before
):
    session, _ = started(scene, "print('up', flush=True); input()")
    other = stranger("print('up', flush=True); os.read(0, 1); enter(); print('in', flush=True); sys.exit(not input())")
    assert other.stdout.readline() == b"up\n"
    only(session.process, other)
    asked, questions = System.asked, []

    def ask(system: System, life: Life, name: str) -> int:
        if life.pid == other.pid:
            questions.append(name)
            if len(questions) == before:
                other.stdin.write(b"\n")
                other.stdin.flush()
                assert other.stdout.readline() == b"in\n"
        return asked(system, life, name)

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(System, "asked", ask)
        assert session.stop().left == ()
    assert session.process.returncode is not None
    assert len(questions) > before, "it was asked about before and after"
    assert other.communicate(b"on\n", process_hang()) == (b"", None)
    assert other.returncode == 0


def test_a_stop_leaves_all_strangers_that_enter_sandboxes_of_their_own_the_whole_time(scene, only, started, stranger):
    """One after the other, as fast as they can be started; the session ignores the request to end, so a stop lasts."""
    many = stranger("""
import select
print("up", flush=True)
ended = []
while not select.select([0], [], [], 0)[0]:
    if not (child := os.fork()):
        enter()
        os._exit(0)
    ended.append(os.waitpid(child, 0)[1])
print(len(ended), sum(map(bool, ended)), flush=True)
""")
    assert many.stdout.readline() == b"up\n"
    stubborn = "import signal; signal.signal(signal.SIGTERM, signal.SIG_IGN); print('up', flush=True); input()"
    for _ in range(3):
        session, _ = started(scene, stubborn)
        only(session.process, many)
        assert session.stop().left == ()
    out, _ = many.communicate(b"\n", process_hang())
    strangers, hurt = map(int, out.split())
    assert strangers > 100
    assert hurt == 0


def test_a_signal_reaches_one_life_of_a_process_and_never_the_next(stranger):
    other = stranger("print('up', flush=True); os.read(0, 1); os.execv('/bin/cat', ['cat'])")
    assert other.stdout.readline() == b"up\n"
    system = System()
    before = system.life(other.pid)
    assert system.asked(before, "any") == ALLOWED
    other.stdin.write(b"\nin\n")
    other.stdin.flush()
    assert other.stdout.readline() == b"in\n"
    now = system.life(other.pid)
    assert (now.pid, now != before) == (other.pid, True)
    assert (system.asked(before, "any"), system.asked(now, "any")) == (FORBIDDEN, ALLOWED)
    before.signal(signal.SIGKILL)
    other.stdin.write(b"still here\n")
    other.stdin.flush()
    assert other.stdout.readline() == b"still here\n"
    now.signal(signal.SIGKILL)
    assert other.wait(process_hang()) == -signal.SIGKILL
    assert system.asked(now, "any") == FORBIDDEN
    assert system.life(other.pid) is None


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


DEBUGGER = """
import ctypes, json, sys, time
system = ctypes.CDLL(None, use_errno=True)
me, victim, said = ctypes.c_uint.in_dll(system, "mach_task_self_"), int(sys.argv[1]), {}
for name in ("task_for_pid", "task_read_for_pid", "task_inspect_for_pid", "task_name_for_pid"):
    said[name] = getattr(system, name)(me, victim, ctypes.byref(ctypes.c_uint())) or "done"
for name, attach in (("PT_ATTACHEXC", 14), ("PT_ATTACH", 10)):
    said[name] = system.ptrace(attach, victim, None, 0) and ctypes.get_errno() or "done"
    end = time.monotonic() + 5
    while said[name] == "done" and system.ptrace(11, victim, ctypes.c_void_p(1), 0) and time.monotonic() < end:
        time.sleep(0.01)  # it lets go once the victim has stopped
print(json.dumps(said), flush=True)
"""
"""Tries to take over a program, in each way a debugger has, and prints what the system said: `done`, or its error."""


@pytest.fixture
def debuggable(tmp_path: Path) -> Iterator["subprocess.Popen[bytes]"]:
    """A program outside that lets itself be debugged, as one from Xcode does; most programs refuse it by themselves."""
    program, allows = tmp_path / "victim", tmp_path / "allows.plist"
    shutil.copyfile(PYTHON, program)
    program.chmod(0o755)
    right = "<key>com.apple.security.get-task-allow</key><true/>"
    allows.write_text(f'<plist version="1.0"><dict>{right}</dict></plist>', encoding="utf-8")
    sign = ["/usr/bin/codesign", "--force", "--sign", "-", "--entitlements", str(allows), str(program)]
    subprocess.run(sign, check=True, capture_output=True, timeout=process_hang())
    victim = subprocess.Popen(
        [program, "-S", "-c", "print('up', flush=True); input()"],
        env={"PYTHONHOME": sys.base_prefix},
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
    )
    with victim:
        assert victim.stdout is not None
        assert victim.stdout.readline() == b"up\n"
        yield victim
        victim.kill()


@pytest.fixture(scope="session")
def developer_mode() -> None:
    """Where it is off, macOS may ask the person on screen when a program is debugged: no test may cause that."""
    ask = ["/usr/sbin/DevToolsSecurity", "-status"]
    said = subprocess.run(ask, check=False, capture_output=True, text=True, timeout=process_hang())
    if "enabled" not in said.stdout:
        pytest.skip("developer mode is off on this Mac")


@pytest.mark.usefixtures("developer_mode")
def test_a_program_outside_can_not_be_debugged(scene, started, debuggable):
    command = [str(PYTHON), "-I", "-S", "-c", DEBUGGER, str(debuggable.pid)]
    done = subprocess.run(command, check=True, capture_output=True, timeout=process_hang())
    outside = json.loads(done.stdout)
    assert outside == dict.fromkeys(outside, "done"), "without a boundary each way works"
    _, line = started(scene, DEBUGGER, str(debuggable.pid))
    refused = {"task_for_pid": 5, "task_read_for_pid": -1, "task_inspect_for_pid": -1, "task_name_for_pid": 5}
    assert json.loads(line) == refused | {"PT_ATTACHEXC": errno.EPERM, "PT_ATTACH": errno.EPERM}
    assert debuggable.poll() is None


SLOW = """
import json, os, resource, socket, sys, time
place = ("127.0.0.1", int(os.environ["HTTPS_PROXY"].rpartition(":")[2]))
resource.setrlimit(resource.RLIMIT_NOFILE, (1024, resource.getrlimit(resource.RLIMIT_NOFILE)[1]))
request = b"CONNECT listed.invalid:443 HTTP/1.1\\r\\n\\r\\n"
halves = [b"C", request + bytes.fromhex(sys.argv[1])[:50]]

def through():
    with socket.create_connection(place, 10) as one:
        one.sendall(request)
        if not one.recv(100).startswith(b"HTTP/1.1 200"): return False
        one.sendall(bytes.fromhex(sys.argv[1]))
        return one.recv(100).endswith(b"heard")

def holds(one):
    try:
        one.sendall(b"x")
        return one.recv(100) != b""
    except BlockingIOError: return True
    except OSError: return False

held, tries, good = [], 0, 0
for number in range(300):
    held.append(socket.create_connection(place, 10))
    held[-1].sendall(halves[number % 2])
    held[-1].setblocking(False)
    if number % 50 == 49: tries += 1; good += through()
end = time.monotonic() + 10
while held and time.monotonic() < end:
    if tries < 12: tries += 1; good += through()  # not for ever: each sends the oldest slow one away
    held = [one for one in held if holds(one)]
    time.sleep(0.05)
print(json.dumps([tries - good, len(held)]), flush=True)
"""
"""Opens far more connections than the gate serves, says half of what is due and then a byte now and then. In between
it asks for the listed host as anybody would. Prints how often that failed, and how many of the slow ones are left."""


def test_slow_clients_keep_nobody_out_and_fill_nothing_up(scene, started, monkeypatch):
    monkeypatch.setattr(gating, "PATIENCE", 1.0)
    session = started.launch(scene, SLOW, hello("listed.invalid").hex())
    gate, most = session.gate, 0
    while not select.select([session.process.stdout], [], [], scaled(0.02))[0]:
        with gate._lock:
            most = max(most, sum(one.family != socket.AF_UNIX for one in gate._open))
    assert json.loads(session.process.stdout.readline()) == [0, 0]
    assert gating.MOST_CONNECTIONS / 2 < most <= gating.MOST_CONNECTIONS
    assert gate.refused == ()


SWAP = """
import ctypes, json, os, sys
system, git, work, kept = ctypes.CDLL(None, use_errno=True), *sys.argv[1:]
said = []
for number, name in enumerate(("index", "logs/HEAD", "HEAD", "FETCH_HEAD", "ORIG_HEAD", "refs/heads/new")):
    link, file = f"{work}/link{number}".encode(), f"{git}/{name}".encode()
    open(file, "a").close()
    os.symlink(kept, link)
    for one, other in ((link, file), (file, link)):
        said += [system.renamex_np(one, other, 2) and ctypes.get_errno()]  # RENAME_SWAP
        said += [system.renameatx_np(-2, one, -2, other, 2) and ctypes.get_errno()]
print(json.dumps(said), flush=True)
"""


def test_a_link_can_not_be_swapped_into_git_data(scene, started):
    git = scene.root / "git"
    _, line = started(scene, SWAP, str(git), str(scene.root / "work"), str(scene.root / "outside/kept"))
    assert json.loads(line) == [errno.EPERM] * 24
    assert [path for path in git.rglob("*") if path.is_symlink()] == []


def test_a_link_left_in_git_data_is_a_trace_and_no_folder_for_a_next_session(scene):
    assert scene.boundary.checked() == scene.boundary
    (scene.root / "git/logs/HEAD").unlink()
    (scene.root / "git/logs/HEAD").symlink_to(scene.root / "outside/kept")
    assert "git/logs/HEAD became a link" in scene._traces()
    with pytest.raises(HeinzelError, match="logs/HEAD is a link"):
        scene.boundary.checked()


REPLACE = """
import sys
with open(sys.argv[1] + "/packed-refs", "w") as file:
    file.write("# pack-refs with: peeled fully-peeled \\n" + sys.argv[2] + " refs/replace/" + sys.argv[3] + "\\n")
print("up", flush=True)
"""


def test_git_outside_shows_no_object_in_the_place_of_another(scene, started):
    config = scene.root / "git/config"
    environment = {"PATH": "/usr/bin:/bin", "HOME": str(scene.root), "GIT_CONFIG_NOSYSTEM": "1"}

    def out(*words: str, said: str = "") -> str:
        command = [str(_adapter_scene.developer_folder() / "usr/bin/git"), "-C", str(scene.root / "work"), *words]
        options = {"input": said, "env": environment, "timeout": process_hang()}
        return subprocess.run(command, check=True, capture_output=True, text=True, **options).stdout.strip()

    true, false = out("rev-parse", "HEAD:file"), out("hash-object", "-w", "--stdin", said="harmless\n")
    first = out("show", "HEAD:file")
    started(scene, REPLACE, str(scene.root / "git"), false, true)
    assert out("show", "HEAD:file") == first != "harmless"
    config.write_text(config.read_text().replace(KEPT, ""))
    assert out("show", "HEAD:file") == "harmless", "without the setting it would"


SPELLED = """
import json, os, sys
said = {}
for path in sys.argv[1:]:
    try:
        os.mkdir(path) if path.endswith("/") else open(path, "a").close()
        said[path] = "done"
    except OSError as exc: said[path] = exc.errno
print(json.dumps(said), flush=True)
"""


def test_a_forbidden_name_is_forbidden_in_every_spelling_the_disk_takes(scene, started):
    git, work = scene.root / "git", scene.root / "work"
    names = ["CONFIG", "con\ufb01g", "con\ufb01g.worktree", "CommonDir", "hook\u017f/", "hoo\u212as/", "INFO/"]
    forbidden = [f"{git}/{name}" for name in (*names, "object\u017f/INFO/alternate\u017f")]
    forbidden += [f"{work}/.GIT", f"{work}/new/.giT/", f"{DATA_VOLUME}{work}/new/.Git"]
    forbidden += [
        f"{scene.root}/OUT\u017fIDE/new",
        f"{DATA_VOLUME}{git}/config",
        f"{DATA_VOLUME}{scene.root}/outside/new",
    ]
    allowed = [f"{git}/COMMIT_EDITMSG", f"{work}/new/", f"{DATA_VOLUME}{work}/new/file"]
    _, line = started(scene, SPELLED, *allowed, *forbidden)
    assert json.loads(line) == dict.fromkeys(allowed, "done") | dict.fromkeys(forbidden, errno.EPERM)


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


def test_tools_and_programs_work_in_whatever_spelling_they_are_given(scene):
    same = Path(f"{DATA_VOLUME}{scene.root}/TOOL")
    if not same.exists():
        pytest.skip("on this disk that is another folder")
    alone = scene.root / "program"  # in no tool folder: it is opened by its own path
    alone.write_text("#!/bin/sh\n/bin/cat $1\n")
    alone.chmod(0o755)
    boundary = replace(scene.boundary, toolchains=(*scene.boundary.toolchains, same))
    program = macos.Program(Path(f"{DATA_VOLUME}{alone}"), "1.0")
    session = Boundaries((), OWN).start(boundary, program, [str(same / "tool")])
    out, err = session.process.communicate(timeout=process_hang())
    session.stop()
    assert (out, err) == (b"marked by hz\n", b"")


def test_the_proof_can_run_in_whatever_spelling_the_temporary_folder_is_given(tmp_path, monkeypatch):
    monkeypatch.setattr(_adapter_scene.tempfile, "tempdir", f"{DATA_VOLUME}{tmp_path.resolve()}")
    monkeypatch.setattr(_adapter_scene.socket.socket, "bind", _short(_adapter_scene.socket.socket.bind))
    with Scene(()) as scene:
        assert scene.boundary.worktree == scene.root / "work"


def test_a_sign_in_folder_in_other_letters_opens_nothing(scene, tool, monkeypatch):
    monkeypatch.setenv("HOME", str(scene.root))
    (scene.root / ".ssh").mkdir()
    launch = Counting()
    for spelled in (".SSH", ".\u017fsh"):
        boundary = replace(scene.boundary, toolchains=(*scene.boundary.toolchains, scene.root / spelled))
        with pytest.raises(HeinzelError, match=r"not for it|no folder"):
            Boundaries((), OWN, launch).start(boundary, tool, [])
    assert (launch.proofs, launch.programs) == (0, 0)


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

    monkeypatch.setattr(marking.ctypes, "CDLL", lambda *_, **__: Without())
    with pytest.raises(HeinzelError, match="does not say which processes"):
        macos.marked("dev.heinzel.work.any")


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

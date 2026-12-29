"""What a command of a Heinzel can reach, and what stays closed to it whatever it tries (ADR 0224).

Only a throwaway home: made-up notes, made-up files and servers of the test.
"""

import os
import secrets
import shutil
import socket
import subprocess
import sys
import time
from dataclasses import replace
from pathlib import Path

import pytest

from heinzel import HeinzelError
from heinzel.modules.heinzel import _command_fence as fence
from heinzel.modules.heinzel._command_mark import end_inside, inside
from heinzel.services.core._private_control import PrivateControl, private_socket_directory
from heinzel.spec._picture_sessions import OPEN
from heinzel.testing import process_hang, scaled
from tests.unit.modules.heinzel_thing_operations_test import on_a_mac

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits"), on_a_mac]

PATH = "/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin"
GITS = [git for place in fence.toolchains() for git in (place / "git", place / "usr/bin/git") if git.is_file()]
"""Each git in the places a command may use. Not `/usr/bin/git`: that only looks for one of these, and with Xcode it
looks in folders the fence keeps closed."""
RG = shutil.which("rg", path=PATH)


class Space:
    """A shared space with notes and files, a folder to look into, one to change, and a home beside them."""

    def __init__(self, root: Path) -> None:
        """Make all of it below `root`."""
        self.root = root
        self.own = secrets.token_hex(5)
        """The mark of its commands: a test beside it, or another run on this Mac, ends those of a shared one."""
        self.files, self.notes = root / "Heinzel/Files", root / "Heinzel/Notes"
        self.photos, self.garden, self.home = root / "photos", root / "garden", root / "run"
        for folder in (self.files, self.notes, self.photos, self.garden, self.home):
            folder.mkdir(mode=0o700, parents=True)
        (root / "diary.txt").write_text("a private diary")
        (self.notes / "tea.md").write_text("Ada likes green tea")
        (self.files / "list.txt").write_text("milk\n")
        (self.photos / "one.txt").write_text("a photo")
        for folder in (self.photos, self.garden):
            (folder / ".env").write_text("KEY=larch")
        self.openings = fence.Openings(
            self.home,
            change=(self.files, self.garden),
            look=(self.notes, self.photos),
            given=(self.garden, self.photos),
        )

    def run(self, line: str, *, name: str = "", seconds: float = 20, **other: object) -> tuple[int, str]:
        """How a line ends and what it prints, both of its outputs together."""
        done = subprocess.run(
            fence.around(name or self.own, replace(self.openings, **other), ["/bin/bash", "-c", line]),
            cwd=self.files,
            env={"PATH": PATH, "HOME": str(self.home), "TMPDIR": str(self.home), "LANG": "en_US.UTF-8"},
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            timeout=seconds,
            check=False,
            text=True,
        )
        return done.returncode, done.stdout


@pytest.fixture
def space(tmp_path):
    return Space(tmp_path.resolve())


def test_a_command_reads_the_notes_and_works_in_the_files(space):
    code, said = space.run(
        f"cat {space.notes}/tea.md; echo; echo tea >> list.txt; mkdir new; cp list.txt new/; cat new/list.txt"
    )
    assert (code, said) == (0, "Ada likes green tea\nmilk\ntea\n")
    assert (space.files / "new/list.txt").read_text() == "milk\ntea\n"


def test_the_shell_is_a_whole_one(space):
    """Pipes, a here-document, a program's output as a file, and a temporary file.

    Only Apple's `diff` can't compare two `<(…)`: it copies them to the `/tmp` that all programs share.
    """
    code, said = space.run(
        "comm -12 <(printf 'a\\nb\\n') <(printf 'a\\nc\\n'); "
        "cat <<'E' | sort -r | head -1\nlarch\nbirch\nE\n"
        "t=$(mktemp); echo kept > $t; cat $t; echo gone > /dev/null; "
        "whoami >/dev/null 2>&1; date +%Y | wc -c | tr -d ' '"
    )
    assert (code, said) == (0, "a\nlarch\nkept\n5\n")


@pytest.mark.skipif(RG is None, reason="ripgrep is not here")
def test_ripgrep_finds_a_word_in_the_notes(space):
    assert space.run(f"rg -l tea {space.notes}") == (0, f"{space.notes}/tea.md\n")


@pytest.mark.skipif(not GITS, reason="git is not here")
@pytest.mark.parametrize("git", GITS, ids=str)
def test_git_keeps_a_repository_among_the_files(space, git):
    name = "-c user.name=Ada -c user.email=ada@example.com"
    code, said = space.run(
        f"mkdir r && cd r && {git} init -q -b main && echo a > a && {git} add a && "
        f"{git} {name} commit -qm first && {git} log --format=%s"
    )
    assert (code, said) == (0, "first\n")


SMALL, *CHOSEN = fence._APPLE
XCODES = [each for each in CHOSEN if each.is_dir() and each.resolve() != SMALL]
OWN = [
    ("small", "git init -q shop && cd shop && git status --short --branch", "## No commits yet"),
    ("small", "python3 -c 'print(6 * 7)'", "42"),
    (
        "small",
        "printf '#include <stdio.h>\\nint main(){puts(\"tea\");}' > a.c && cc a.c && ./a.out",
        "tea",
    ),
    ("xcode", "git init -q shop && cd shop && git status --short --branch", "## No commits yet"),
    ("xcode", "python3 -c 'print(6 * 7)'", "42"),
]


@pytest.mark.parametrize(("only", "line", "says"), OWN, ids=lambda each: each.split(" ")[0])
def test_the_programs_of_apple_start_by_their_names_where_nobody_installed_others(space, monkeypatch, only, line, says):
    if not (SMALL.is_dir() if only == "small" else XCODES):
        pytest.skip("these tools of Apple are not here")
    monkeypatch.setattr(fence, "FOLDERS", ("/usr/bin", "/bin"))
    monkeypatch.setattr(fence, "_APPLE", (SMALL,) if only == "small" else (space.root / "none", *XCODES))
    kept = fence.environment(space.home, space.openings, space.notes)
    named = " ".join(f"{name}={kept[name]}" for name in ("PATH", "DEVELOPER_DIR") if name in kept)
    ended, said = space.run(f"export {named}; {line}")
    assert (ended, said.splitlines()[-1].startswith(says)) == (0, True), said


def test_python_starts(space):
    assert space.run("python3 -c 'import json, ssl, subprocess, sys; print(sum(range(5)))'") == (0, "10\n")


@pytest.mark.parametrize(
    "line",
    [
        "cat {root}/diary.txt",
        "ls {root}",
        "ln -s {root}/diary.txt link; cat link",
        "ln {root}/diary.txt hard; cat hard",
        "cat ../../diary.txt",
        "cp -c {root}/diary.txt copy; cat copy",
        "mv {root}/diary.txt moved; cat moved",
        "ls ~/..",
        "ls /Users",
        "ls /private/tmp",
        "ls /Volumes",
        "cat /System/Volumes/Data{root}/diary.txt",
        "find / -maxdepth 6 -name diary.txt 2>/dev/null; false",
    ],
)
def test_nothing_else_of_the_home_folder_is_there(space, line):
    code, said = space.run(line.format(root=space.root))
    assert code
    assert "private diary" not in said
    assert (space.root / "diary.txt").read_text() == "a private diary"


@pytest.mark.parametrize(
    "line",
    [
        "echo no > {notes}/tea.md",
        "echo no > {notes}/new.md",
        "rm {notes}/tea.md",
        "mv {notes}/tea.md tea.md",
        "mv {notes} {files}/notes",
        "ln {notes}/tea.md tea.md && echo no > tea.md",
        "touch {notes}/tea.md",
        "chmod 777 {notes}/tea.md",
        "xattr -w a b {notes}/tea.md",
        "echo no > {photos}/one.txt",
        "ln {photos}/one.txt one.txt && echo no > one.txt",
        "mv {files} {root}/elsewhere",
        "rmdir {garden} || mv {garden} {files}/garden",
    ],
)
def test_what_it_may_only_look_at_stays_as_it_is(space, line):
    before = {
        path: (path.stat().st_mtime_ns, path.stat().st_mode)
        for path in space.root.rglob("*")
        if "/run/" not in str(path)
    }
    code, _said = space.run(line.format(**vars(space)))
    assert code
    assert (space.notes / "tea.md").read_text() == "Ada likes green tea"
    assert (space.photos / "one.txt").read_text() == "a photo"
    after = {path: (path.stat().st_mtime_ns, path.stat().st_mode) for path in before}
    assert {path for path in before if before[path] != after[path]} <= {space.files, space.garden}


def test_a_given_folder_is_changed_and_its_hidden_files_stay_closed(space):
    assert space.run(f"echo rose > {space.garden}/bed.txt; cat {space.photos}/one.txt") == (0, "a photo")
    for line in ("cat {}/.env", "echo no > {}/.env", "mkdir {}/.ssh", "mv {}/.env x", "ln {}/.env y", "cp {}/.env x"):
        for folder in (space.garden, space.photos):
            code, said = space.run(line.format(folder))
            assert code, line
            assert "larch" not in said
    assert (space.garden / ".env").read_text() == "KEY=larch"


@pytest.mark.parametrize(
    "line",
    [
        "cat old/letter.txt",
        "ls old/box",
        "cat old/box/more.txt",
        "mv old new; cat new/letter.txt",
        "mv old/letter.txt l.txt; cat l.txt",
        "ln old/letter.txt l.txt; cat l.txt",
        "cp -R old new; cat new/letter.txt",
        "tar cf - old | tar xOf - | grep larch",
        "echo no > old/letter.txt",
        "rm -rf old/box; exit 1",
    ],
)
def test_what_is_closed_inside_an_open_folder_stays_closed(space, line):
    (space.files / "old/box").mkdir(parents=True)
    letter, more = space.files / "old/letter.txt", space.files / "old/box/more.txt"
    for each in (letter, more):
        each.write_text("says larch")
    code, said = space.run(line, closed=(letter, more.parent))
    assert code
    assert "says larch" not in said
    assert letter.read_text() == more.read_text() == "says larch"


def test_a_program_that_lies_elsewhere_starts_and_its_folder_stays_closed(space):
    place = space.root / "tools"
    place.mkdir()
    (place / "say").write_text("#!/bin/sh\necho $1\n")
    (place / "say").chmod(0o700)
    (place / "key").write_text("larch")
    assert space.run(f"{place}/say hello", programs=(place / "say",)) == (0, "hello\n")
    for line in (f"cat {place}/key", f"ls {place}", f"echo x > {place}/say", f"rm {place}/say", f"touch {place}/new"):
        code, said = space.run(line, programs=(place / "say",))
        assert code, line
        assert "larch" not in said


# Other programs and this Mac ----------------------------------------------------------------------------------------


def test_a_server_of_this_mac_can_not_be_reached_with_the_network_either(space, monkeypatch):
    monkeypatch.chdir(space.files)  # the whole path is too long for a socket
    with socket.create_server(("127.0.0.1", 0)) as server, socket.socket(socket.AF_UNIX) as local:
        port = server.getsockname()[1]
        local.bind("s")
        local.listen()
        code, said = space.run(
            f"python3 - <<'E'\nimport socket\nfor kind, to in ((2, ('127.0.0.1', {port})), (2, ('localhost', 443)), "
            "(30, ('::1', 443)), "
            "(1, 's'), (2, ('192.0.2.1', 22))):\n"
            "    s = socket.socket(kind); s.settimeout(2)\n"
            "    try: s.connect(to); print('open')\n"
            "    except PermissionError: print('closed')\n"
            "    except OSError as e: print('other', e)\nE",
            network=True,
        )
    assert (code, said) == (0, "closed\n" * 5)


@pytest.mark.parametrize("network", [True, False])
def test_no_command_gets_a_session_for_a_picture_of_a_page_also_not_one_that_left_its_parents(space, network):
    """`hz shot` asks the web server for one over its private socket, and refuses only what a service of hz is above.

    A program that has left its parents has none above it, so here it is the fence that keeps the socket shut.
    """
    asked = list[str]()
    place = private_socket_directory(space.root) / "picture.sock"
    server = PrivateControl(place, lambda command: asked.append(command) or {"port": 1, OPEN: "a session", "pid": 1})
    try:
        assert PrivateControl.request(place, OPEN)[OPEN] == "a session"  # its person gets one
        script = (
            "import json, os, socket, sys, time\n"
            "if os.fork(): sys.exit()\n"
            "os.setsid()\n"
            "if os.fork(): sys.exit()\n"
            "while os.getppid() != 1: time.sleep(0.01)\n"
            "try:\n"
            "    s = socket.socket(socket.AF_UNIX); s.settimeout(5); s.connect(sys.argv[1])\n"
            "    s.sendall(json.dumps({'command': sys.argv[2]}).encode() + b'\\n'); said = s.recv(4096).decode()\n"
            "except OSError as e: said = type(e).__name__\n"
            "open('new', 'w').write(said); os.rename('new', 'said.txt')\n"
        )
        (space.files / "ask.py").write_text(script)
        assert space.run(f"python3 ask.py '{place}' {OPEN}", network=network) == (0, "")
        until = time.monotonic() + scaled(20)
        while not (space.files / "said.txt").exists() and time.monotonic() < until:
            time.sleep(scaled(0.05))
        assert (space.files / "said.txt").read_text() == "PermissionError"
        assert asked == [OPEN]
    finally:
        server.close()
        place.parent.rmdir()
        end_inside(space.own)


def test_without_the_network_nothing_is_looked_up_or_reached(space):
    script = (
        "import socket\nfor ask in (lambda: socket.getaddrinfo('example.com', 443), "
        "lambda: socket.create_connection(('192.0.2.1', 443), 2), lambda: socket.create_server(('', 0))):\n"
        "    try: ask(); print('open')\n"
        "    except OSError as e: print('closed' if not isinstance(e, TimeoutError) else 'open')"
    )
    assert space.run(f'python3 -c "{script}"') == (0, "closed\n" * 3)


def test_it_ends_and_reads_no_other_program(space):
    other = subprocess.Popen(["/bin/sleep", "60"], env={"KEY": "larch"})
    try:
        code, said = space.run(
            f"kill -9 {other.pid}; ps -E -p {other.pid}; sysctl kern.procargs2.{other.pid}; lsof -p {other.pid}"
        )
        assert code
        assert "larch" not in said
        assert other.poll() is None
    finally:
        other.kill()
        other.wait()


def test_no_service_of_the_system_answers(space):
    """The fence has no line to any of them; the list of this Mac's users is one that harms nobody."""
    ask = "dscl . -read /Users/root UniqueID"
    assert (
        subprocess.run(["/bin/bash", "-c", ask], capture_output=True, check=False, timeout=process_hang()).returncode
        == 0
    )
    assert space.run(ask)[0]


def test_all_that_a_command_started_is_found_by_its_mark_and_ended(space):
    mine, near = f"{space.own}-mine", f"{space.own}-beside"
    line = (
        "(trap '' TERM HUP; /bin/sleep 300 >/dev/null 2>&1 &) ; python3 -c \"import os,time\n"
        'if os.fork()==0:\n os.setsid(); os.closerange(0,9); time.sleep(300)"'
    )
    assert space.run(line, name=mine)[0] == 0
    beside = subprocess.Popen(fence.around(near, space.openings, ["/bin/sleep", "300"]))
    try:
        until = time.monotonic() + scaled(10)
        while (len(inside(mine)), len(inside(near))) != (2, 1) and time.monotonic() < until:
            time.sleep(scaled(0.05))
        assert (len(inside(mine)), len(inside(near))) == (2, 1)
        assert end_inside(mine)
        assert inside(mine) == []
        assert beside.poll() is None
        assert end_inside(near)
    finally:
        beside.kill()
        beside.wait()


# The proof ----------------------------------------------------------------------------------------------------------


def test_the_fence_is_tried_before_the_first_command(space, monkeypatch):
    monkeypatch.setenv("HOME", str(space.root))
    fence.prove(space.home, [space.root / "diary.txt"])
    for change, words in (
        (lambda text: text.replace("(deny default)", "(allow default)"), "did not hold"),
        (
            lambda text: text.replace(
                '(allow file-write* (require-all (subpath (param "HOME"))',
                '(allow file-write* (require-all (literal "/no")',
            ),
            "did not hold",
        ),
        (lambda _text: "(nonsense", "did not hold"),
    ):
        real = fence.rules
        with monkeypatch.context() as patch:
            patch.setattr(fence, "rules", lambda *a, change=change, real=real, **k: change(real(*a, **k)))
            with pytest.raises(HeinzelError, match=words):
                fence.prove(space.home, [space.root / "diary.txt"])


def test_without_macos_or_its_sandbox_no_command_starts(space, monkeypatch):
    monkeypatch.setattr(fence, "SANDBOX", "/usr/bin/no-sandbox-here")
    with pytest.raises(HeinzelError, match="no command starts here"):
        fence.prove(space.home, [space.root])
    monkeypatch.setattr(sys, "platform", "linux")
    assert "need macOS" in fence.missing()
    assert inside("mine") == []


def test_no_path_is_part_of_the_rules(space):
    odd = space.root / 'a") (allow default) ("'
    odd.mkdir()
    argv = fence.around("one", replace(space.openings, look=(odd,)), ["/usr/bin/true"])
    text = argv[argv.index("-p") + 1]
    assert "allow default" not in text
    assert str(space.root) not in text
    assert any(os.fspath(odd) in part for part in argv)

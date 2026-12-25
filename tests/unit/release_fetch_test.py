"""scripts/release.sh reads the tags of the remote before it cuts: a silent remote ends it, it never hangs.

A real git and the system's own bash (3.2 on macOS). The remote is an `ssh` that the test writes: it hangs, breaks off,
refuses, asks for a passphrase, or runs the real `git-upload-pack` on a repository next to it.
"""

import contextlib
import os
import select
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

from heinzel.testing import process_hang, scaled

pytestmark = pytest.mark.unit
REPO = Path(__file__).resolve().parents[2]
WAIT = 75  # EX_TEMPFAIL, as release_cut.py and sm
PAST = 9  # what the stub of uv answers: the script went on after the read
SSH = """#!/bin/sh
echo $$ >> "$ASKED"
line="$(sed -n "$(($(wc -l < "$ASKED")))p" "$SAYS")" # the n-th try does what the n-th line says
case "$line" in warns,*) echo "Warning: Permanently added 'remote.invalid' to the list of known hosts." >&2 ;; esac
case "${line#warns, }" in
  hangs) exec sleep 100 ;;
  "ends slowly") trap 'sleep 0.3; echo "$LC_ALL" > "$ASKED.ended"; exit 0' TERM; while :; do sleep 0.1; done ;;
  stubborn) trap '' TERM; for _ in $(seq 100); do sleep 1; done ;;
  asks) echo "Passphrase for the key: " > /dev/tty; read -r word < /dev/tty; echo "$word" > "$ASKED.told" ;;
  answers) ;;
  *) echo "${line#warns, }" >&2; exit 255 ;;
esac
for last; do :; done
exec sh -c "$last"
"""
AT_A_TERMINAL = """import os, signal, sys
signal.signal(signal.SIGINT, signal.SIG_DFL)  # a shell starts what it runs with `&` without it, and Ctrl-C ends nothing
os.login_tty(int(sys.argv[1]))
os.execv(sys.argv[2], sys.argv[2:])"""
LIMITS = "for limit in 40 40 300; do"
SHORTER = {"sleep 2\n": "sleep 0\n", "SECONDS + 5": "SECONDS + 1"}
HOLDS_A_LOCK_ONCE = """#!/bin/sh
if [ "$1" = prepared ] && [ ! -e "$ASKED" ]; then echo $$ > "$ASKED"; exec sleep 100; fi
"""


class World:
    """A clone at v1.0.0 whose remote has v1.0.1 since."""

    def __init__(self, root: Path) -> None:
        self.root, self.clone, self.remote, self.asked = root, root / "clone", root / "remote.git", root / "asked"
        self.env = dict(os.environ, INTRO="A release.", ASKED=str(self.asked), SAYS=str(root / "says"))
        self.env |= {"PATH": f"{root}:{os.environ['PATH']}", "GIT_SSH_COMMAND": str(root / "ssh")}
        self.git("init", "--quiet", "--bare", "--initial-branch=main", str(self.remote))
        self.git("clone", "--quiet", str(self.remote), str(self.clone))
        self.git("-C", str(self.clone), "switch", "--quiet", "--create", "main")
        self.git("-C", str(self.clone), "commit", "--quiet", "--allow-empty", "--message", "feat: first")
        self.git("-C", str(self.clone), "tag", "v1.0.0")
        self.git("-C", str(self.clone), "push", "--quiet", "origin", "main", "v1.0.0")
        self.git("-C", str(self.remote), "tag", "v1.0.1", "main")
        for name, text in {"ssh": SSH, "uv": f"#!/bin/sh\nexit {PAST}\n"}.items():
            (root / name).write_text(text)
            (root / name).chmod(0o755)
        self.limits(20, 20, 20)

    def limits(self, *seconds: int) -> None:
        """The script, whose tries get SECONDS: short only for one that hangs, as a busy machine is slow to answer."""
        text = (REPO / "scripts/release.sh").read_text(encoding="utf-8")
        each = " ".join(f"{scaled(limit):.0f}" for limit in seconds)
        for long, short in {**SHORTER, LIMITS: f"for limit in {each}; do"}.items():
            assert text.count(long) == 1, long
            text = text.replace(long, short)
        (self.root / "release.sh").write_text(text)

    def git(self, *args: str) -> str:
        who = ["-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid"]
        return subprocess.run(
            ["git", *who, *args], capture_output=True, text=True, check=True, timeout=process_hang()
        ).stdout

    def through_ssh(self, *says: str) -> None:
        (self.root / "says").write_text("".join(f"{line}\n" for line in says))
        self.git("-C", str(self.clone), "remote", "set-url", "origin", f"ssh://git@remote.invalid{self.remote}")

    def start(self) -> subprocess.Popen[str]:
        return subprocess.Popen(
            ["/bin/bash", str(self.root / "release.sh"), "patch"],
            cwd=self.clone,
            env=self.env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )

    def at_a_terminal(self, shell: str) -> tuple[subprocess.Popen[bytes], int]:
        """The script as a person runs it, by the words SHELL, and the person's end of its terminal."""
        person, terminal = os.openpty()
        command = [sys.executable, "-c", AT_A_TERMINAL, str(terminal), "/bin/bash", "-c", shell]
        script = subprocess.Popen(command, cwd=self.clone, env=self.env, pass_fds=[terminal])
        os.close(terminal)
        return script, person

    def shown(self, script: subprocess.Popen[bytes], person: int, until: str = "") -> str:
        """What the terminal shows up to UNTIL, or to the end of SCRIPT: macOS ends no program before it is read."""
        said, end = "", time.monotonic() + process_hang()
        while time.monotonic() < end and (until not in said if until else script.poll() is None):
            if select.select([person], [], [], scaled(0.05))[0]:
                with contextlib.suppress(OSError):  # how Linux says that nobody holds the other end any more
                    said += os.read(person, 1024).decode()
        assert until in said, said
        return said

    def ended(self, script: subprocess.Popen[str]) -> tuple[int, str]:
        """How SCRIPT ended and what it said; one that hangs is stopped, and takes its read along."""
        with script:
            try:
                _, said = script.communicate(timeout=process_hang())
            except subprocess.TimeoutExpired:
                script.terminate()
                raise
        return script.returncode, said

    def cut(self) -> tuple[int, str]:
        return self.ended(self.start())

    def tries(self) -> list[int]:
        return [int(line) for line in self.asked.read_text().split()] if self.asked.exists() else []

    def running(self) -> list[int]:
        """The processes of the tries that are still there."""
        listed = subprocess.run(
            ["ps", "-A", "-o", "pid="], capture_output=True, text=True, check=True, timeout=process_hang()
        )
        return sorted(set(self.tries()) & {int(pid) for pid in listed.stdout.split()})

    def state(self) -> tuple[str, list[Path]]:
        """The refs and the branch of the clone, and the lock files that a git left in it."""
        refs = self.git("-C", str(self.clone), "for-each-ref") + (self.clone / ".git/HEAD").read_text()
        return refs, list((self.clone / ".git").rglob("*.lock"))


@pytest.fixture
def world(tmp_path: Path) -> World:
    return World(tmp_path)


def test_a_remote_that_hangs_is_asked_three_times_and_nothing_is_cut(world: World):
    world.limits(1, 1, 1)
    world.through_ssh("hangs", "hangs", "hangs", "answers")
    before = world.state()
    code, said = world.cut()
    assert code == WAIT, said
    assert said == (
        f"error: git fetch failed, asked 3 times: timed out after {scaled(1):.0f} s; "
        "nothing was changed, run the same command later\n"
    )
    assert len(world.tries()) == 3
    assert world.running() == []
    assert world.state() == before


def test_the_try_after_a_hang_brings_the_new_tag(world: World):
    """The ssh of the first try does not end when it is asked to: it is killed after its grace time."""
    world.limits(1, 20, 20)
    world.through_ssh("stubborn", "answers")
    code, said = world.cut()
    assert (code, said) == (PAST, "")
    assert len(world.tries()) == 2
    assert world.running() == []
    assert "refs/tags/v1.0.1" in world.state()[0]


def test_a_try_gets_time_to_end_and_speaks_english(world: World):
    """The words of an answer are read, so no translation may change them."""
    world.limits(3, 20, 20)  # a busy Mac starts the ssh within that, so it is ready to be ended
    world.through_ssh("ends slowly", "answers")
    assert world.cut() == (PAST, "")
    assert (world.root / "asked.ended").read_text() == "C\n"


def test_a_git_that_is_stopped_removes_its_lock(world: World):
    """Killed at once it would leave the lock, and the next try would be refused by it."""
    world.limits(1, 20, 20)
    hook = world.clone / ".git/hooks/reference-transaction"
    hook.parent.mkdir(exist_ok=True)
    hook.write_text(HOLDS_A_LOCK_ONCE)
    hook.chmod(0o755)
    code, said = world.cut()
    assert (code, said) == (PAST, "")
    assert len(world.tries()) == 1
    refs, locks = world.state()
    assert "refs/tags/v1.0.1" in refs
    assert locks == []


@pytest.mark.parametrize(
    "words",
    [
        "ssh: Could not resolve hostname github.com: nodename nor servname provided, or not known",
        "ssh: connect to host github.com port 22: Operation timed out",
        "ssh: connect to host github.com port 22: Network is unreachable",
        "Connection closed by 192.0.2.4 port 22",
        "kex_exchange_identification: read: Connection reset by peer",
        "fatal: unable to access 'https://github.com/o/r.git/': The requested URL returned error: 502",
        "fatal: unable to access 'https://github.com/o/r.git/': Couldn't connect to server",
        "error: RPC failed; curl 92 HTTP/2 stream 5 was not closed cleanly: CANCEL (err 8)",
        "fatal: early EOF",
        "fatal: unable to access 'https://github.com/o/r.git/': GnuTLS recv error (-110): Premature end.",
        "fatal: unable to access 'https://github.com/o/r.git/': Send failure: Broken pipe",
        "error: cannot open '.git/FETCH_HEAD': Permission denied",
    ],
)
def test_what_is_no_known_answer_is_asked_again_and_ends_the_release(world: World, words: str):
    world.through_ssh(words, words, words)
    before = world.state()
    code, said = world.cut()
    assert (code, len(world.tries())) == (WAIT, 3), said
    assert words in said
    assert world.state() == before


def test_a_git_that_was_killed_without_a_word_is_no_answer(world: World):
    git = world.root / "git"
    git.write_text(f'#!/bin/sh\n[ "$1" != fetch ] || kill -KILL $$\nexec {shutil.which("git")} "$@"\n')
    git.chmod(0o755)
    code, said = world.cut()
    assert code == WAIT, said
    assert "asked 3 times: exit 137; nothing was changed" in said


def test_the_error_names_what_git_said_and_no_warning_before_it(world: World):
    world.through_ssh(*["warns, Connection closed by 192.0.2.4 port 22"] * 3)
    code, said = world.cut()
    assert code == WAIT
    assert "asked 3 times: Connection closed by 192.0.2.4 port 22; nothing was changed" in said


def test_a_lock_that_a_stopped_git_left_is_no_answer(world: World):
    """The new tag is not here then, and its number would be cut again."""
    world.through_ssh("answers", "answers", "answers")
    lock = world.clone / ".git/refs/tags/v1.0.1.lock"
    lock.touch()
    code, said = world.cut()
    assert (code, len(world.tries())) == (WAIT, 3), said
    assert "asked 3 times: error: cannot lock ref 'refs/tags/v1.0.1'" in said
    assert f"{lock}': File exists" in said
    refs, locks = world.state()
    assert "refs/tags/v1.0.1" not in refs
    assert locks == [lock]


@pytest.mark.parametrize("says", ["answers", "warns, answers"])
def test_a_tag_that_differs_here_stops_no_release(world: World, says: str):
    """--quiet hides what git says of it: exit 1 and no error."""
    world.through_ssh(says)
    world.git("-C", str(world.clone), "commit", "--quiet", "--allow-empty", "--message", "feat: second")
    world.git("-C", str(world.clone), "tag", "--force", "v1.0.0")
    here = world.git("-C", str(world.clone), "rev-parse", "v1.0.0")
    assert world.cut() == (PAST, "")
    assert len(world.tries()) == 1
    assert "refs/tags/v1.0.1" in world.state()[0]
    assert world.git("-C", str(world.clone), "rev-parse", "v1.0.0") == here


def test_ssh_asks_a_person_who_releases_from_a_terminal(world: World):
    """And waits for him: the limits of a silent remote do not count there."""
    world.limits(1, 1, 1)
    world.through_ssh("Connection closed by 192.0.2.4 port 22", "asks")
    script, person = world.at_a_terminal(f"exec /bin/bash {world.root}/release.sh patch")
    try:
        assert "Ctrl-C ends it" in world.shown(script, person, until="Passphrase for the key: ")
        time.sleep(scaled(1.5))  # longer than a try may take without a person
        os.write(person, b"open sesame\n")
        world.shown(script, person)
        assert script.poll() == PAST
    finally:
        os.close(person)
        script.kill()
        script.wait(timeout=process_hang())
    assert (world.root / "asked.told").read_text() == "open sesame\n"
    assert "refs/tags/v1.0.1" in world.state()[0]


def test_a_person_can_end_the_read(world: World):
    world.through_ssh("asks", "answers")
    before = world.state()
    script, person = world.at_a_terminal(f"exec /bin/bash {world.root}/release.sh patch")
    try:
        world.shown(script, person, until="Passphrase for the key: ")
        os.write(person, b"\x03")
        world.shown(script, person)
        assert script.poll() not in (None, 0, PAST, WAIT)
    finally:
        os.close(person)
        script.kill()
        script.wait(timeout=process_hang())
    assert len(world.tries()) == 1
    assert world.running() == []
    assert world.state() == before


def test_a_program_at_a_terminal_that_reads_what_the_script_says_keeps_the_limits(world: World):
    """`sm release drive`, typed by a person: nobody would see why it waits."""
    world.limits(1, 1, 1)
    world.through_ssh("hangs", "hangs", "hangs")
    script, person = world.at_a_terminal(f"/bin/bash {world.root}/release.sh patch 2>{world.root}/said")
    try:
        world.shown(script, person)
        assert script.poll() == WAIT
    finally:
        os.close(person)
        script.kill()
        script.wait(timeout=process_hang())
    assert f"asked 3 times: timed out after {scaled(1):.0f} s" in (world.root / "said").read_text()
    assert world.running() == []


@pytest.mark.parametrize(
    "words",
    [
        "git@github.com: Permission denied (publickey).",
        "ERROR: Repository not found.",
        "fatal: repository 'https://github.com/o/r.git/' not found",
        "fatal: Authentication failed for 'https://github.com/o/r.git/'",
        "fatal: could not read Username for 'https://github.com': terminal prompts disabled",
        "Host key verification failed.",
    ],
)
def test_a_clear_no_is_the_answer_and_stops_no_release(world: World, words: str):
    world.through_ssh(words)
    assert world.cut() == (PAST, "")
    assert len(world.tries()) == 1


def test_a_clone_without_a_remote_is_cut_as_before(world: World):
    world.git("-C", str(world.clone), "remote", "remove", "origin")
    assert world.cut() == (PAST, "")


def test_a_script_that_is_stopped_takes_its_read_along(world: World):
    world.limits(100)
    world.through_ssh("hangs")
    script = world.start()
    end = time.monotonic() + process_hang()
    while not world.tries() and time.monotonic() < end:
        time.sleep(scaled(0.05))
    script.terminate()
    world.ended(script)
    end = time.monotonic() + scaled(10)
    while world.running() and time.monotonic() < end:
        time.sleep(scaled(0.05))
    assert len(world.tries()) == 1
    assert world.running() == []


@pytest.mark.skipif(sys.platform != "darwin", reason="bash 5 tries a fork again, and root has no limit")
def test_what_bash_itself_says_of_a_read_it_cannot_start_is_shown(world: World):
    script, begun = world.root / "release.sh", "      set -m\n"
    world.limits(1, 1, 1)
    text = script.read_text()
    assert (text.count(begun), text.count("trap '")) == (1, 1)
    text = text.replace(begun, f"{begun}      ulimit -S -u 1\n")
    text = text.replace("trap '", "room=$(ulimit -S -u); trap 'ulimit -S -u $room; ")  # the shortage is over by then
    script.write_text(text)
    code, said = world.ended(world.start())
    assert code not in (0, 75)
    assert "fork: Resource temporarily unavailable" in said


def test_only_the_harmless_line_of_bash_is_left_out(world: World):
    script, started = world.root / "release.sh", "      set +m\n"
    harmless = "release.sh: child setpgid (7 to 7): Operation not permitted"
    text = script.read_text()
    assert text.count(started) == 1
    script.write_text(
        text.replace(started, f'{started}      printf "%s\\n" "{harmless}" "another word" >>"$work/shell"\n')
    )
    _, said = world.ended(world.start())
    assert "another word" in said
    assert "setpgid" not in said

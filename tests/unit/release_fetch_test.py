"""scripts/release.sh reads the tags of the remote before it cuts: a silent remote ends it, it never hangs.

A real git and the system's own bash (3.2 on macOS). The remote is an `ssh` that the test writes: it hangs, breaks off,
refuses, or runs the real `git-upload-pack` on a repository next to it.
"""

import os
import subprocess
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
case "$line" in
  hangs) exec sleep 600 ;;
  "ends slowly") trap 'sleep 0.3; echo "$LC_ALL" > "$ASKED.ended"; exit 0' TERM; while :; do sleep 0.1; done ;;
  stubborn) trap '' TERM; while :; do sleep 1; done ;;
  answers) for last; do :; done; exec sh -c "$last" ;;
  *) echo "$line" >&2; exit 255 ;;
esac
"""
SHORTER = {
    "for limit in 40 40 300; do": "for limit in 1 1 1; do",
    "sleep 2\n": "sleep 0\n",
    "SECONDS + 5": "SECONDS + 1",
}
HOLDS_A_LOCK_ONCE = """#!/bin/sh
if [ "$1" = prepared ] && [ ! -e "$ASKED" ]; then echo $$ > "$ASKED"; exec sleep 600; fi
"""


class World:
    """A clone at v1.0.0 whose remote has v1.0.1 since; the script with limits of one second."""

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
        text = (REPO / "scripts/release.sh").read_text(encoding="utf-8")
        for long, short in SHORTER.items():
            assert text.count(long) == 1, long
            text = text.replace(long, short)
        (root / "release.sh").write_text(text)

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
    world.through_ssh("hangs", "hangs", "hangs", "answers")
    before = world.state()
    code, said = world.cut()
    assert code == WAIT, said
    assert said == (
        "error: GitHub did not answer git fetch, asked 3 times: timed out after 1 s; "
        "nothing was changed, run the same command later\n"
    )
    assert len(world.tries()) == 3
    assert world.running() == []
    assert world.state() == before


def test_the_try_after_a_hang_brings_the_new_tag(world: World):
    """The ssh of the first try does not end when it is asked to: it is killed after its grace time."""
    world.through_ssh("stubborn", "answers")
    code, said = world.cut()
    assert (code, said) == (PAST, "")
    assert len(world.tries()) == 2
    assert world.running() == []
    assert "refs/tags/v1.0.1" in world.state()[0]


def test_a_try_gets_time_to_end_and_speaks_english(world: World):
    """The words of an answer are read, so no translation may change them."""
    world.through_ssh("ends slowly", "answers")
    assert world.cut() == (PAST, "")
    assert (world.root / "asked.ended").read_text() == "C\n"


def test_a_git_that_is_stopped_removes_its_lock(world: World):
    """Killed at once it would leave the lock, and the next try would be refused by it."""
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
    ],
)
def test_a_broken_connection_is_no_answer(world: World, words: str):
    world.through_ssh(words, words, words)
    before = world.state()
    code, said = world.cut()
    assert (code, len(world.tries())) == (WAIT, 3), said
    assert words in said
    assert world.state() == before


@pytest.mark.parametrize("words", ["git@github.com: Permission denied (publickey).", "ERROR: Repository not found."])
def test_a_clear_no_is_the_answer_and_stops_no_release(world: World, words: str):
    world.through_ssh(words)
    assert world.cut() == (PAST, "")
    assert len(world.tries()) == 1


def test_a_clone_without_a_remote_is_cut_as_before(world: World):
    world.git("-C", str(world.clone), "remote", "remove", "origin")
    assert world.cut() == (PAST, "")


def test_a_script_that_is_stopped_takes_its_read_along(world: World):
    world.through_ssh("hangs")
    text = (world.root / "release.sh").read_text()
    (world.root / "release.sh").write_text(text.replace("for limit in 1 1 1; do", "for limit in 600; do"))
    script = world.start()
    end = time.monotonic() + process_hang()
    while not world.tries() and time.monotonic() < end:
        time.sleep(0.05)
    script.terminate()
    world.ended(script)
    end = time.monotonic() + scaled(10)
    while world.running() and time.monotonic() < end:
        time.sleep(0.05)
    assert len(world.tries()) == 1
    assert world.running() == []

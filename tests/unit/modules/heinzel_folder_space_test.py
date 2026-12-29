"""What a command of a job in a folder reaches, and how git signs in without a key in the fence (ADR 0224).

Only a throwaway home, made-up folders and made-up sign-ins; `ssh` and the person's git are small scripts of the test.
"""

import secrets
import subprocess
import time
from pathlib import Path

import pytest

from heinzel.modules.heinzel import _command_fence as fence
from heinzel.modules.heinzel import _command_signs as signs
from heinzel.modules.heinzel import _folder_space as place
from heinzel.modules.heinzel._job_folder import agreed_to, told
from heinzel.modules.heinzel._job_models import MayFolder
from heinzel.testing import scaled
from tests.unit.modules.heinzel_command_fence_test import GITS, OWN, SMALL, XCODES
from tests.unit.modules.heinzel_thing_operations_test import on_a_mac

pytestmark = [pytest.mark.unit, pytest.mark.timeout(scaled(60)), on_a_mac]


class Work:
    """A home with a diary, a project with a key file, and what one command in that project gets."""

    def __init__(self, root: Path) -> None:
        self.person, self.folder = root / "person", root / "person/garden"
        self.home, self.cache = root / "run", root / "cache"
        for each in (self.folder, self.home, self.cache, self.person / ".local/bin", self.person / ".ssh"):
            each.mkdir(mode=0o700, parents=True)
        (self.person / "diary.txt").write_text("a private diary")
        (self.person / ".ssh/id_made_up").write_text("a private diary")
        (self.folder / ".env").write_text("KEY=larch")
        tool = self.person / ".local/bin/plant"
        tool.write_text("#!/bin/sh\necho planted $1\n")
        tool.chmod(0o700)

    def run(self, line: str, *, network: bool = False, signs_in: bool = False) -> tuple[int, str]:
        """How a line ends in the folder, and what it prints."""
        place.lay_out(self.home, signs_in=signs_in)
        opened = place.openings(self.folder, self.home, self.cache, network=network, signs_in=signs_in)
        done = subprocess.run(
            fence.around(secrets.token_hex(5), opened, ["/bin/bash", "-c", line]),
            cwd=self.folder,
            env=place.environment(self.home, self.folder, self.cache, network=network, run="r", rehearsal=False),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            timeout=scaled(30),
            check=False,
            text=True,
        )
        return done.returncode, done.stdout


@pytest.fixture
def work(tmp_path, monkeypatch):
    made = Work(tmp_path.resolve())
    monkeypatch.setenv("HOME", str(made.person))
    return made


def test_the_whole_folder_is_open_with_its_hidden_files_and_the_persons_programs(work):
    assert work.run("cat .env; echo; echo new > .hidden; mkdir .venv; plant roses") == (0, "KEY=larch\nplanted roses\n")
    assert (work.folder / ".hidden").read_text() == "new\n"


@pytest.mark.parametrize(
    "line",
    [
        "cat ../diary.txt",
        "cat {person}/.ssh/id_made_up",
        "ls {person}",
        "ln -s ../diary.txt link; cat link",
        "echo no > {person}/.local/bin/plant",
        "rm {person}/.local/bin/plant",
        "echo no > {person}/new.txt",
        "mv {folder} {person}/elsewhere",
        "git config --file {person}/.gitconfig a.b c",
    ],
)
def test_nothing_beside_the_folder_is_read_or_changed(work, line):
    code, said = work.run(line.format(person=work.person, folder=work.folder), network=True)
    assert code
    assert "private diary" not in said
    assert "planted" in (work.person / ".local/bin/plant").read_text()
    assert not (work.person / "new.txt").exists()


def test_no_file_is_swapped_in_from_beside_the_folder(work):
    """The call is refused as if it were not there, so that uv and others rename in the way the fence is asked about."""
    line = (
        "import ctypes, os; c = ctypes.CDLL(None, use_errno=True); "
        "r = [c.renameatx_np(-2, one, -2, two, how) for one, two, how in "
        "((b'../diary.txt', b'.env', 2), (b'.env', b'new', 4))]; print(r, os.strerror(ctypes.get_errno()))"
    )
    assert work.run(f'python3 -c "{line}"') == (0, "[-1, -1] Function not implemented\n")
    assert (work.person / "diary.txt").read_text() == "a private diary"
    assert (work.folder / ".env").read_text() == "KEY=larch"


def test_the_environment_holds_nothing_of_hz_and_no_line_to_the_ssh_agent(work, monkeypatch):
    monkeypatch.setenv("SSH_AUTH_SOCK", "/made/up")
    monkeypatch.setenv("GARDEN_SECRET", "larch")
    code, said = work.run("env")
    assert code == 0
    assert "SSH_AUTH_SOCK" not in said
    assert "GARDEN_SECRET" not in said


@pytest.mark.skipif(not GITS, reason="git is not here")
def test_a_commit_there_is_the_persons_own(work):
    (work.person / ".gitconfig").write_text("[user]\n\tname = Ada Löwe\n\temail = ada@example.com\n")
    git = GITS[0]
    line = (
        f"{git} init -q -b main . && {git} add .env && {git} commit -qm one && "
        f"{git} -c i18n.logOutputEncoding=UTF-8 log --format='%an %ae %cn'"
    )
    assert work.run(line) == (0, "Ada Löwe ada@example.com Ada Löwe\n")


@pytest.mark.parametrize(("only", "line", "says"), OWN, ids=lambda each: each.split(" ")[0])
def test_the_programs_of_apple_start_in_the_folder_where_nobody_installed_others(work, monkeypatch, only, line, says):
    if not (SMALL.is_dir() if only == "small" else XCODES):
        pytest.skip("these tools of Apple are not here")
    monkeypatch.setattr(fence, "FOLDERS", ("/usr/bin", "/bin"))
    monkeypatch.setattr(fence, "_APPLE", (SMALL,) if only == "small" else (work.person / "none", *XCODES))
    ended, said = work.run(line)
    assert (ended, said.splitlines()[-1].startswith(says)) == (0, True), said


# Which folder ------------------------------------------------------------------------------------------------------


def test_a_folder_of_ones_own_is_fine(work):
    assert not place.problem(str(work.folder), ())


@pytest.mark.parametrize("name", [".ssh", ".config/tool", "Library/Mail", "Heinzel/Files"])
def test_hidden_folders_and_those_of_other_programs_are_refused(work, name):
    (work.person / name).mkdir(mode=0o700, parents=True, exist_ok=True)
    assert place.problem(str(work.person / name), ())


@pytest.mark.parametrize(
    ("real", "typed"),
    [
        ("Library/Mail", "library/Mail"),
        ("Library/Mail", "LIBRARY"),
        ("Heinzel/Files", "heinzel/Files"),
        ("Applications", "applications"),
    ],
)
def test_other_letters_open_no_folder_that_is_refused(work, real, typed):
    """The disk of a Mac opens `library` as `Library`, and hz sees the way there as it was typed."""
    (work.person / real).mkdir(mode=0o700, parents=True)
    if not (work.person / typed).exists():
        pytest.skip("this disk tells large from small letters")
    named = real.partition("/")[0]
    assert f"In ~/{named} other programs" in place.problem(str(work.person / typed), ())
    elsewhere = work.person.with_name(work.person.name.upper())
    assert f"In ~/{named} other programs" in place.problem(str(elsewhere / real), ())
    assert "hidden" in place.problem(str(elsewhere / ".ssh"), ())
    assert not place.problem(str(elsewhere / "garden"), ())


def test_other_letters_open_none_of_hzs_own_places(work):
    state = work.folder / "State/hz"
    state.mkdir(mode=0o700, parents=True)
    if not (work.person / "GARDEN").exists():
        pytest.skip("this disk tells large from small letters")
    for typed in ("GARDEN", "garden/state", "garden/STATE/HZ"):
        assert "hz itself" in place.problem(str(work.person / typed), (state,))
    assert "hz itself" in place.problem(str(work.person / "GARDEN"), (work.folder / "not-made-yet/hz",))


def test_hzs_own_places_and_a_second_working_copy_are_refused(work):
    assert place.problem(str(work.folder), (work.folder / "state",))
    assert place.problem(str(work.folder), (work.person / "garden",))
    (work.folder / ".git").write_text("gitdir: /made/up")
    assert "second working copy" in place.problem(str(work.folder), ())


# Sign-in -----------------------------------------------------------------------------------------------------------


def remotes(folder: Path, *urls: str) -> None:
    (folder / ".git").mkdir()
    text = "".join(f'[remote "r{number}"]\n\turl = {url}\n' for number, url in enumerate(urls))
    (folder / ".git/config").write_text(text)


def test_the_servers_are_those_of_the_folders_remotes(work):
    remotes(
        work.folder,
        "https://ada@example.org/a/b.git",
        "git@example.com:a/b.git",
        "ssh://git@example.net:2222/a/b.git",
        "../beside",
        "http://plain.example.org/x",
        "-oProxyCommand=x:y",
        f"https://{'a' * 300}.example.org/x",
    )
    assert place.servers(work.folder) == {
        "https": ["example.org"],
        "ssh": ["git@example.com", "git@example.net:2222"],
    }


@pytest.mark.parametrize("blank", ["\n", " \n", "\r\n", " ", "\t"])
def test_settings_full_of_blanks_are_read_at_once(work, blank):
    remotes(work.folder, "https://example.org/a.git")
    settings = work.folder / ".git/config"
    url = '\r\n\turl = "https://example.com/b.git" \r\n[core]\n'
    settings.write_bytes(f"{settings.read_text()}{url}{blank * (200_000 // len(blank))}".encode())
    began = time.process_time()
    assert place.servers(work.folder) == {"https": ["example.org", "example.com"]}
    assert time.process_time() - began < 1


def test_a_link_in_place_of_the_settings_of_git_is_not_followed(work):
    (work.person / "config").write_text('[remote "o"]\n\turl = https://example.org/a\n')
    (work.folder / ".git").mkdir()
    (work.folder / ".git/config").symlink_to(work.person / "config")
    assert place.servers(work.folder) == {}


PUSH = "git-receive-pack 'a/b.git'"


def test_ssh_runs_only_what_git_needs_and_only_at_those_servers():
    known = ["git@example.com", "git@example.net:2222"]
    plain = signs.ssh_words(["git@example.com", PUSH], known)
    assert plain is not None
    assert plain[0] == "/usr/bin/ssh"
    assert plain[-3:] == ["--", "git@example.com", PUSH]
    assert "ClearAllForwardings=yes" in plain
    assert signs.ssh_words(["-o", "SendEnv=GIT_PROTOCOL", "-p", "2222", "git@example.net", PUSH], known)


@pytest.mark.parametrize(
    "words",
    [
        ["git@example.org", PUSH],
        ["git@example.net", PUSH],
        ["git@example.com", "sh"],
        ["git@example.com", f"{PUSH}; sh"],
        ["git@example.com", "git-receive-pack 'a' 'b'; x'"],
        ["git@example.com"],
        ["-o", "ProxyCommand=sh", "git@example.com", PUSH],
        ["-oProxyCommand=sh", PUSH],
        ["-A", "git@example.com", PUSH],
        [],
    ],
)
def test_ssh_does_nothing_else(words):
    assert signs.ssh_words(words, ["git@example.com", "git@example.net:2222", "-oProxyCommand=sh"]) is None


@pytest.fixture
def outside(work, tmp_path, monkeypatch):
    """The person's git and ssh, as scripts that write down how they were called."""
    git, ssh = tmp_path / "git", tmp_path / "ssh"
    answer = "echo username=ada\necho password=made-up\n"
    git.write_text(f'#!/bin/sh\necho "$@" >> {tmp_path}/asked\ncat >> {tmp_path}/asked\n{answer}')
    ssh.write_text(f'#!/bin/sh\necho "$@" >> {tmp_path}/asked\ntr a-z A-Z\necho late >&2\nexit 7\n')
    for each in (git, ssh):
        each.chmod(0o700)
    monkeypatch.setattr(signs, "SSH", str(ssh))
    line = signs.SignIn(str(work.home), {"https": ["example.org"], "ssh": ["git@example.com"]}, str(git))
    line.begin()
    yield tmp_path / "asked"
    line.end()


def test_git_in_the_fence_hears_the_sign_in_of_its_own_server_and_of_no_other(work, outside):
    ask = "printf 'protocol=https\\nhost=%s\\n\\n' {} | hz-sign-in credential get"
    assert work.run(ask.format("example.org"), signs_in=True) == (0, "username=ada\npassword=made-up\n")
    assert outside.read_text() == "credential fill\nprotocol=https\nhost=example.org\n\n"
    assert work.run(ask.format("example.net"), signs_in=True) == (0, "")
    assert work.run(ask.format("example.org").replace("get", "erase"), signs_in=True) == (0, "")
    assert outside.read_text().count("credential") == 1


def test_the_card_and_the_run_say_that_a_command_can_read_that_password(work, outside):
    """What the fence allows is what a person agrees to: the same command as above, and the words for it."""
    ask = "printf 'protocol=https\\nhost=example.org\\n\\n' | hz-sign-in credential get > got; cat got"
    assert work.run(ask, signs_in=True, network=True) == (0, "username=ada\npassword=made-up\n")
    assert outside.exists()
    said = agreed_to(MayFolder(folder=str(work.folder)))
    [line] = [each for each in said if "password" in each and "https" in each]
    assert "a command can read the password or token git uses there" in line
    assert "hz does not check where it goes" in line
    [closed] = [each for each in said if each.startswith("Closed to it")]
    assert "your other passwords and keys" in closed
    heard = told(str(work.folder), rehearsal=False)
    assert "never see the sign-in" not in heard
    assert "a command can read the password" in heard


def test_ssh_runs_outside_with_the_pipes_of_the_command(work, outside):
    code, said = work.run(f'echo pack | hz-sign-in ssh git@example.com "{PUSH}"', signs_in=True)
    assert (code, said) == (7, "PACK\nlate\n")
    assert outside.read_text().endswith(f"-- git@example.com {PUSH}\n")
    code, said = work.run('echo pack | hz-sign-in ssh git@example.net "sh"', signs_in=True)
    assert (code, said) == (255, "")


def test_without_the_opening_the_socket_is_shut(work, outside):
    """A rehearsal: also a program that knows the place of the socket gets no answer."""
    place.lay_out(work.home, signs_in=True)
    keep = (work.home / "bin/hz-sign-in").read_text()
    assert keep
    opened = place.openings(work.folder, work.home, work.cache, network=False, signs_in=False)
    code = "import os, socket; os.chdir(os.environ['HOME']); socket.socket(socket.AF_UNIX).connect('sign-in')"
    done = subprocess.run(
        fence.around(secrets.token_hex(5), opened, ["/usr/bin/env", "python3", "-c", code]),
        cwd=work.folder,
        env=place.environment(work.home, work.folder, work.cache, network=False, run="r", rehearsal=True),
        capture_output=True,
        timeout=scaled(30),
        check=False,
        text=True,
    )
    assert done.returncode
    assert "PermissionError" in done.stderr
    assert not outside.exists()

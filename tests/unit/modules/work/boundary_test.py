"""A boundary is checked before anything starts: no folder in it may open something of the person's or of hz."""

import errno
import os
import pwd
import sys
from dataclasses import replace
from pathlib import Path

import pytest

from heinzel import HeinzelError
from heinzel.modules.work import _boundary
from heinzel.modules.work._boundary import KEPT, Boundary, prepare_git
from heinzel.modules.work._folders import DATA_VOLUME, disk_path
from tests.unit.modules.work.folders_test import spelled

pytestmark = pytest.mark.unit


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    home = disk_path(tmp_path) / "home"
    (home / ".ssh").mkdir(parents=True)
    (home / ".config").mkdir()
    monkeypatch.setenv("HOME", str(home))
    return home


@pytest.fixture
def boundary(home: Path) -> Boundary:
    """A session's folders as they must be, in hz's own data folder, and a repository of the person."""
    root, repository = home / "hz/sessions/one", home / "code/project"
    for folder in ("work", "git/objects/info", "temporary"):
        (root / folder).mkdir(parents=True)
    (repository / ".git/objects").mkdir(parents=True)
    (home / "tools/bin").mkdir(parents=True)
    (root / "work/.git").write_text(f"gitdir: {root / 'git'}\n")
    (root / "git/config").write_text("")
    (root / "git/objects/info/alternates").write_text(f"{repository / '.git/objects'}\n")
    prepare_git(root / "git")
    return Boundary(
        worktree=root / "work",
        git_data=root / "git",
        temporary=root / "temporary",
        borrowed=repository / ".git/objects",
        toolchains=(home / "tools",),
        hosts=("api.example.com",),
    )


def refusal(boundary: Boundary, *private: Path) -> str:
    with pytest.raises(HeinzelError, match="No work session") as refused:
        boundary.checked(private)
    return str(refused.value)


def test_a_session_in_hz_s_own_data_folder_is_fine(boundary, home):
    assert boundary.checked([home / "hz"]) == boundary


def test_the_real_paths_count_not_the_names(boundary, home):
    (home / "link").symlink_to(home / "tools")
    double = replace(boundary, toolchains=(home / "link", home / "tools", home / "code/../tools"))
    assert double.checked().toolchains == (home / "tools",)


@pytest.mark.parametrize("folder", ["", "..", ".ssh", ".ssh/keys", "hz", "hz/tokens"])
def test_no_tool_folder_may_open_the_home_folder_sign_ins_or_hz_s_data(boundary, home, folder):
    (home / folder).mkdir(exist_ok=True)
    assert "folder" in refusal(replace(boundary, toolchains=(home / folder,)), home / "hz")


@pytest.mark.parametrize(
    "folder",
    [
        *("Library", "Library/Application Support/Google/Chrome", "Library/Cookies", "Library/Keychains"),
        *(".password-store", ".azure", ".local/share/keyrings", ".mozilla/firefox"),
    ],
)
def test_no_folder_of_a_session_lies_among_sign_ins_or_the_data_of_apps(boundary, home, folder):
    for name in (folder, f"{folder}/inner"):
        (home / name).mkdir(parents=True, exist_ok=True)
        assert "folder" in refusal(replace(boundary, toolchains=(home / name,)), home / "hz")
        assert "folder" in refusal(replace(boundary, temporary=home / name), home / "hz")


def test_a_session_s_own_folders_may_lie_in_the_library_where_hz_keeps_its_data(boundary, home):
    (home / "Library/Application Support").mkdir(parents=True)
    own = (home / "hz").rename(home / "Library/Application Support/hz")
    there = [own / folder.relative_to(home / "hz") for folder in (boundary.worktree, boundary.git_data)]
    (there[0] / ".git").write_text(f"gitdir: {there[1]}\n")
    double = replace(boundary, worktree=there[0], git_data=there[1], temporary=there[1].with_name("temporary"))
    assert double.checked([own]) == double
    assert "your apps' data" in refusal(double)
    (own / "tools").mkdir()
    assert "hz's own data" in refusal(replace(double, toolchains=(own / "tools",)), own)


def test_the_account_s_home_folder_counts_when_hz_was_told_another(boundary, home, monkeypatch):
    account = home / "account"
    (account / ".ssh/keys").mkdir(parents=True)
    monkeypatch.setattr(_boundary.pwd, "getpwuid", lambda _: pwd.struct_passwd(["", "", 0, 0, "", str(account), ""]))
    for folder in (account, account / ".ssh", account / ".ssh/keys"):
        assert "folder" in refusal(replace(boundary, toolchains=(folder,)))


def test_an_account_the_system_does_not_know_has_no_other_home_folder(boundary, home, monkeypatch):
    monkeypatch.setattr(_boundary.pwd, "getpwuid", {}.__getitem__)
    assert boundary.checked() == boundary
    assert "not for it" in refusal(replace(boundary, toolchains=(home,)))


def test_a_session_s_folders_are_on_a_disk_whose_names_hz_knows(boundary, home, monkeypatch):
    """On others `.git` has more spellings, for instance with a letter in it that nobody sees."""
    for place in (boundary.worktree, boundary.git_data, boundary.temporary):
        monkeypatch.setattr(_boundary, "disk_kind", lambda folder, odd=place: "hfs" if folder == odd else "apfs")
        assert f"{place} is on a disk of the kind hfs" in refusal(boundary)
    monkeypatch.setattr(_boundary, "disk_kind", lambda folder: "hfs" if folder == home / "tools" else "apfs")
    assert boundary.checked() == boundary

    def silent(folder: Path) -> str:
        raise OSError(errno.EIO, "Input/output error", str(folder))

    monkeypatch.setattr(_boundary, "disk_kind", silent)
    assert "of the kind unknown" in refusal(boundary)


def test_a_link_to_the_home_folder_is_the_home_folder(boundary, home):
    (home / "innocent").symlink_to(home)
    assert "not for it" in refusal(replace(boundary, toolchains=(home / "innocent",)))


@pytest.mark.parametrize(
    ("folder", "other"),
    [
        (".ssh", ".SSH"),
        (".ssh", ".\N{LATIN SMALL LETTER LONG S}sh"),
        (".config", ".con\N{LATIN SMALL LIGATURE FI}g"),
        ("hz", "HZ"),
    ],
)
def test_a_private_folder_in_other_letters_is_private(boundary, home, folder, other):
    same = spelled(home / folder, home / other)
    assert "not for it" in refusal(replace(boundary, toolchains=(same,)), home / "hz")
    (home / folder / "inner").mkdir()
    assert "lies in" in refusal(replace(boundary, toolchains=(same / "inner",)), home / "hz")


@pytest.mark.parametrize("folder", ["", "..", ".ssh", "hz"])
def test_a_private_folder_by_the_data_volume_is_private(boundary, home, folder):
    same = spelled(home / folder, DATA_VOLUME / (home / folder).relative_to("/"))
    assert "folder" in refusal(replace(boundary, toolchains=(same,)), home / "hz")


@pytest.mark.parametrize("folder", [DATA_VOLUME, DATA_VOLUME.parent, DATA_VOLUME.parent.parent])
def test_the_data_volume_holds_everything(boundary, folder):
    if not DATA_VOLUME.is_dir():
        pytest.skip("this system has no data volume")
    assert "not for it" in refusal(replace(boundary, toolchains=(folder,)))


def test_a_home_folder_given_in_other_letters_is_the_home_folder(boundary, home, monkeypatch):
    same = spelled(home, home.parent / "HOME")
    assert "not for it" in refusal(replace(boundary, toolchains=(same,)))
    monkeypatch.setenv("HOME", str(same))
    (home / ".ssh/keys").mkdir()
    assert "not for it" in refusal(replace(boundary, toolchains=(home,)))
    assert "lies in" in refusal(replace(boundary, toolchains=(home / ".ssh/keys",)))
    assert boundary.checked([home / "hz"]) == boundary


@pytest.mark.parametrize("private", ["tools/later", "tools/later/deep", "code/../tools/later"])
def test_no_tool_folder_may_hold_a_private_folder_that_comes_later(boundary, home, private):
    assert "not for it" in refusal(boundary, home / private)


def test_a_private_folder_that_comes_later_counts_in_other_letters_too(boundary, home):
    assert "not for it" in refusal(boundary, spelled(home / "tools", home / "TOOLS") / "later")


def test_a_sign_in_folder_that_is_a_link_is_where_it_leads(boundary, home):
    (home / "dotfiles/aws/inner").mkdir(parents=True)
    (home / ".aws").symlink_to(home / "dotfiles/aws")
    assert "not for it" in refusal(replace(boundary, toolchains=(home / "dotfiles",)))
    assert "lies in" in refusal(replace(boundary, toolchains=(home / "dotfiles/aws/inner",)))


def test_a_folder_given_in_other_letters_becomes_the_disk_s_own(boundary, home):
    tools = spelled(home / "tools", home / "TOOLS")
    double = replace(boundary, toolchains=(tools, home / "tools"), temporary=boundary.temporary.with_name("Temporary"))
    assert double.checked() == boundary


@pytest.mark.skipif(sys.platform != "darwin", reason="only macOS opens a folder to learn how the disk writes it")
def test_a_folder_that_cannot_be_opened_is_refused(boundary, home):
    (home / "closed").mkdir(mode=0)
    assert "can't be opened" in refusal(replace(boundary, toolchains=(home / "closed",)))


def test_the_folders_may_not_lie_in_each_other(boundary):
    inner = boundary.worktree / "inner"
    inner.mkdir()
    assert "in each other" in refusal(replace(boundary, temporary=inner))
    assert "in each other" in refusal(replace(boundary, toolchains=(inner,)))
    assert "in each other" in refusal(replace(boundary, toolchains=(boundary.worktree.parent,)))
    assert "in each other" in refusal(replace(boundary, temporary=boundary.worktree))
    same = spelled(boundary.worktree, boundary.worktree.with_name("WORK"))
    assert "in each other" in refusal(replace(boundary, temporary=same / "INNER"))
    assert "in each other" in refusal(replace(boundary, toolchains=(same,)))


def test_a_worktree_in_a_folder_named_git_is_refused(boundary):
    inner = boundary.worktree.parent / ".GIT/work"
    inner.parent.mkdir()
    boundary.worktree.rename(inner)
    assert "named .git" in refusal(replace(boundary, worktree=inner))


def test_git_data_needs_its_folders_before_a_session(boundary):
    (boundary.git_data / "objects/7f").rmdir()
    assert "not prepared" in refusal(boundary)


@pytest.mark.parametrize("name", ["index", "logs/HEAD", "FETCH_HEAD", "refs/heads/main", "objects/7f/link", "logs/all"])
def test_a_link_among_git_s_files_is_refused(boundary, home, name):
    (link := boundary.git_data / name).parent.mkdir(parents=True, exist_ok=True)
    link.symlink_to(home / "code")
    assert f"{link} is a link" in refusal(boundary)


@pytest.mark.parametrize("config", ["", "[core]\n\tuseReplaceRefs = true\n", f"{KEPT}[core]\n\tuseReplaceRefs\n"])
def test_git_data_must_say_last_that_no_object_stands_for_another(boundary, config):
    file = boundary.git_data / "config"
    file.write_text(config)
    assert "not prepared" in refusal(boundary)
    for _ in range(2):
        prepare_git(boundary.git_data)
        assert file.read_text() == config + KEPT
    assert boundary.checked() == boundary


def test_a_config_that_is_a_link_is_none(boundary, home):
    (boundary.git_data / "config").rename(home / "config")
    (boundary.git_data / "config").symlink_to(home / "config")
    assert "git data of its own" in refusal(boundary)


def test_a_missing_folder_or_a_name_nobody_can_read_is_refused(boundary, home):
    assert "no folder" in refusal(replace(boundary, temporary=home / "none"))
    assert "no folder" in refusal(replace(boundary, temporary=Path("relative")))
    (home / "two\nlines").mkdir()
    assert "can't be used" in refusal(replace(boundary, temporary=home / "two\nlines"))


@pytest.mark.parametrize(
    "host",
    ["", "localhost", "127.0.0.1", "[::1]", "*.example.com", "a.example:443", "a.example.", "A.example", "a..example",
     "a.example\n", "-a.example", "a.example/x", "10.0.0.256", "a.1"],
)  # fmt: skip
def test_only_plain_host_names_are_hosts(boundary, host):
    assert "host name" in refusal(replace(boundary, hosts=("api.example.com", host)))


def test_the_worktree_must_have_git_data_of_its_own(boundary):
    git = boundary.git_data
    (git / "commondir").write_text("elsewhere")  # what a linked worktree has
    assert "git data of its own" in refusal(boundary)
    (git / "commondir").unlink()
    (git / "objects/info/alternates").write_text(f"{boundary.borrowed}\n/another/repository\n")
    assert "borrows not only" in refusal(boundary)
    (git / "objects/info/alternates").unlink()
    assert "borrows not only" in refusal(boundary) or "git data" in refusal(boundary)


@pytest.mark.parametrize("pointer", ["gitdir: /elsewhere", "", None])
def test_the_worktree_must_point_at_that_git_data(boundary, pointer):
    file = boundary.worktree / ".git"
    file.unlink()
    if pointer is None:
        file.symlink_to(boundary.git_data)
    else:
        file.write_text(pointer)
    assert "git data of its own" in refusal(boundary)


def test_a_pointer_that_is_a_link_is_none_even_with_the_right_words(boundary, home):
    (boundary.worktree / ".git").rename(home / "pointer")
    (boundary.worktree / ".git").symlink_to(home / "pointer")
    assert "git data of its own" in refusal(boundary)


def test_a_file_that_is_also_a_file_elsewhere_is_refused(boundary, home):
    (home / "code/project/notes").write_text("mine")
    os.link(home / "code/project/notes", boundary.worktree / "notes")
    assert "notes is also a file elsewhere" in refusal(boundary)


def test_a_file_with_all_its_names_inside_is_fine(boundary):
    (boundary.worktree / "one").write_text("")
    os.link(boundary.worktree / "one", boundary.temporary / "two")
    assert boundary.checked() == boundary


def test_a_folder_that_cannot_be_looked_at_is_refused(boundary):
    closed = boundary.worktree / "closed"
    closed.mkdir(mode=0)
    try:
        assert "can't be read" in refusal(boundary)
    finally:
        closed.chmod(0o700)


def test_the_environment_is_a_short_list_and_nothing_else(boundary):
    own = {
        "LANG": "de_DE.UTF-8",
        "HZ_TOKEN": "t",
        "GH_TOKEN": "t",
        "SSH_AUTH_SOCK": "/s",
        "PATH": "/evil",
        "HOME": "/h",
    }
    environment = boundary.environment(4711, own | {"DYLD_INSERT_LIBRARIES": "/x", "GIT_DIR": "/g"})
    assert sorted(environment) == [
        "ALL_PROXY", "GIT_CONFIG_NOSYSTEM", "GIT_TERMINAL_PROMPT", "HOME", "HTTPS_PROXY", "HTTP_PROXY", "LANG",
        "NODE_USE_ENV_PROXY", "PATH", "TMPDIR", "http_proxy", "https_proxy",
    ]  # fmt: skip
    assert environment["PATH"] == f"{boundary.toolchains[0]}/bin:/usr/bin:/bin"
    assert environment["HOME"] == environment["TMPDIR"] == str(boundary.temporary)
    assert environment["HTTPS_PROXY"] == "http://127.0.0.1:4711"

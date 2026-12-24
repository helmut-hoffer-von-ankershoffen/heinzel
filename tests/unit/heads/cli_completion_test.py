"""`hz --install-completion` removes the completion that an earlier hz installed for `python -m heinzel`, only that."""

from pathlib import Path

import pytest

from heinzel.heads.cli._completion import remove_old

pytestmark = pytest.mark.unit

REQUEST = "_PYTHON _M HEINZEL_COMPLETE=complete_"
OLD = {
    ".bash_completions/python -m heinzel.sh": f"_python_mheinzel_completion() {{ env {REQUEST}bash $1; }}\n",
    ".zfunc/_python -m heinzel": f"#compdef python -m heinzel\n_python_mheinzel_completion() {{ env {REQUEST}zsh }}\n",
    ".config/fish/completions/python -m heinzel.fish": f"complete --command python -m heinzel ({REQUEST}fish)\n",
    ".zcompdump": "#files: 967\tversion: 5.9\n'python' '_python -m heinzel'\n",
}
"""The files that hz 0.9.98 wrote, shortened, and zsh's index of them."""


@pytest.fixture
def home(tmp_path: Path) -> Path:
    for name, text in OLD.items():
        put(tmp_path / name, text)
    return tmp_path


def put(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode())


def test_the_old_completion_goes_with_its_line_and_is_named(home):
    mine = "\r\nalias ll='ls -l'\n\nsource '/opt/python -m heinzel.sh'\n# source nothing"
    put(home / ".bashrc", f"export A=1\nsource '{home}/.bash_completions/python -m heinzel.sh'\n{mine}")
    assert remove_old(home) == ([*(f"~/{name}" for name in OLD), "its line in ~/.bashrc"], [])
    assert not [name for name in OLD if (home / name).exists()]
    assert (home / ".bashrc").read_bytes().decode() == f"export A=1\n{mine}"
    assert remove_old(home) == ([], [])


def test_what_is_not_ours_stays(tmp_path):
    others = {
        ".bash_completions/python -m heinzel.sh": "complete -W 'my own words' heinzel\n",
        ".bash_completions/python.sh": f"# {REQUEST}\n",
        ".bash_completions/hz.sh": "_HZ_COMPLETE=complete_bash\n",
        ".bashrc": f"source '{tmp_path}/.bash_completions/python -m heinzel.sh'\n",
        ".zfunc/_python": "#compdef python\n",
        ".zcompdump": "#files: 966\tversion: 5.9\n'python' '_python'\n",
        ".zshrc": "fpath+=~/.zfunc; autoload -Uz compinit; compinit\n",
    }
    for name, text in others.items():
        put(tmp_path / name, text)
    assert remove_old(tmp_path) == ([], [])
    assert {name: (tmp_path / name).read_bytes().decode() for name in others} == others


def test_what_cannot_be_read_or_removed_is_said_and_the_rest_goes(home):
    folder, unread = home / ".zfunc", home / ".bash_completions/python -m heinzel.sh"
    put(home / ".bashrc", f"source '{unread}'\n")
    folder.chmod(0o500)
    unread.chmod(0)
    try:
        removed, left = remove_old(home)
    finally:
        folder.chmod(0o700)
    assert removed == ["~/.config/fish/completions/python -m heinzel.fish", "~/.zcompdump"]
    assert left == [
        f"~/{unread.relative_to(home)} (Permission denied)",
        "~/.zfunc/_python -m heinzel (Permission denied)",
    ]

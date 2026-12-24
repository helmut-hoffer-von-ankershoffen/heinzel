"""`hz --install-completion` ends the completion that an earlier hz installed for `python -m heinzel`, only that."""

import subprocess
import sys
from pathlib import Path

import pytest

from heinzel.heads.cli._completion import EMPTIED, _then_tidy, end_old
from heinzel.testing import process_hang

pytestmark = pytest.mark.unit

REQUEST = "_PYTHON _M HEINZEL_COMPLETE=complete_"
BASH, ZSH, FISH = (
    ".bash_completions/python -m heinzel.sh",
    ".zfunc/_python -m heinzel",
    ".config/fish/completions/python -m heinzel.fish",
)
OLD = {
    BASH: f"""_python_mheinzel_completion() {{
    COMPREPLY=( $( env COMP_WORDS="${{COMP_WORDS[*]}}" {REQUEST}bash $1 ) )
}}

complete -o default -F _python_mheinzel_completion python -m heinzel""",
    ZSH: f"#compdef python -m heinzel\n_python_mheinzel_completion() {{ env {REQUEST}zsh }}\n",
    FISH: f"complete --command python -m heinzel ({REQUEST}fish)\n",
}
"""The files that hz 0.9.98 wrote, shortened."""
BASHRC = {
    "as an earlier hz wrote it": "\n{line}\n",
    "in a condition": "if [ -d ~/.bash_completions ]; then\n  {line}\nfi\n",
    "after a condition that does not hold": "[ -d ~/nothing ] && \\\n{line}\n",
    "with something after it": "{line}  # hz\n",
}


@pytest.fixture
def home(tmp_path: Path) -> Path:
    for name, text in OLD.items():
        put(tmp_path / name, text)
    return tmp_path


def put(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode())


def new_bash(home: Path) -> tuple[list[str], str]:
    """What a new bash completes and has set after reading `.bashrc`, and what it complains about."""
    ask = "source ~/.bashrc; echo below=$BELOW; complete -p python 2>/dev/null; true"
    done = subprocess.run(
        ["/bin/bash", "-c", ask], env={"HOME": str(home), "PATH": "/usr/bin:/bin"}, capture_output=True, text=True,
        check=True,
        timeout=process_hang(),
    )  # fmt: skip
    return done.stdout.splitlines(), done.stderr


@pytest.mark.parametrize("form", BASHRC)
def test_a_new_bash_reads_all_of_bashrc_and_leaves_python_alone(home, form):
    """hz's line may stand in something of the person's own, so not even the line is taken out."""
    text = BASHRC[form].format(line=f"source '{home / BASH}'") + "BELOW=read\n"
    put(home / ".bashrc", text)
    completed = [] if "not hold" in form else ["complete -o default -F _python_mheinzel_completion python"]
    assert new_bash(home) == (["below=read", *completed], "")
    end_old(home)
    assert new_bash(home) == (["below=read"], "")
    assert (home / ".bashrc").read_bytes().decode() == text


def test_the_old_completion_ends_once_and_only_its_own_files_change(home):
    others = {
        ".bashrc": f"source '{home / BASH}'\n",
        ".zcompdump": "#files: 967\tversion: 5.9\n'python' '_python -m heinzel'\n",
        ".zshrc": "fpath+=~/.zfunc; autoload -Uz compinit; compinit\n",
        ".bash_completions/python.sh": f"# {REQUEST}\n",
        ".zfunc/_python": "#compdef python\n",
    }
    for name, text in others.items():
        put(home / name, text)
        (home / name).chmod(0o400)
    assert end_old(home) == ([f"emptied ~/{BASH}", f"emptied ~/{ZSH}", f"removed ~/{FISH}"], [])
    assert {name: (home / name).read_bytes().decode() for name in others} == others
    assert [(home / name).read_bytes() for name in (BASH, ZSH)] == [EMPTIED, EMPTIED]
    assert not (home / FISH).exists()
    assert end_old(home) == ([], [])


def test_a_file_of_the_old_name_with_something_else_in_it_stays(tmp_path):
    for name in OLD:
        put(tmp_path / name, "complete -W 'my own words' heinzel\n")
    assert end_old(tmp_path) == ([], [])
    assert {(tmp_path / name).read_bytes() for name in OLD} == {b"complete -W 'my own words' heinzel\n"}


def _said(home, monkeypatch, capsys):
    monkeypatch.setenv("HOME", str(home))
    with pytest.raises(SystemExit):
        _then_tidy(sys.exit)(0)
    return capsys.readouterr()


def test_one_line_says_what_was_done(home, monkeypatch, capsys):
    done = f"emptied ~/{BASH}, emptied ~/{ZSH}, removed ~/{FISH}."
    line = "A line in ~/.bashrc that loads the emptied file does no harm."
    said = f"Ended the completion an earlier hz installed for python by mistake: {done} {line}\n"
    assert _said(home, monkeypatch, capsys) == (said, "")
    assert _said(home, monkeypatch, capsys) == ("", "")


def test_another_line_names_what_could_not_be_changed(home, monkeypatch, capsys):
    (home / BASH).chmod(0)
    (home / ZSH).chmod(0o400)
    assert _said(home, monkeypatch, capsys) == (
        f"Ended the completion an earlier hz installed for python by mistake: removed ~/{FISH}.\n",
        f"An earlier hz may have left something in: ~/{BASH} (Permission denied), ~/{ZSH} (Permission denied)\n",
    )

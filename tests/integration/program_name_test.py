"""hz is `hz` in completion, help and errors, though its launcher starts it as `python -m heinzel`.

Only the installed command shows this: Typer's `CliRunner` names the program itself.
"""

import os
import pty
import re
import select
import subprocess
import sys
import time
from pathlib import Path

import pytest

from heinzel.testing import process_hang

pytestmark = pytest.mark.integration

HZ = Path(sys.executable).with_name("hz")
REQUESTS = {
    "bash": {"COMP_WORDS": "hz sys", "COMP_CWORD": "1"},
    "zsh": {"_TYPER_COMPLETE_ARGS": "hz sys"},
    "fish": {"_TYPER_COMPLETE_ARGS": "hz sys", "_TYPER_COMPLETE_FISH_ACTION": "get-args"},
}
"""What each shell sets for hz when a person presses Tab after `hz sys`, besides `_HZ_COMPLETE`."""
ANSWERS = {"bash": "system", "zsh": '_arguments \'*: :(("system":"', "fish": "system\t"}


@pytest.fixture(autouse=True)
def only_core(monkeypatch):
    monkeypatch.setenv("HZ_PLUGINS_ENABLED", "false")


def hz(*arguments: str, **variables: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [str(HZ), *arguments], env={**os.environ, **variables}, capture_output=True, text=True, check=False,
        timeout=process_hang(),
    )  # fmt: skip


@pytest.mark.parametrize("shell", REQUESTS)
def test_a_shell_that_completes_hz_gets_its_commands(shell):
    request = {"_HZ_COMPLETE": f"complete_{shell}", **REQUESTS[shell]}
    answer = hz(**request)
    assert answer.stdout.startswith(ANSWERS[shell]), answer.stdout + answer.stderr
    assert len(answer.stdout.splitlines()) == 1, "only `system` begins with sys"

    # What `hz --install-completion` gives the shell sends exactly that request, and for `hz`.
    script = hz("--show-completion", shell, _TYPER_COMPLETE_TEST_DISABLE_SHELL_DETECTION="1").stdout
    assert f"_HZ_COMPLETE=complete_{shell}" in script
    assert all(f"{name}=" in script for name in request), script
    registered = {"bash": "complete -o default -F _hz_completion hz", "zsh": "compdef _hz_completion hz"}
    assert registered.get(shell, "complete --command hz ") in script


def zsh(*arguments: str, settings: Path | None = None, **streams: int) -> subprocess.Popen[bytes]:
    """A new shell that reads the files hz writes to and none of the computer's."""
    environment = {**os.environ, "PATH": f"{HZ.parent}:/usr/bin:/bin", "TERM": "xterm", "PS1": "ready> "}
    environment.pop("ZDOTDIR", None)
    if settings is not None:
        environment["ZDOTDIR"] = str(settings)
    return subprocess.Popen(["/bin/zsh", "-d", "-i", *arguments], env=environment, start_new_session=True, **streams)


def read_until(terminal: int, text: str) -> str:
    """What the terminal shows up to `text`, or all of it when `text` does not come in time."""
    shown, end = b"", time.monotonic() + process_hang()
    while text not in (plain := re.sub(r"\x1b[\[(][0-9;?]*[A-Za-z]", "", shown.decode(errors="replace"))):
        if not select.select([terminal], [], [], max(0, end - time.monotonic()))[0]:
            break
        shown += os.read(terminal, 65536)
    return plain


COMPINIT = "fpath+=~/.zfunc; autoload -Uz compinit; compinit"
"""The line that the installation adds to `~/.zshrc` where it is missing."""


@pytest.mark.skipif(sys.platform != "darwin", reason="the Linux runners have no zsh")
@pytest.mark.parametrize(
    ("settings", "line", "index"),
    [
        (".", COMPINIT, ".zcompdump"),
        ("zsh", COMPINIT, "zsh/.zcompdump"),  # ZDOTDIR
        (".", f"{COMPINIT} -d ~/cache/zcompdump", "cache/zcompdump"),
    ],
)
def test_the_first_tab_in_a_new_zsh_completes_hz_also_where_an_earlier_hz_installed_its_own(settings, line, index):
    """That one completed `python -m heinzel`, and zsh keeps it in an index until the number of files changes."""
    home = Path.home()
    folder = None if settings == "." else home / settings
    for name in (".zfunc", "cache", settings):
        (home / name).mkdir(exist_ok=True)
    old = home / ".zfunc" / "_python -m heinzel"
    old.write_text(
        "#compdef python -m heinzel\n_old() { eval $(env _PYTHON _M HEINZEL_COMPLETE=complete_zsh python) }\n"
    )
    (home / settings / ".zshrc").write_text(f"{line}\n")
    assert zsh("-c", "exit", settings=folder).wait(process_hang()) == 0
    kept = (home / index).read_bytes()
    assert old.name.encode() in kept

    done = hz("--install-completion", "zsh", _TYPER_COMPLETE_TEST_DISABLE_SHELL_DETECTION="1")
    said = "Ended the completion an earlier hz installed for python by mistake: emptied ~/.zfunc/_python -m heinzel.\n"
    assert done.stdout.endswith(said), done.stdout + done.stderr
    assert (home / index).read_bytes() == kept, "zsh renews its index itself"

    terminal, inside = pty.openpty()
    with zsh(settings=folder, stdin=inside, stdout=inside, stderr=inside) as shell:
        try:
            read_until(terminal, "ready> ")
            os.write(terminal, b"hz system d\t")
            assert "hz system doctor" in read_until(terminal, "octor").replace("\b", "")
        finally:
            shell.kill()
            os.close(inside)
    os.close(terminal)
    assert old.name.encode() not in (home / index).read_bytes()


def test_an_installation_for_another_shell_never_touches_bashrc():
    """Not even where a write breaks off, here at 4 KB: a line in a condition or in a protected file stays, too."""
    home = Path.home()
    script = home / ".bash_completions" / "python -m heinzel.sh"
    script.parent.mkdir()
    script.write_text("complete -W '_PYTHON _M HEINZEL_COMPLETE=complete_bash' python\n")
    text = f"if [ -d ~ ]; then\n  source '{script}'\nfi\n" + "# mine\n" * 2000 + "BELOW=read\n"
    (home / ".bashrc").write_text(text)

    limited = ["/bin/bash", "-c", 'ulimit -f 4 && exec "$@"', "limited", str(HZ), "--install-completion", "fish"]
    environment = {**os.environ, "_TYPER_COMPLETE_TEST_DISABLE_SHELL_DETECTION": "1"}
    environment.pop("COVERAGE_PROCESS_CONFIG", None)  # the limit would cut off this process's coverage data, too
    done = subprocess.run(limited, env=environment, capture_output=True, text=True, check=False, timeout=process_hang())
    assert "emptied ~/.bash_completions/python -m heinzel.sh" in done.stdout, done.stdout + done.stderr
    assert (home / ".bashrc").read_text() == text

    asked = ["/bin/bash", "-c", "source ~/.bashrc; echo below=$BELOW; complete -p python 2>/dev/null; true"]
    new = subprocess.run(asked, capture_output=True, text=True, check=True, timeout=process_hang())
    assert (new.stdout, new.stderr) == ("below=read\n", "")


def test_a_mistake_names_the_command_that_was_typed():
    wrong = hz("system", "inof")
    assert wrong.returncode == 2
    assert "Usage: hz system [OPTIONS] COMMAND" in wrong.stderr
    assert "Try 'hz system -h' for help." in wrong.stderr
    assert "python" not in wrong.stderr

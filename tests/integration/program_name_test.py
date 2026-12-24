"""hz is `hz` in completion, help and errors, though its launcher starts it as `python -m heinzel`.

Only the installed command shows this: Typer's `CliRunner` names the program itself.
"""

import os
import subprocess
import sys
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


def test_a_mistake_names_the_command_that_was_typed():
    wrong = hz("system", "inof")
    assert wrong.returncode == 2
    assert "Usage: hz system [OPTIONS] COMMAND" in wrong.stderr
    assert "Try 'hz system -h' for help." in wrong.stderr
    assert "python" not in wrong.stderr

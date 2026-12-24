"""Shell completion where Typer's own falls short: zsh's first Tab, and what an earlier hz installed for `python`.

An earlier hz installed its completion as that of `python -m heinzel`. Shells took this as three commands and asked hz
whenever a person completed `python`; for `hz` nothing was installed.
"""

import os
from collections.abc import Callable
from functools import partial
from pathlib import Path
from typing import Any

import typer
from typer import _completion_shared
from typer.core import TyperGroup

ZSH = """
#compdef %(prog_name)s

%(complete_func)s() {
  eval $(env _TYPER_COMPLETE_ARGS="${words[1,$CURRENT]}" %(autocomplete_var)s=complete_zsh %(prog_name)s)
}

compdef %(complete_func)s %(prog_name)s

# zsh reads this file only at the first Tab after `%(prog_name)s`, as the function _%(prog_name)s: answer that Tab too.
if [ "$funcstack[1]" = "_%(prog_name)s" ]; then
  %(complete_func)s "$@"
fi
"""
"""Typer's script for zsh, which ends after `compdef`: the first Tab in each new terminal did nothing."""

OLD = "python -m heinzel"
"""The command for which an earlier hz installed completion."""
_OLD_REQUEST = b"_PYTHON _M HEINZEL_COMPLETE="
"""What only that hz's scripts contain."""


def prepare(root: TyperGroup) -> None:
    """Let `--show-completion` and `--install-completion` of the root command use the script above and tidy up."""
    # Typer has no public way to give it a script; without this name it installs its own.
    getattr(_completion_shared, "_completion_scripts", {})["zsh"] = ZSH
    for option in root.params:
        if option.name == "install_completion" and option.callback is not None:
            option.callback = _then_tidy(option.callback)


def _then_tidy(install: Callable[..., Any]) -> Callable[..., Any]:
    """Typer's installation, which ends the process when it is done, and then the end of the old one."""

    def callback(*arguments: Any) -> Any:  # noqa: ANN401 - as Typer's
        try:
            return install(*arguments)
        except SystemExit:
            removed, left = remove_old(Path.home())
            if removed:
                typer.echo(f"Removed what an earlier hz had installed for python by mistake: {', '.join(removed)}")
            if left:
                typer.echo(f"An earlier hz may have left something in: {', '.join(left)}", err=True)
            raise

    return callback


def remove_old(home: Path) -> tuple[list[str], list[str]]:
    """Remove the completion of `python -m heinzel` in `home`, only what is ours beyond doubt.

    zsh keeps an index of its completions and writes it anew only when their number changes. One goes and one comes, so
    an index that names the old one goes too.

    Returns:
        The names of what is gone, and of what could not be read or changed, with the reason.
    """
    script = home / ".bash_completions" / f"{OLD}.sh"
    line = f"source '{script}'".encode()
    changes: list[tuple[Path, str, Callable[[Path], bool]]] = [
        *((path, "", partial(_remove_with, _OLD_REQUEST)) for path in (script, home / ".zfunc" / f"_{OLD}")),
        (home / ".config/fish/completions" / f"{OLD}.fish", "", partial(_remove_with, _OLD_REQUEST)),
        *((path, "", partial(_remove_with, f"_{OLD}".encode())) for path in sorted(home.glob(".zcompdump*"))),
        (home / ".bashrc", "its line in ", lambda path: not os.path.lexists(script) and _drop_line(line, path)),
    ]
    removed: list[str] = []
    left: list[str] = []
    for path, what, change in changes:
        name = f"{what}~/{path.relative_to(home)}"
        try:
            if os.path.lexists(path) and change(path):
                removed.append(name)
        except OSError as exc:
            left.append(f"{name} ({exc.strerror})")
    return removed, left


def _remove_with(text: bytes, path: Path) -> bool:
    """Whether the file held `text` and is gone now."""
    ours = text in path.read_bytes()
    if ours:
        path.unlink()
    return ours


def _drop_line(line: bytes, path: Path) -> bool:
    """Whether `line` was in the file and is out of it now; every other byte stays."""
    before = path.read_bytes()
    kept = b"".join(each for each in before.splitlines(keepends=True) if each.strip() != line)
    if kept != before:
        path.write_bytes(kept)
    return kept != before

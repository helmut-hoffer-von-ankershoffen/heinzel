"""Shell completion where Typer's own falls short: zsh's first Tab, and what an earlier hz installed for `python`.

Also the words that a shell completes, which decide whether the answer needs the plugins.

An earlier hz installed its completion as that of `python -m heinzel`. Shells took this as three commands and asked hz
whenever a person completed `python`; for `hz` nothing was installed.
"""

import os
from collections.abc import Callable
from pathlib import Path
from typing import Any

import typer
from typer import _completion_shared
from typer.core import TyperGroup

VARIABLE = "_HZ_COMPLETE"
"""What a shell sets to ask for a completion instead of running a command."""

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
EMPTIED = b"# Emptied by hz: an earlier hz completed python here by mistake. You can delete this file.\n"


def prepare(root: TyperGroup) -> None:
    """Let `--show-completion` and `--install-completion` of the root command use the script above and tidy up."""
    # Typer has no public way to give it a script; without this name it installs its own.
    getattr(_completion_shared, "_completion_scripts", {})["zsh"] = ZSH
    for option in root.params:
        if option.name == "install_completion" and option.callback is not None:
            option.callback = _then_tidy(option.callback)


def typed_words() -> list[str]:
    """The words before the one that the shell asks to complete; none if it asks for something else or says it oddly.

    None too with a Typer that keeps its shells elsewhere: every plugin is loaded then, which costs time, not the Tab.
    """
    try:
        from typer import _completion_classes  # noqa: PLC0415 - private to Typer, as the next
        from typer._click.shell_completion import get_completion_class  # noqa: PLC0415 - as above
    except ImportError:
        return []
    instruction, _, shell = os.environ.get(VARIABLE, "").partition("_")
    _completion_classes.completion_init()
    asked = get_completion_class(shell) if instruction == "complete" else None
    if asked is None:
        return []
    try:
        return asked(TyperGroup(), {}, "hz", VARIABLE).get_completion_args()[0]
    except (KeyError, ValueError):  # Typer says so itself when it answers
        return []


def _then_tidy(install: Callable[..., Any]) -> Callable[..., Any]:
    """Typer's installation, which ends the process when it is done, and then the end of the old one."""

    def callback(*arguments: Any) -> Any:  # noqa: ANN401 - as Typer's
        try:
            return install(*arguments)
        except SystemExit:
            done, left = end_old(Path.home())
            if done:
                line = (
                    " A line in ~/.bashrc that loads the emptied file does no harm."
                    if ".bash_completions" in done[0]
                    else ""
                )
                typer.echo(
                    f"Ended the completion an earlier hz installed for python by mistake: {', '.join(done)}.{line}"
                )
            if left:
                typer.echo(f"An earlier hz may have left something in: {', '.join(left)}", err=True)
            raise

    return callback


def end_old(home: Path) -> tuple[list[str], list[str]]:
    """End the completion of `python -m heinzel` in `home`; only files that an earlier hz wrote are changed.

    bash and zsh are told elsewhere to load theirs, by a line in `.bashrc`, which may stand in a condition of the
    person's own, and by zsh's index. So these two files are emptied and stay. zsh also renews its index, wherever that
    is, only when the number of files changes: hz's new one must come on top.

    Returns:
        What was done to which file, and which could not be read or changed, with the reason.
    """
    changes: list[tuple[Path, str, Callable[[Path], object]]] = [
        (home / ".bash_completions" / f"{OLD}.sh", "emptied", _empty),
        (home / ".zfunc" / f"_{OLD}", "emptied", _empty),
        (home / ".config/fish/completions" / f"{OLD}.fish", "removed", Path.unlink),
    ]
    done: list[str] = []
    left: list[str] = []
    for path, what, change in changes:
        name = f"~/{path.relative_to(home)}"
        try:
            if os.path.lexists(path) and _OLD_REQUEST in path.read_bytes():
                change(path)
                done.append(f"{what} {name}")
        except OSError as exc:
            left.append(f"{name} ({exc.strerror})")
    return done, left


def _empty(path: Path) -> None:
    path.write_bytes(EMPTIED)

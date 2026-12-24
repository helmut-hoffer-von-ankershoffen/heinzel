"""Shell completion where Typer's own falls short: the first Tab in a new zsh."""

from typer import _completion_shared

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


def prepare() -> None:
    """Let `--show-completion` and `--install-completion` use the script above."""
    # Typer has no public way to give it a script; without this name it installs its own.
    getattr(_completion_shared, "_completion_scripts", {})["zsh"] = ZSH

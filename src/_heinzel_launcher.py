"""Enter the selected SDK in isolated Python mode before importing the application namespace."""

import contextlib
import os
import pathlib
import sys
from pathlib import Path


def _leave_missing_folder() -> None:
    """Go on from the home folder when the current one was deleted: neither hz nor a program it starts can run there."""
    try:
        pathlib.Path.cwd()
    except FileNotFoundError:
        with contextlib.suppress(OSError, RuntimeError):
            os.chdir(Path.home())
            sys.stderr.write("The current folder no longer exists, so hz runs from your home folder.\n")


def _launch(module: str) -> None:
    _leave_missing_folder()
    environment = {key: value for key, value in os.environ.items() if key not in {"PYTHONPATH", "PYTHONHOME"}}
    flags = ["-I", "-B"] if sys.dont_write_bytecode else ["-I"]
    if sys.pycache_prefix:  # -I drops PYTHONPYCACHEPREFIX: a supervised server's `hz` must not compile into the tool
        flags += ["-X", f"pycache_prefix={sys.pycache_prefix}"]
    os.execve(  # noqa: S606 - selected interpreter, isolated module and argument vector; no shell
        sys.executable,
        [sys.executable, *flags, "-m", module, *sys.argv[1:]],
        environment,
    )


def main() -> None:
    """Open the selected app launcher without importing a checkout from the caller's Python path."""
    _launch("heinzel.heads.bootstrap")


def cli() -> None:
    """Run the independently usable CLI in the selected SDK's interpreter."""
    _launch("heinzel")


def install() -> None:
    """Run the selected SDK's verified standard installer."""
    _launch("heinzel.heads.install")

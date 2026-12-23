"""What Python itself writes beside unchanged sources: never a change of an installation (ADR 0108).

Any process that imports a module for the first time compiles it and leaves the result in `__pycache__`: a job, a `hz`
call, the web server. Right after an update that happens every few seconds, for minutes. Python writes each file under
a name of its own first, `x.cpython-315.pyc.4571828`, and then moves it to its place.
"""

import errno
import os
import re
import shutil
import subprocess
import sys
import time
from collections.abc import Callable, Iterable, MutableMapping
from pathlib import Path, PurePosixPath
from typing import Protocol

CACHE = "__pycache__"


def web_cache(cache_dir: Path) -> Path:
    """Where the web server and the daemon keep their compiled modules: never in the tool they outlive (qqnoi)."""
    return cache_dir.expanduser().absolute() / "pycache"


class Interpreter(Protocol):
    """Where an interpreter writes compiled modules: `sys` itself, or a fake in tests."""

    pycache_prefix: str | None


PYCACHE = "PYTHONPYCACHEPREFIX"
"""Where Python keeps compiled modules; a service's restart exec and the children it starts inherit it."""


def keep_bytecode_in_cache(cache_dir: Path, process: Interpreter, environ: MutableMapping[str, str]) -> Path:
    """Write this process's compiled modules under `cache_dir`, never into the installed tool (qqnoi).

    The web server and the daemon keep running while the tool is replaced. Their first import of a module writes that
    module's `__pycache__` into the tool's `lib`, and makes the folders above anew; `uv tool install --force`, typed by
    a person, then fails to remove the folder ("Directory not empty") and leaves half a tool. From here on this process
    writes its bytecode under the cache folder; the restart exec and every child take the folder from the environment
    (the launcher's isolated `-I` start ignores it, so this sets it itself).
    """
    folder = web_cache(cache_dir)
    process.pycache_prefix = str(folder)
    environ[PYCACHE] = str(folder)
    return folder


class _Settings(Protocol):
    @property
    def cache_dir(self) -> Path: ...


class Booted(Protocol):
    """A kernel, for its settings alone: they are read only where the folder is moved."""

    @property
    def settings(self) -> _Settings:
        """The settings that name the cache folder."""
        ...


def keep_out_of_tool(kernel: Booted) -> None:
    """`keep_bytecode_in_cache` for a server that a person or an agent starts, if uv may replace its files.

    `hz ui` in a terminal and the MCP server of Claude or Codex run for days as well. Nothing changes in a checkout, nor
    for one that hz itself started: it has its folder already, and an update's trial start would compile everything
    anew into a cache folder that is thrown away.
    """
    if sys.pycache_prefix is None and (Path(sys.prefix) / "uv-receipt.toml").is_file():
        keep_bytecode_in_cache(kernel.settings.cache_dir, sys, os.environ)


_COMPILED = (".pyc", ".pyo")
_WRITTEN = re.compile(r".+\.py[co](\.\d+)?")
AGAIN = (0.2, 1.0, 3.0)
"""Seconds before each further run of a uv command that stumbled over a folder which was filled meanwhile."""
_IN_THE_WAY = re.compile(r"failed to remove directory\s+`([^`]+)`:\s+Directory not empty")


def is_bytecode(folder: str, name: str) -> bool:
    """Whether `name` in `folder` is what Python writes by itself: compiled code, or the file it writes it into first.

    Only in a `__pycache__`. Python loads a compiled file anywhere else as a module of its own, without a source, and
    never writes one there: it counts like every other file.
    """
    return PurePosixPath(folder).name == CACHE and _WRITTEN.fullmatch(name) is not None


def same_entries(directory: int, names: Iterable[str], ignored: Callable[[str], bool]) -> bool:
    """Whether the open `directory` still has exactly the entries `names`, apart from the `ignored` ones.

    A `__pycache__` may have come or gone: whoever compares two reads walks a new one in the second.
    """
    with os.scandir(directory) as scan:
        now = sorted(e.name for e in scan if e.name != CACHE or not e.is_dir(follow_symlinks=False))
    return [n for n in names if n != CACHE and not ignored(n)] == [n for n in now if not ignored(n)]


def copy_installed(source: Path, target: Path) -> None:
    """Copy a folder of an installation others run from, links as links; bytecode as far as it is there.

    Compiled code comes along, so that what is put back starts as fast as before. But it may go or be replaced at any
    moment, and a copy that misses some is complete all the same.

    Raises:
        shutil.Error: If anything else could not be copied.
    """
    try:
        shutil.copytree(source, target, symlinks=True, ignore=_unfinished)
    except shutil.Error as exc:
        failed: list[tuple[str, str, str]] = [item for item in exc.args[0] if not _gone_bytecode(*item)]
        if failed:
            raise shutil.Error(failed) from exc


def _unfinished(folder: str, names: Iterable[str]) -> set[str]:
    return {name for name in names if not name.endswith(_COMPILED) and is_bytecode(folder, name)}


def _gone_bytecode(source: str, _target: str, why: str) -> bool:
    """Whether bytecode was gone when it was to be copied; by now it may be there again."""
    path = Path(source)
    compiled = path.name == CACHE or is_bytecode(str(path.parent), path.name)
    return compiled and str(why).startswith(f"[Errno {errno.ENOENT}]")


def without_bytecode(folder: str, names: Iterable[str]) -> set[str]:
    """For `shutil.copytree`: every trace of compiled code, wherever it lies."""
    del folder
    return {name for name in names if name == CACHE or name.endswith(_COMPILED)}


def undisturbed(run: Callable[[], subprocess.CompletedProcess[str]], tool: Path) -> subprocess.CompletedProcess[str]:
    """`run`, a uv command that changes the folder `tool`; again, a few times, when a folder in it was filled again.

    uv empties a folder and then removes it. A process that imports from it between the two makes uv give up half way
    ("Directory not empty"): it writes compiled code into a `__pycache__`, and makes the folders above anew if they
    are gone already. The same command finishes what is left.
    """
    result = run()
    for wait in AGAIN:
        if result.returncode == 0 or not _filled_again(result.stderr or "", tool):
            break
        time.sleep(wait)
        result = run()
    return result


def _filled_again(said: str, tool: Path) -> bool:
    """Whether uv gave up over a folder of the tool that wasn't empty; nobody but hz's own processes fills one."""
    found = _IN_THE_WAY.search(said)
    if found is None:
        return False
    folder = " ".join(line.strip() for line in found[1].splitlines())  # uv wraps a long path at its spaces
    return Path(os.path.realpath(folder)).is_relative_to(os.path.realpath(tool))


def clear_bytecode_only(folder: Path) -> bool:
    """Remove `folder` if nothing but compiled code is in it, and say so.

    A process that had read a source before the folder it lies in moved away makes that folder again for its bytecode.
    """
    if folder.is_symlink() or not folder.is_dir():
        return False
    for path in folder.rglob("*"):
        if path.is_symlink() or not (path.is_dir() or is_bytecode(str(path.parent), path.name)):
            return False
    shutil.rmtree(folder)
    return True

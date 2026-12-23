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
import time
from collections.abc import Callable, Iterable
from pathlib import Path, PurePosixPath

CACHE = "__pycache__"


def web_cache(cache_dir: Path) -> Path:
    """Where the supervised web server keeps its compiled modules: never in the tool it outlives (qqnoi)."""
    return cache_dir.expanduser().absolute() / "pycache"


_COMPILED = (".pyc", ".pyo")
_WRITTEN = re.compile(r".+\.py[co](\.\d+)?")
AGAIN = (0.2, 1.0, 3.0)
"""Seconds before each further run of a uv command that stumbled over bytecode."""
_IN_THE_WAY = re.compile(r"failed to remove directory\s+`[^`]*__pycache__`:\s+Directory not empty")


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


def undisturbed(run: Callable[[], subprocess.CompletedProcess[str]]) -> subprocess.CompletedProcess[str]:
    """`run`, a uv command; again, a few times, when only bytecode was in its way.

    uv empties a `__pycache__` and then removes it. A process that imports from it between the two makes uv give up
    half way ("Directory not empty"), and the same command finishes what is left.
    """
    result = run()
    for wait in AGAIN:
        if result.returncode == 0 or _IN_THE_WAY.search(result.stderr or "") is None:
            break
        time.sleep(wait)
        result = run()
    return result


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

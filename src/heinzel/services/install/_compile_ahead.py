"""Compile again, right after uv, what the version before had compiled (ADR 0116).

uv installs sources only. The first process that imports a module compiles it, and after an update the daemon, its
jobs and the web server all do that at once, at background priority: two minutes without a job on a busy Mac, for
seven seconds of work. So hz remembers which modules were compiled before the change and compiles those afterwards,
and every module that is new, with several processes and before the services start again.

It is only a head start. Nothing of the tool is imported for it, a module that can't be compiled is left out, and
after `SECONDS` or any failure the change goes on: Python compiles what is missing, as ever.

The supervised web server keeps its own compiled modules in the cache folder, not in the tool (`keep_bytecode_in_cache`
in the web head), so both places are looked after.
"""

import logging
import os
import re
import subprocess
import time
from collections.abc import Mapping
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

from heinzel.services.core._logging import log_event
from heinzel.services.install._bytecode import CACHE

log = logging.getLogger(__name__)

WORKERS = 4
"""How many processes compile side by side."""
SECONDS = 30.0
"""The longest it may hold up a change."""
_MODULE = re.compile(r"(.+)\.[a-z]+-\d+\.pyc")
_COMPILE = ("-I", "-S", "-X", "utf8", "-m", "compileall", "-q", "--invalidation-mode", "timestamp", "-i", "-")
"""Isolated and without site-packages: only Python's own library runs, whatever the tool contains."""


@dataclass(frozen=True, slots=True)
class Compiled:
    """The modules a tool had before a change, as paths in its library folder."""

    sources: frozenset[str]
    places: Mapping[Path | None, frozenset[str]]
    """The compiled ones by where the result lies: a cache folder, or None for `__pycache__` beside the source."""


def _library(prefix: Path) -> Path | None:
    found = list(prefix.glob("lib/python*/site-packages"))
    return found[0] if len(found) == 1 else None


def _sources(library: Path) -> set[str]:
    return {
        os.path.relpath(f"{folder}/{name}", library)
        for folder, _, names in os.walk(library)
        for name in names
        if name.endswith(".py")
    }


def _compiled(root: Path) -> set[str]:
    """The sources whose compiled form lies under `root`, for any Python: the change may bring another one."""
    found: set[str] = set()
    for folder, _, names in os.walk(root):
        relative = Path(os.path.relpath(folder, root))
        package = relative.parent if relative.name == CACHE else relative
        found.update(str(package / f"{match[1]}.py") for name in names if (match := _MODULE.fullmatch(name)))
    return found


def compiled_before(prefix: Path, cache: Path | None) -> Compiled | None:
    """What of the tool in `prefix` is compiled now, beside its sources and in `cache`; None when it can't be read."""
    try:
        library = _library(prefix)
        if library is None:
            return None
        places: dict[Path | None, frozenset[str]] = {None: frozenset(_compiled(library))}
        if cache is not None and (mirror := _mirror(cache, library)).is_dir():
            places[cache] = frozenset(_compiled(mirror))
        return Compiled(frozenset(_sources(library)), places)
    except OSError:
        return None


def _mirror(cache: Path, library: Path) -> Path:
    """Where Python keeps the compiled modules of `library` when `cache` is its cache folder."""
    return cache / library.relative_to(library.anchor)


def compile_ahead(prefix: Path, before: Compiled, *, seconds: float = SECONDS) -> None:
    """Compile what `before` names, and what is new since, as far as `seconds` go. Never raises over it."""
    started = time.monotonic()
    count, outcome = 0, "ok"
    try:
        library = _library(prefix)
        if library is None:
            return
        now = _sources(library)
        fresh = now - before.sources
        work: list[tuple[Path | None, list[str]]] = []
        for place, names in before.places.items():
            # What was used before comes first, should the time run out.
            files = [*sorted(names & now), *sorted(fresh - names)] if names else []
            count += len(files)
            work += [(place, files[share::WORKERS]) for share in range(WORKERS)]
        python = prefix / "bin" / "python"

        def compile_share(share: tuple[Path | None, list[str]]) -> None:
            place, files = share
            if files:
                _run(python, place, [library / name for name in files], started + seconds - time.monotonic())

        with ThreadPoolExecutor(WORKERS) as pool:
            list(pool.map(compile_share, work))
    except subprocess.TimeoutExpired:
        outcome = "stopped"
    except (OSError, RuntimeError, ValueError) as exc:
        outcome = type(exc).__name__
    took = round(time.monotonic() - started, 1)
    log_event(log, "install.modules.compiled", files=count, seconds=took, outcome=outcome)


def _run(python: Path, place: Path | None, files: list[Path], seconds: float) -> None:
    """Compile `files` in one process, which ends with its time.

    Raises:
        subprocess.TimeoutExpired: If the time is over; the process was stopped.
        OSError: If it can't be started.
    """
    where = () if place is None else ("-X", f"pycache_prefix={place}")
    subprocess.run(  # noqa: S603 - the tool's own interpreter and Python's own module
        [str(python), *where, *_COMPILE],
        input=b"".join(os.fsencode(path) + b"\n" for path in files if "\n" not in str(path)),
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        timeout=max(seconds, 0.0),
        check=False,  # a module that can't be compiled is left out
        env={},
    )

"""Of the packages behind an answer only what is used is loaded (PEP 810, as ADR 0174 does for hz's own modules).

Anthropic's client brings 2,400 modules, nearly all of them types of requests hz never makes, and Pydantic AI helpers
for terminals and other vendors. Loading all of it took the first answer after a start 2 s of processor time. A file
can say which of the imports at its top wait until a name is used, by `__lazy_modules__`; these packages don't say it
yet, so their loader says it for each of their files. The packages themselves stay as they are.

Only the releases that were tried, and their patches, load this way. Another one, a file that isn't plain source, or
one that fails while its imports wait is loaded as Python always does. Another release costs a second, so the log and
`hz system doctor` say it; a single file that failed is said in the log only. Only the version is compared: a file that
was changed within a tried release loads like the others.

Python's switch for the whole process is not used: while it is on, Python no longer asks the `__import__` a module was
given, which is how hz seals what a source-bound plugin may load (`kernel._source_loading`).

A file of its own, which no published hz has loaded (ADR 0180).
"""

import functools
import sys
from collections.abc import Sequence
from importlib.machinery import ModuleSpec, PathFinder, SourceFileLoader
from types import ModuleType
from typing import Final

TRIED: Final = {"anthropic": ("anthropic", "2.3"), "pydantic_ai": ("pydantic-ai-slim", "2.84")}
"""Each package's distribution, and the release of it the tests of hz ran with this way."""


def _installed(package: str) -> str:
    """The version of `package` that is installed here, empty if its record is missing or can't be read."""
    from importlib.metadata import version  # noqa: PLC0415 - only once an answer is prepared

    try:
        return version(TRIED[package][0])
    except Exception:  # noqa: BLE001 - whatever is odd about its record, the package loads as always
        return ""


def _is_whole(package: str) -> str | None:
    """Why all of `package` is loaded at once, in words; None if it loads lightly."""
    distribution, release = TRIED[package]
    installed = _installed(package)
    if installed.startswith(f"{release}."):
        return None
    return f"{distribution} {installed or 'of an unknown version'} is loaded whole: hz knows {release}"


def loaded_whole() -> list[str]:
    """What makes the first answer after a start slower here than it needs to be, one line for each package."""
    specs = {package: PathFinder.find_spec(package) for package in sorted(TRIED)}
    here = [package for package, spec in specs.items() if spec is not None and spec.has_location]  # no empty folder
    return [why for package in here if (why := _is_whole(package)) is not None]


@functools.cache
def _loads_lightly(package: str) -> bool:
    """Judged as the package's first file is asked for, and for all of its files alike."""
    if (why := _is_whole(package)) is not None:
        _log(why)
        return False
    return True


def _log(line: str) -> None:
    import logging  # noqa: PLC0415 - nearly never said, and hz's start waits for this file

    logging.getLogger(__name__).info(line)


class _Every:
    """Every import at the top of a file; those inside `try` and functions Python never lets wait."""

    def __contains__(self, name: object) -> bool:
        return True


class _LightLoader(SourceFileLoader):
    """Loads a file as Python does, with its imports waiting."""

    def exec_module(self, module: ModuleType) -> None:
        names = vars(module)
        names["__lazy_modules__"] = _Every()
        try:
            super().exec_module(module)
        except Exception:  # noqa: BLE001 - it needs its imports at once, or fails now as it always would
            names.pop("__lazy_modules__", None)
            super().exec_module(module)
            _log(f"{self.name} is loaded with all its imports: it failed while they waited")


class _LightFinder:
    """Finds the files of these packages where Python finds them, and leaves every other name to the next finder."""

    @staticmethod
    def find_spec(
        fullname: str, path: Sequence[str] | None = None, target: ModuleType | None = None
    ) -> ModuleSpec | None:
        package = fullname.partition(".")[0]
        if package not in TRIED:
            return None
        spec = PathFinder.find_spec(fullname, path, target)
        if spec is None or type(spec.loader) is not SourceFileLoader or not _loads_lightly(package):
            return None
        spec.loader = _LightLoader(spec.loader.name, spec.loader.path)
        return spec


def load_lightly() -> None:
    """Let the imports inside these packages wait, in whatever is loaded from now on."""
    if _LightFinder not in sys.meta_path:
        sys.meta_path.insert(0, _LightFinder)

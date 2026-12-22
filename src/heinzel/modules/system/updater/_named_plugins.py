"""Our own plugins as the signed channel file names them, so that nothing new costs no request per plugin.

The file says which version is the newest one that works with the hz the channel offers. While the installed one is that
version, the package index is not asked. For a newer one it is, as always: it says when the files were uploaded, and
they must hold the wheel the file names.
"""

from collections.abc import Callable, Mapping
from datetime import datetime

from packaging.version import InvalidVersion, Version

from heinzel.kernel import PluginRelease

type Named = Callable[[float], Mapping[str, tuple[str, str]]]
"""The plugins the file names, each with its version and its wheel's sha256."""


def latest(  # noqa: PLR0913, PLR0917 - what is known, then the two ways to ask the index
    named: tuple[str, str] | None,
    name: str,
    current: str | None,
    timeout: float,
    ask: Callable[[str, float], PluginRelease | None],
    files: Callable[[str, str, float], tuple[set[str], datetime | None]],
) -> PluginRelease | None:
    """The newest release of the plugin `name`; None when there is nothing newer than `current`."""
    if named is None or current is None:
        return ask(name, timeout)
    version, digest = named
    try:
        if Version(version) <= Version(current):
            return None
    except InvalidVersion:
        return ask(name, timeout)
    found = ask(name, timeout)
    if found is not None and found.version == version and digest not in files(name, version, timeout)[0]:
        return None  # the index has another wheel under that version
    return found

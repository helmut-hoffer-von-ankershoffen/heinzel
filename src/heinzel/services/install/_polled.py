"""Keep a costly answer about the installed tool for the views that ask every few seconds.

Verifying the installed tool hashes every one of its files: about 150 ms of CPU for the fingerprint and twice that for
the installed version. The web app asks for both every two or three seconds in each window, which alone kept a sixth of
a core busy per window. A polled view gets the last answer while the tool's folder looks as it did; whatever gates,
admits, installs or restarts verifies it anew and never reads this.

The signature sees what an install, upgrade, rollback or uninstall changes: the folder, the uv receipt, `pyvenv.cfg`,
the entry points and the interpreter link, `site-packages`, the `.pth` files and Heinzel's own package and metadata. An
in-place edit of a file inside a package (Heinzel's or a plugin's) or an interpreter replaced outside the folder leaves
it unchanged; such an edit is found only when the answer's lifetime ends.

What a running process asks over and over, for hours, is `checked_core_version`. It looks at every entry of the tool
each time, which costs about 70 ms, but reads the files again only when one of them is no longer the one this process
read.
"""

import contextlib
import threading
import time
from collections.abc import Callable
from pathlib import Path

from heinzel.services.install import _installation_continuity
from heinzel.services.install._installed_metadata import inspect_core_version
from heinzel.spec._errors import HeinzelError

type Signature = tuple[tuple[str, int, int, int, int], ...]


def signature(prefix: Path) -> Signature:
    """What an install, upgrade or uninstall changes in a tool folder, read with a handful of `stat` calls."""
    paths = [prefix, prefix / "uv-receipt.toml", prefix / "pyvenv.cfg"]
    links = [
        prefix / folder / name for folder in ("bin", "Scripts") for name in ("hz", "python", "hz.exe", "python.exe")
    ]
    paths += [prefix / "bin", prefix / "Scripts"]
    for site in (*prefix.glob("lib/python*/site-packages"), prefix / "Lib" / "site-packages"):
        paths += [site, site / "heinzel", *sorted(site.glob("*.pth"))]
        for metadata in sorted(site.glob("heinzel*.dist-info")):
            paths += [metadata, metadata / "METADATA", metadata / "RECORD"]
    found: list[tuple[str, int, int, int, int]] = []
    for path, follow in [*((path, True) for path in paths), *((link, False) for link in links)]:
        try:
            info = path.stat(follow_symlinks=follow)  # a link itself: a new interpreter link changes it
        except OSError:
            continue
        found.append((str(path), info.st_ino, info.st_mtime_ns, info.st_ctime_ns, info.st_size))
    return tuple(found)


class Polled[T]:
    """One answer about one tool folder, asked for again only after the folder changed or `lifetime` passed.

    Only an answer is kept. A refusal (the tool changes right now, its authority is in doubt) is never kept: the next
    call asks again, so a passing doubt ends with its cause and never outlives it.
    """

    def __init__(self, lifetime: float, clock: Callable[[], float] = time.time) -> None:
        """Keep an answer at most `lifetime` seconds, so an edit no signature sees is found then.

        The wall clock, not a monotonic one: a monotonic clock stands still while a Mac sleeps, so a kept answer would
        survive a sleep of any length. A clock set back counts as expired.
        """
        self._lifetime = lifetime
        self._clock = clock
        self._lock = threading.Lock()  # several windows ask at once: one verifies, the others take its answer
        self._kept: tuple[Signature, float, T] | None = None

    def get(self, prefix: Path, ask: Callable[[], T]) -> T:
        """The kept answer while `prefix` is unchanged and young enough, else what `ask` says now.

        Raises:
            HeinzelError: What `ask` refused now; a refusal is never kept.
            OSError: What `ask` could not read now; never kept either.
        """
        with self._lock:
            seen = signature(prefix)  # taken before asking: a change meanwhile is noticed by the next call
            kept = self._kept
            if kept is not None and kept[0] == seen and 0 <= self._clock() - kept[1] < self._lifetime:
                return kept[2]
            self._kept = None
            answer = ask()  # a refusal propagates to this caller only and leaves nothing kept
            self._kept = (seen, self._clock(), answer)
            return answer


class PolledViews:
    """The kept answers an `Installation` offers to views asked every few seconds; never to gate or admit a change."""

    prefix: Path
    _polled_version: Polled[str]
    _polled_fingerprint: Polled[str]

    def startup_fingerprint(self) -> str:
        """The installation's own verification; supplied by `Installation`."""
        raise NotImplementedError

    def installed_core_version(self) -> str:
        """The installation's own verification; supplied by `Installation`."""
        raise NotImplementedError

    def _continuity_authority(self) -> object:
        """The tool's authority; supplied by `Installation`."""
        raise NotImplementedError

    def _init_polled(self) -> None:
        self._polled_version = Polled[str](lifetime=300)
        self._polled_fingerprint = Polled[str](lifetime=10)

    def polled_fingerprint(self) -> str:
        """`startup_fingerprint` for a status that is shown; never to gate or admit a change.

        A changed file shows after ten seconds at most, one written through an open memory mapping once that is flushed.

        Raises:
            HeinzelError: If the installation cannot be inspected safely.
        """
        return self._polled_fingerprint.get(self.prefix, self._checked_fingerprint)

    def _checked_fingerprint(self) -> str:
        """`startup_fingerprint`, reading the files as `checked_core_version` does: once, and after one changed."""
        _installation_continuity.seen.add(self.prefix)
        read = _installation_continuity.settled.get(self.prefix)
        if read is not None and self._unchanged_since(read[0], read[1]):
            return read[2]
        return self.startup_fingerprint()

    def polled_core_version(self) -> str:
        """`installed_core_version` for a view that is asked every few seconds; never to start or change anything.

        Raises:
            HeinzelError: If the selected core or its local metadata cannot be verified.
        """
        return self._polled_version.get(self.prefix, self.checked_core_version)

    def checked_core_version(self) -> str:
        """`installed_core_version` for a process that asks for as long as it runs.

        The files are read when this process has not read them yet, and again when one of them is another one now, by
        its inode, size or timestamps; never trusted or read again for their age. Every call goes over all entries
        with the refusals of a whole read, and takes the version from its file. So what is missing, added, replaced,
        edited or unsafe is found by the same call as if it had read everything.

        Raises:
            HeinzelError: If the selected core or its local metadata cannot be verified.
        """
        _installation_continuity.seen.add(self.prefix)  # the next whole read is kept: two walks enclose it
        read = _installation_continuity.settled.get(self.prefix)
        if read is not None:
            with contextlib.suppress(HeinzelError):  # the whole read says what is wrong
                version = inspect_core_version(self.prefix)
                if self._unchanged_since(read[0], read[1]):  # looked at last: nothing changed while it was read
                    return version
        return self.installed_core_version()

    def _unchanged_since(self, target: object, walk: str) -> bool:
        """Whether authority and entries are those of that whole read; in any doubt the files are read again."""
        try:
            _installation_continuity.physical(self.prefix, private=True)
            now = _installation_continuity.metadata(self.prefix)
            return now is not None and now[0] == walk and self._continuity_authority() == target
        except (HeinzelError, OSError, ValueError):
            return False

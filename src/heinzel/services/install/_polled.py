"""Keep a costly answer about the installed tool for the views that ask every few seconds.

Verifying the installed tool hashes every one of its files: about 150 ms of CPU for the fingerprint and twice that for
the installed version. The web app asks for both every two or three seconds in each window, which alone kept a sixth of
a core busy per window. A polled view gets the last answer while the tool's folder looks as it did; whatever changes
the installation verifies it anew and never reads this.
"""

import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import cast

from heinzel.spec._errors import HeinzelError

type Signature = tuple[tuple[str, int, int, int, int], ...]


def signature(prefix: Path) -> Signature:
    """What an install, upgrade or uninstall changes in a tool folder, read with a handful of `stat` calls."""
    paths = [prefix, prefix / "uv-receipt.toml"]
    for site in (*prefix.glob("lib/python*/site-packages"), prefix / "Lib" / "site-packages"):
        paths += [site, site / "heinzel"]
        for metadata in site.glob("heinzel*.dist-info"):
            paths += [metadata, metadata / "METADATA", metadata / "RECORD"]
    found: list[tuple[str, int, int, int, int]] = []
    for path in paths:
        try:
            info = path.stat()
        except OSError:
            continue
        found.append((str(path), info.st_ino, info.st_mtime_ns, info.st_ctime_ns, info.st_size))
    return tuple(found)


class Polled[T]:
    """One answer about one tool folder, asked for again only after the folder changed or `lifetime` passed.

    A refusal is kept like an answer: a tool that can't be verified must not cost a verification on every poll.
    """

    def __init__(self, lifetime: float, clock: Callable[[], float] = time.monotonic) -> None:
        """Keep an answer at most `lifetime` seconds, so an edit no signature sees is found then."""
        self._lifetime = lifetime
        self._clock = clock
        self._lock = threading.Lock()  # several windows ask at once: one verifies, the others take its answer
        self._kept: tuple[Signature, float, T | None, Exception | None] | None = None

    def get(self, prefix: Path, ask: Callable[[], T]) -> T:
        """The kept answer while `prefix` is unchanged and young enough, else what `ask` says now.

        Raises:
            HeinzelError: What `ask` refused, again for as long as that refusal is kept.
        """
        with self._lock:
            seen = signature(prefix)  # taken before asking: a change meanwhile is noticed by the next call
            kept = self._kept
            if kept is None or kept[0] != seen or self._clock() - kept[1] >= self._lifetime:
                try:
                    kept = (seen, self._clock(), ask(), None)
                except (HeinzelError, OSError) as exc:
                    kept = (seen, self._clock(), None, exc)
                self._kept = kept
            if kept[3] is not None:
                raise kept[3].with_traceback(None)
            return cast("T", kept[2])  # no refusal kept: the answer is `ask`'s own


class PolledViews:
    """The kept answers an `Installation` offers to views that ask every few seconds; never to admit a change."""

    prefix: Path
    _polled_version: Polled[str]
    _polled_fingerprint: Polled[str]

    def startup_fingerprint(self) -> str:
        """The installation's own verification; supplied by `Installation`."""
        raise NotImplementedError

    def installed_core_version(self) -> str:
        """The installation's own verification; supplied by `Installation`."""
        raise NotImplementedError

    def _init_polled(self) -> None:
        self._polled_version = Polled[str](lifetime=300)
        self._polled_fingerprint = Polled[str](lifetime=60)

    def polled_fingerprint(self) -> str:
        """`startup_fingerprint` for a status that is asked every few seconds; never to admit a change.

        Raises:
            HeinzelError: If the installation cannot be inspected safely.
        """
        return self._polled_fingerprint.get(self.prefix, self.startup_fingerprint)

    def polled_core_version(self) -> str:
        """`installed_core_version` for a view that is asked every few seconds; never to start or change anything.

        Raises:
            HeinzelError: If the selected core or its local metadata cannot be verified.
        """
        return self._polled_version.get(self.prefix, self.installed_core_version)

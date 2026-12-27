"""What a turn and all the helpers it sends send out to the web together, once something private was read (ADR 0241).

How many pages they open, and which, could tell their owners something. So there is one count for all of them, and each
look is counted before it goes out, whether anything comes of it or not.

A file of its own, which no published hz has loaded (ADR 0180).
"""

import threading
from dataclasses import dataclass, field
from ipaddress import ip_address
from typing import Final
from urllib.parse import urlsplit
from weakref import WeakValueDictionary

from heinzel import HeinzelError

_RESULTS: Final = 5
"""How many results they open, each of another site."""
_SEARCHES: Final = 10
_FILES: Final = 5
_ALL_FILES: Final = 100 * 1024 * 1024
"""How many files a turn keeps, and how large they are together: a page could ask for more and more of them."""
_BELOW: Final = frozenset({"ac", "co", "com", "edu", "go", "gob", "gov", "ne", "net", "or", "org"})
"""What stands before the letters of a country and is no site yet: `co.uk`, `com.au`."""


@dataclass(slots=True, weakref_slot=True)
class WebCount:
    """One turn's count; it is there as long as the turn or one of its helpers works."""

    _results: dict[str, str] = field(default_factory=dict[str, str], init=False)
    """The results that were asked for, by their sites."""
    _typed: set[str] = field(default_factory=set[str], init=False)
    _searches: int = field(default=0, init=False)
    _files: list[int] = field(default_factory=list[int], init=False)
    """How large each file is that was kept."""
    _lock: threading.Lock = field(default_factory=threading.Lock, init=False)

    def result(self, address: str) -> bool:
        """Whether this result may be opened: a few, one of each site.

        Raises:
            HeinzelError: If it was asked for before.
        """
        site = site_of(address)
        with self._lock:
            if self._results.get(site) == address:
                msg = f"{address} was asked for in this answer already. Go on with what came, or without it"
                raise HeinzelError(msg)
            if len(self._results) >= _RESULTS or site in self._results:
                return False
            self._results[site] = address
            return True

    def typed(self, address: str) -> bool:
        """Whether nobody has asked for this address of the person's yet; from now on somebody has."""
        with self._lock:
            first = address not in self._typed
            self._typed.add(address)
            return first

    def search(self) -> None:
        """Count one search.

        Raises:
            HeinzelError: If there were enough.
        """
        with self._lock:
            if self._searches >= _SEARCHES:
                msg = f"You and your helpers searched {_SEARCHES} times already, and that is all for this answer"
                raise HeinzelError(msg)
            self._searches += 1

    def file(self, size: int | None = None) -> None:
        """Count a file that is to be kept; without a `size` only look whether there is room for one more.

        Raises:
            HeinzelError: If this turn has kept enough.
        """
        with self._lock:
            if len(self._files) >= _FILES or sum(self._files) + (size or 0) > _ALL_FILES:
                msg = (
                    f"it was not kept: one answer keeps {_FILES} files and {_ALL_FILES // 1024**2} MB at most. Give "
                    "your person the link instead"
                )
                raise HeinzelError(msg)
            if size is not None:
                self._files.append(size)


_COUNTS: Final[WeakValueDictionary[tuple[str, str], WebCount]] = WeakValueDictionary()
_LOCK: Final = threading.Lock()


def count_of(session: str, turn: str) -> WebCount:
    """The one count of this turn; whoever works for it keeps hold of it."""
    with _LOCK:
        count = _COUNTS.get((session, turn))
        if count is None:
            count = _COUNTS[session, turn] = WebCount()
        return count


def site_of(address: str) -> str:
    """The name somebody owns behind an address; where hz isn't sure, more names count as the same site."""
    host = urlsplit(address).hostname or ""
    labels = host.split(".")
    if _is_number(host) or len(labels) <= 2:  # noqa: PLR2004 - larch.org
        return host
    return ".".join(labels[-3:] if len(labels[-1]) == 2 and labels[-2] in _BELOW else labels[-2:])  # noqa: PLR2004


def _is_number(host: str) -> bool:
    try:
        ip_address(host)
    except ValueError:
        return False
    return True


__all__ = ["WebCount", "count_of", "site_of"]

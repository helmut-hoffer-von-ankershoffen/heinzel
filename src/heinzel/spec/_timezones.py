"""Whether a name is an IANA time zone, without listing the computer's whole zone folder for every answer."""

from collections.abc import Callable
from zoneinfo import available_timezones


class _Known:
    """The zones of the last listing. One listing reads about 600 files, and a page of clocks asks 40 times."""

    def __init__(self) -> None:
        self._of: tuple[Callable[[], set[str]] | None, frozenset[str]] = (None, frozenset())

    def has(self, name: str, listing: Callable[[], set[str]]) -> bool:
        """Whether `listing` names the zone; a name the last listing lacks is looked up in a new one."""
        source, names = self._of
        if source is not listing or name not in names:
            names = frozenset(listing())  # a system update may have added the zone since
            self._of = (listing, names)
        return name in names


_known = _Known()


def is_timezone(name: str, listing: Callable[[], set[str]] = available_timezones) -> bool:
    """Whether `name` is an IANA time zone this computer has, e.g. Europe/Berlin."""
    return _known.has(name, listing)

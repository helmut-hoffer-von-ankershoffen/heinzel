"""GitHub's answers about plugins, kept so that the update check stays far below the limit without a login.

On Dev the check runs every minute, and each plugin pinned to a GitHub commit costs several requests. Without a login
GitHub answers 60 an hour for the whole network. What names a full commit never changes and is asked once. Anything
else is asked again after an hour, or later when there is so much of it that `PER_HOUR` would be passed.

With the gh CLI the answers come through it, and it keeps them on disk for every process of the person (`gh_keeps`).
Whatever is kept, a look a person asks for reads nothing from before it (`ask_again`).
"""

__lazy_modules__ = ["heinzel.modules.system._gh_kept", "heinzel.modules.system._github"]

import re
import urllib.error
from collections.abc import Callable
from email.message import Message
from http import HTTPStatus
from math import ceil
from typing import Any

from pydantic import SecretStr

from heinzel._adapter_system import SYSTEM_CLOCK
from heinzel.modules.system._gh_kept import person_asks
from heinzel.modules.system._github import get_json

PER_HOUR = 6
"""How many answers that can change are asked again per hour, for all plugins together."""
HOUR = 3600.0
_FIXED = re.compile(r"/(?:commits|git/tags|git/commits|git/blobs)/[0-9a-f]{40}$|[?&]ref=[0-9a-f]{40}$")
_MISSING = object()
_asked_by_person = [0]


def ask_again() -> None:
    """A person wants to know now: every answer that can change is asked for once more."""
    _asked_by_person[0] += 1
    person_asks()


class KeptAnswers:
    """Reads the GitHub API like `get_json`, but asks again only when an answer may have changed."""

    def __init__(self, clock: Callable[[], float] = SYSTEM_CLOCK.monotonic) -> None:
        """Nothing is known yet; `clock` counts seconds."""
        self._clock = clock
        self._known: dict[str, tuple[float, object]] = {}
        self._asks = _asked_by_person[0]

    def __call__(self, url: str, token: SecretStr | None, timeout: float) -> Any:  # noqa: ANN401 - free-form JSON
        """The answer of `url`; with a login it is always asked, for that limit is far away.

        Raises:
            HTTPError: If GitHub has no such thing (kept as well), or refuses.
            OSError: If GitHub can't be reached or its limit is used up; nothing is kept then.
        """
        if token is not None:
            return get_json(url, token, timeout)
        if self._asks != _asked_by_person[0]:
            self._asks = _asked_by_person[0]
            self._known = {url: kept for url, kept in self._known.items() if self._fixed(url, kept[1])}
        now, known = self._clock(), self._known.get(url)
        if known is None or now - known[0] >= self._lasts(url, known[1]):
            known = (now, self._ask(url, timeout))
            self._known[url] = known
        if known[1] is _MISSING:
            raise urllib.error.HTTPError(url, HTTPStatus.NOT_FOUND, "Not Found", Message(), None)
        return known[1]

    @staticmethod
    def _fixed(url: str, answer: object) -> bool:
        return answer is not _MISSING and _FIXED.search(url) is not None

    def _lasts(self, url: str, answer: object) -> float:
        if self._fixed(url, answer):
            return float("inf")
        changing = sum(1 for path, (_, kept) in self._known.items() if not self._fixed(path, kept))
        return HOUR * max(1, ceil(changing / PER_HOUR))

    @staticmethod
    def _ask(url: str, timeout: float) -> object:
        try:
            return get_json(url, None, timeout)
        except urllib.error.HTTPError as exc:
            if exc.code != HTTPStatus.NOT_FOUND:
                raise
            exc.close()
            return _MISSING

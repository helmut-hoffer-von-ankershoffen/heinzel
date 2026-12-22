"""Pages of a repository's GitHub releases, read in smaller parts when one answer is larger than `_github` reads.

Every release carries its whole notes and about 20 KB about its assets, so a page's size grows with what is published.
"""

__lazy_modules__ = ["heinzel.modules.system"]

import logging
from typing import cast

from pydantic import SecretStr

from heinzel.kernel._logging import log_event
from heinzel.modules.system import _github

MAX_REQUESTS = 30
"""Requests one question may take, half of what GitHub answers an address without a token in an hour."""
logger = logging.getLogger(__name__)


class ReleasePages:
    """Reads release pages for one question, in at most `MAX_REQUESTS` requests altogether."""

    def __init__(self, repository: str, timeout: float, token: SecretStr | None = None) -> None:
        """Ask about `repository` (`owner/name`), with `token` if given."""
        self.repository = repository
        self.timeout = timeout
        self.token = token
        self.requests = 0

    def read(self, page: int, size: int) -> list[object]:
        """Page `page` of `size` releases, newest first; a page too large to read is asked for as its two halves.

        `size` is a power of two, so the halves cover exactly the page. A single release too large to read is logged
        and stands as None in the list, which therefore is shorter than `size` only on the last page.

        Raises:
            OSError: If GitHub can't be reached or answers with an error, e.g. when rate-limited.
            ValueError: If an answer is not JSON, or the question took `MAX_REQUESTS` requests.
            TypeError: If an answer is no list.
        """
        if self.requests >= MAX_REQUESTS:
            msg = f"the releases are too large to read in {MAX_REQUESTS} requests"
            raise ValueError(msg)
        self.requests += 1
        url = f"{_github.GITHUB_API}/repos/{self.repository}/releases?per_page={size}&page={page}"
        try:
            answer: object = _github.get_json(url, self.token, self.timeout)
        except _github.TooLargeError:
            if size == 1:
                log_event(logger, "system.release.skipped", level=logging.WARNING, outcome="skipped", position=page)
                return [None]
            half = size // 2
            newer = self.read(2 * page - 1, half)
            return newer if len(newer) < half else newer + self.read(2 * page, half)
        if not isinstance(answer, list):
            msg = "the answer is no list of releases"
            raise TypeError(msg)
        return cast("list[object]", answer)

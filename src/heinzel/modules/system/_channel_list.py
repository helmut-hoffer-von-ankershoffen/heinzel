"""GitHub's list of releases for the channels Beta and Dev, asked seldom enough for its anonymous request limit.

Builds and candidates with a plain number are not on PyPI. The signed channel file (`_channel_file`) names them; without
it, only this list does. GitHub answers 60 anonymous
requests an hour per address, shared by every Mac behind one router, and Dev checks every minute. So one answer, or
one failure, is kept on disk for `KEPT` and used by every hz process of this computer.
"""

__lazy_modules__ = ["heinzel.modules.system._release_index", "heinzel.modules.system._release_pages"]

import json
import os
import re
from contextlib import suppress
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import cast

from heinzel.modules.system._release_index import is_public
from heinzel.modules.system._release_pages import ReleasePages

KEPT = timedelta(minutes=10)
"""How long an answer, or not getting one, stands before GitHub is asked again; so long for each page it took."""
MAX_PAGES = 6
"""Pages asked for at most: with four builds an hour, two days of them never hide a candidate."""
FILENAME = "channel-list.json"
_FIELDS = ("tag_name", "draft", "prerelease", "published_at")
_ASSET_FIELDS = ("name", "digest", "browser_download_url")


class ChannelList:
    """The newest releases of one repository as GitHub lists them, reduced to what the channels read."""

    def __init__(self, repository: str, cache_dir: Path | None) -> None:
        """Ask about `repository`; without `cache_dir` nothing is kept and every read asks."""
        self._repository = repository
        self._path = None if cache_dir is None else cache_dir / "release-index" / FILENAME

    def read(self, count: int, timeout: float, *, asked_now: bool = False) -> list[object]:
        """The newest releases, by pages of `count` down to the newest one that is Stable, at most `MAX_PAGES`.

        Builds can fill whole pages; a candidate that matters is newer than Stable, so nothing below Stable is read.
        Kept ones answer while they are younger than `KEPT` for each page; `asked_now` always asks.

        Raises:
            OSError: If GitHub can't be reached or answers with an error, now or less than `KEPT` ago.
            ValueError: If the answer is too large or not JSON.
            TypeError: If the answer is no list.
        """
        if not asked_now and (kept := self._kept()) is not None:
            releases = kept.get("releases")
            if not isinstance(releases, list):
                msg = "GitHub's list of releases could not be read a few minutes ago; it is asked again soon"
                raise OSError(msg)
            return cast("list[object]", releases)
        self._write(None)  # a failure, or a process that ends here, counts as asked
        asked, releases, pages = ReleasePages(self._repository, timeout), list[object](), 0
        while pages < MAX_PAGES:
            pages += 1
            page = [_reduced(item) for item in asked.read(pages, count)]
            releases += page
            if len(page) < count or any(map(_is_stable, page)):
                break
        self._write(releases, pages)
        return releases

    def _kept(self) -> dict[str, object] | None:
        """What was kept for this repository, answer or failure, while it is young enough."""
        if self._path is None:
            return None
        try:
            data: object = json.loads(self._path.read_text(encoding="utf-8"))
            fields = cast("dict[str, object]", data) if isinstance(data, dict) else {}
            asked = datetime.fromisoformat(str(fields.get("asked_at")))
            age = datetime.now(UTC) - asked
            kept = KEPT * max(1, min(int(str(fields.get("pages", 1))), MAX_PAGES))
        except (OSError, ValueError, TypeError):  # missing, corrupt or without a time zone
            return None
        return fields if fields.get("repository") == self._repository and timedelta(0) <= age < kept else None

    def _write(self, releases: list[object] | None, pages: int = 1) -> None:
        if self._path is None:
            return
        asked_at = datetime.now(UTC).isoformat()
        data = {"repository": self._repository, "asked_at": asked_at, "pages": pages, "releases": releases}
        partial = self._path.with_name(f".{FILENAME}.{os.getpid()}")
        with suppress(OSError):  # an unwritable cache only costs the next request
            self._path.parent.mkdir(parents=True, exist_ok=True)
            partial.write_text(json.dumps(data), encoding="utf-8")
            partial.replace(self._path)


def _is_stable(item: object) -> bool:
    """Whether `item` is a published final release."""
    release = cast("dict[str, object]", item) if isinstance(item, dict) else {}
    if not is_public(release):
        return False
    return re.fullmatch(r"v\d+\.\d+\.\d+", str(release.get("tag_name"))) is not None


def _reduced(item: object) -> object:
    if not isinstance(item, dict):
        return None
    release = cast("dict[str, object]", item)
    listed = release.get("assets")
    assets = [
        {key: cast("dict[str, object]", asset).get(key) for key in _ASSET_FIELDS}
        for asset in (cast("list[object]", listed) if isinstance(listed, list) else [])
        if isinstance(asset, dict)
    ]
    return {**{key: release.get(key) for key in _FIELDS}, "assets": assets}

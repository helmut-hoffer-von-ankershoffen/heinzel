"""GitHub's list of releases for the channels Beta and Dev, asked seldom enough for its anonymous request limit.

Builds and candidates with a plain number are not on PyPI, so only this list names them. GitHub answers 60 anonymous
requests an hour per address, shared by every Mac behind one router, and Dev checks every minute. So one answer, or
one failure, is kept on disk for `KEPT` and used by every hz process of this computer.
"""

__lazy_modules__ = ["heinzel.modules.system._release_pages"]

import json
import os
from contextlib import suppress
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import cast

from heinzel.modules.system._release_pages import ReleasePages

KEPT = timedelta(minutes=10)
"""How long an answer, or not getting one, stands before GitHub is asked again."""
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
        """The newest `count` releases, kept ones while they are younger than `KEPT`; `asked_now` always asks.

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
        releases = [_reduced(item) for item in ReleasePages(self._repository, timeout).read(1, count)]
        self._write(releases)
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
        except (OSError, ValueError, TypeError):  # missing, corrupt or without a time zone
            return None
        return fields if fields.get("repository") == self._repository and timedelta(0) <= age < KEPT else None

    def _write(self, releases: list[object] | None) -> None:
        if self._path is None:
            return
        data = {"repository": self._repository, "asked_at": datetime.now(UTC).isoformat(), "releases": releases}
        partial = self._path.with_name(f".{FILENAME}.{os.getpid()}")
        with suppress(OSError):  # an unwritable cache only costs the next request
            self._path.parent.mkdir(parents=True, exist_ok=True)
            partial.write_text(json.dumps(data), encoding="utf-8")
            partial.replace(self._path)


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

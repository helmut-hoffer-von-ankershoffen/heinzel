"""What newer releases bring, read where nobody counts the questions: the changelog each release was built with.

GitHub's REST API answers 60 anonymous questions an hour per address, shared by every computer behind one router. The
versions come from PyPI's index, asked with its ETag, and the newest one from the channel itself; the notes from the
first section of `CHANGELOG.md` at each release's tag. Notes never change, so those read once are kept.
"""

__lazy_modules__ = ["heinzel.modules.system", "heinzel.modules.system._models"]

import json
import os
import re
import urllib.request
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from contextlib import suppress
from datetime import datetime
from itertools import pairwise, zip_longest
from operator import itemgetter
from pathlib import Path
from typing import Protocol, cast

from packaging.version import Version

from heinzel import __version__
from heinzel.modules.system import _release_index
from heinzel.modules.system._models import ReleaseNotes
from heinzel.services.install._channels import CANDIDATE_CHANNELS

RAW = "https://raw.githubusercontent.com"
MOST = 10
"""Releases whose notes are read, the newest ones: with several builds a day nobody reads more."""
HEAD = 131_072
"""Bytes read of a changelog: its first section is the release's own, everything older follows."""
FILENAME = "release-notes.json"
_HEADING = re.compile(r"^## \[(?P<version>[^\]]+)\].*$", re.MULTILINE)


def _open(url: str, timeout: float) -> bytes:
    """The first `HEAD` bytes behind `url`; the seam tests fake.

    Raises:
        OSError: If it can't be reached or answers with an error.
    """
    headers = {"User-Agent": f"heinzel/{__version__}", "Range": f"bytes=0-{HEAD - 1}"}
    request = urllib.request.Request(url, headers=headers)  # noqa: S310 - a constant https URL
    with urllib.request.urlopen(request, timeout=timeout) as response:  # noqa: S310 - a constant https URL
        body: bytes = response.read(HEAD)
        return body


def own_section(changelog: str, version: Version) -> str | None:
    """What `changelog` says about `version`, without its heading; None when it has no such section."""
    headings = list(_HEADING.finditer(changelog))
    for found, following in zip_longest(headings, headings[1:]):
        if found["version"] == str(version):
            return changelog[found.end() : following.start() if following else None].strip()
    return None


def own_news(notes: str, before: str) -> str:
    """The entries of a candidate's `notes` that the version `before` it did not have, under their headings.

    A candidate's section repeats everything since the last final release, under a summary of all that, and carries the
    lists of the versions before it, each under `####`: those stand with their own versions.
    """
    known, news, heading, carried = set(before.splitlines()), list[str](), "", False
    for line in notes.splitlines():
        if line.startswith("#"):
            heading, carried = line, line.startswith("#### ")
        elif carried:
            continue
        elif line.startswith("- ") and line not in known:
            news += ["", heading, "", line] if heading else [line]
            heading = ""
    return "\n".join(news).strip()


def _kept(path: Path | None) -> dict[str, str]:
    try:
        data: object = {} if path is None else json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):  # missing or corrupt: a cache can always be lost
        return {}
    fields = cast("dict[str, object]", data) if isinstance(data, dict) else {}
    return {key: value for key, value in fields.items() if isinstance(value, str)}


def _keep(path: Path | None, notes: dict[str, str]) -> None:
    if path is None:
        return
    partial = path.with_name(f".{FILENAME}.{os.getpid()}")
    with suppress(OSError):  # an unwritable cache only costs the next request
        path.parent.mkdir(parents=True, exist_ok=True)
        partial.write_text(json.dumps(notes), encoding="utf-8")
        partial.replace(path)


class Releases(Protocol):
    """What is asked of the releases: whose they are, the channel followed, and its newest version."""

    repository: str
    channel: str
    cache_dir: Path | None

    def latest(self, timeout: float) -> tuple[str, str | None]:
        """The newest version of the channel, and its page."""
        ...


def _versions(releases: Releases, installed: Version, timeout: float) -> dict[Version, datetime | None]:
    """The versions after `installed` that the channel offers, newest first, at most `MOST`, and when each came out.

    Raises:
        OSError: If PyPI can't be reached.
        ValueError: If its answer is too large or not JSON.
        TypeError: If its answer is no JSON object.
    """
    early = releases.channel in CANDIDATE_CHANNELS
    listed = {
        release.version: release.uploaded_at
        for release in _release_index.releases(_release_index.project(timeout, releases.cache_dir))
        if release.version > installed and (early or not release.version.is_prerelease)
    }
    try:
        newest = Version(releases.latest(timeout)[0])
    except (OSError, ValueError, KeyError, TypeError):  # Dev's list costs a counted request: PyPI's newest will do
        newest = max(listed, default=installed)
    if newest > installed:
        listed.setdefault(newest, None)
    return dict(
        sorted(((version, at) for version, at in listed.items() if version <= newest), key=itemgetter(0), reverse=True)[
            :MOST
        ]
    )


def newer(
    releases: Releases, installed: Version, timeout: float, shaped: Callable[[str, str], str]
) -> list[ReleaseNotes] | None:
    """The notes of the releases newer than `installed` that the channel offers, newest first, at most `MOST`.

    `shaped` cleans and cuts notes, given their page. A release whose notes can't be read stays in the list without;
    None when neither the versions nor any notes can be read here.
    """
    try:
        versions = _versions(releases, installed, timeout)
    except (OSError, ValueError, TypeError):
        return None
    if not versions:
        return []
    path = None if releases.cache_dir is None else releases.cache_dir / _release_index.CACHE_FOLDER / FILENAME
    kept = _kept(path)

    def read(version: Version) -> str | OSError:
        if (known := kept.get(str(version))) is not None:
            return known
        try:
            text = _open(f"{RAW}/{releases.repository}/v{version}/CHANGELOG.md", timeout).decode(errors="replace")
        except OSError as exc:
            return exc
        return own_section(text, version) or ""

    asked = [*versions, installed]
    with ThreadPoolExecutor(max_workers=4) as pool:
        said = dict(zip(asked, pool.map(read, asked), strict=True))
    if not any(isinstance(said[version], str) for version in versions):
        return None
    _keep(path, {str(version): notes for version, notes in said.items() if isinstance(notes, str)})
    found: list[ReleaseNotes] = []
    for version, before in pairwise(asked):
        notes, older = said[version], said[before]
        if version.is_prerelease and isinstance(notes, str) and isinstance(older, str):
            notes = own_news(notes, older)
        page, moment = f"https://github.com/{releases.repository}/releases/tag/v{version}", versions[version]
        text = shaped(notes, page) if isinstance(notes, str) else ""
        day = moment.date() if moment else None
        found.append(ReleaseNotes(version=str(version), date=day, published_at=moment, notes=text, url=page))
    return found

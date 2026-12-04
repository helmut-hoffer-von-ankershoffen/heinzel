"""What a distribution was installed from, per its `direct_url.json` (PEP 610).

A distribution's metadata names its homepage, which says nothing about where this copy came from: a local repository or
a fork carries the same one.
"""

import importlib.metadata
import json
from typing import Any, cast
from urllib.parse import unquote, urlsplit, urlunsplit

KEPT_FOLDER = "kept-wheels"
"""Where the wheels of plugins kept at their installed version live, beneath the state folder."""
KEPT_SOURCE = "heinzel_source.json"
"""In such a wheel's metadata: the `direct_url.json` of the install it was made from."""


def source_record(distribution: importlib.metadata.Distribution) -> str | None:
    """The distribution's `direct_url.json`, or of a kept plugin the one of the install its wheel was made from.

    Only an install from a wheel beneath `kept-wheels` is read through; anything else says what it says itself.

    Raises:
        OSError: If the metadata can't be read.
    """
    text = distribution.read_text("direct_url.json")
    if not text:
        return text
    try:
        data: object = json.loads(text)
    except ValueError:
        return text
    if not isinstance(data, dict) or "archive_info" not in data:
        return text
    parts = urlsplit(str(cast("dict[str, Any]", data).get("url") or ""))
    if parts.scheme != "file" or f"/{KEPT_FOLDER}/" not in parts.path:
        return text
    return distribution.read_text(KEPT_SOURCE) or text


def installed_from(distribution: importlib.metadata.Distribution | str | None) -> str | None:
    """The repository, directory or file installed from, with `#subdirectory=` and the short git commit.

    A local source is its path; a remote one its URL without `git+`, credentials or a query. None for an install from
    an index, or when nothing says.
    """
    try:
        if isinstance(distribution, str):
            distribution = importlib.metadata.distribution(distribution)
        if distribution is None:
            return None
        data: object = json.loads(source_record(distribution) or "null")
        if not isinstance(data, dict):
            return None
        record = cast("dict[str, Any]", data)
        text = _location(str(record.get("url") or ""))
    except (importlib.metadata.PackageNotFoundError, OSError, ValueError):
        return None
    if not text:
        return None
    if subdirectory := record.get("subdirectory"):
        text += f"#subdirectory={subdirectory}"
    vcs: object = record.get("vcs_info")
    if isinstance(vcs, dict) and (commit := cast("dict[str, Any]", vcs).get("commit_id")):
        text += f" (commit {str(commit)[:7]})"
    return text


def _location(url: str) -> str:
    parts = urlsplit(url.removeprefix("git+"))
    if parts.scheme == "file":
        return unquote(parts.path)
    if not parts.netloc:  # `git@host:owner/repository`
        return parts.path.rpartition("@")[2]
    return urlunsplit((parts.scheme, parts.netloc.rpartition("@")[2], parts.path, "", ""))

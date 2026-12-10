"""Where an installed plugin distribution came from (PEP 610), and whether its repository is first-party."""

__lazy_modules__ = [
    "heinzel.modules.system.plugin._sources",
]

import json
from importlib.metadata import Distribution
from typing import Any, Literal, cast
from urllib.parse import unquote, urlsplit

from packaging.utils import canonicalize_name

from heinzel.kernel._install_source import source_record
from heinzel.modules.system.plugin._sources import browser_url, installed_repository_url

SourceKind = Literal["pypi", "git", "path"]


def is_first_party(url: str | None) -> bool:
    """Only exact maintainer repositories establish provenance, never a package name."""
    if not url:
        return False
    try:
        parsed = urlsplit(url)
        path = parsed.path[1:].lower().split("/")
        return (
            parsed.scheme == "https"
            and parsed.hostname == "github.com"
            and parsed.port in {None, 443}
            and parsed.username is None
            and parsed.password is None
            and len(path) > 1
            and (path[0], path[1].removesuffix(".git"))
            in {("helmut-hoffer-von-ankershoffen", "heinzel"), ("helmut-hoffer-von-ankershoffen", "heinzel-plugins")}
        )
    except ValueError:
        return False


def source_path(dist: Distribution | None) -> str | None:
    """The directory of the local git repository a distribution was installed from (`file://` in `direct_url.json`)."""
    if dist is None:
        return None
    try:
        data = json.loads(source_record(dist) or "null")
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or "vcs_info" not in data:
        return None
    parts = urlsplit(str(cast("dict[str, Any]", data).get("url") or ""))
    return unquote(parts.path) if parts.scheme == "file" else None


def source_of(
    dist: Distribution | None, homepage: str | None = None
) -> tuple[SourceKind | None, str | None, str | None]:
    """Where a distribution was installed from, per its `direct_url.json` (PEP 610), and where a browser shows it.

    No `direct_url.json` means an index (PyPI): its repository from the Project-URL metadata (`homepage`), else its
    PyPI page. Returns the kind, the browser URL (https, no credentials) and the git commit.
    """
    if dist is None:
        return None, None, None
    try:
        text = source_record(dist)
    except OSError:
        text = None
    if not text:
        return "pypi", browser_url(homepage) or f"https://pypi.org/project/{canonicalize_name(dist.name)}/", None
    try:
        data = cast("dict[str, Any]", json.loads(text))
    except ValueError:
        return None, None, None
    url = str(data.get("url") or "") or None
    subdirectory = str(data.get("subdirectory") or "") or None
    if vcs := cast("dict[str, Any] | None", data.get("vcs_info")):
        commit = str(vcs.get("commit_id") or "") or None
        # The commit before a requested branch, which may have moved since: the link opens the code installed.
        ref = commit or str(vcs.get("requested_revision") or "") or None
        return "git", installed_repository_url(url, ref, subdirectory), commit
    if url is not None and url.startswith("file:"):
        return "path", None, None
    return None, browser_url(url), None

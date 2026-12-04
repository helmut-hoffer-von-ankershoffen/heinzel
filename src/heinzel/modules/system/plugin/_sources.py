"""Which sources `hz system plugin add` installs from, and what can be read about one before installing it.

Adding a plugin runs its code with your rights, so `add` takes only sources whose identity can be shown before you
confirm: a package on PyPI named `heinzel-<name>` (ADR 0025), a git repository over https, or a git repository on this
machine (an absolute path, `file://` or `git+file://`; a normal install at a commit, not editable). An editable
checkout is for developing a plugin (`hz system plugin develop`, CLI only); ssh, plain http and archive URLs are
refused, and so are credentials inside a URL, which would end up in the uv receipt and the plugin history (ADR 0047).
A local path comes only from what the person typed, never from a catalog or a remote.
"""

__lazy_modules__ = ["heinzel.modules.system._github", "heinzel.modules.system.plugin._github_errors"]

import base64
import json
import os
import re
import shlex
import shutil
import subprocess
import tomllib
import urllib.error
import urllib.request
from collections.abc import Callable, Collection, Iterable
from dataclasses import dataclass, replace
from importlib.metadata import Distribution
from pathlib import Path
from typing import Any, Literal, NoReturn, cast
from urllib.parse import SplitResult, quote, unquote, urlsplit

from packaging.markers import UndefinedComparison, UndefinedEnvironmentName
from packaging.requirements import InvalidRequirement, Requirement
from packaging.utils import canonicalize_name
from packaging.version import InvalidVersion, Version
from pydantic import SecretStr

import heinzel.modules.system.plugin._github_errors as gh_errors
from heinzel import HeinzelError, __version__
from heinzel.kernel import CORE_DISTRIBUTION, subprocess_environment
from heinzel.modules.system._github import GITHUB_API, RateLimitedError, get_json, rate_limit_in

PREFIX = "heinzel-"
PYPI = "https://pypi.org"
TIMEOUT = 10
"""Seconds to wait for PyPI or GitHub while reading what a plugin is."""
MAX_BYTES = 5_000_000
"""Largest PyPI answer read; a project's JSON with its release list is far smaller."""
SAFE_PART = re.compile(r"^[A-Za-z0-9_+][A-Za-z0-9._/+-]*$")
"""A git ref or subdirectory: no spaces, no shell or URL syntax, no leading `-` or `.`."""
NAME = re.compile(r"^[A-Za-z0-9]([A-Za-z0-9._-]*[A-Za-z0-9])?$", re.IGNORECASE)
"""A distribution name as PEP 508 allows it."""
CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f]")
"""C0 and C1 control characters, ESC among them: metadata never redraws a terminal."""
ARCHIVES = (".whl", ".zip", ".tar.gz", ".tgz", ".tar.bz2")
PATH_LIKE = (".", "/", "~", "\\")
SCP_GITHUB = re.compile(r"^[A-Za-z0-9._-]+@github\.com:(?P<path>[^:]+)$", re.IGNORECASE)
"""An scp-like ssh remote on GitHub, `git@github.com:owner/repo.git`."""

JsonGetter = Callable[[str], Any]
"""Reads a JSON document: from the GitHub API by path (`repos/o/r`), or from PyPI by URL."""


@dataclass(frozen=True, slots=True)
class PluginSource:
    """A parsed plugin source: a PyPI requirement, an https git repository or one on this machine."""

    kind: Literal["pypi", "git"]
    name: str | None
    """The canonical distribution name, when the source says it."""
    requirement: Requirement | None = None
    """For PyPI: the requirement as given."""
    url: str | None = None
    """For git: the repository's https (or `file://`) URL, without `git+`, ref or fragment."""
    ref: str | None = None
    subdirectory: str | None = None

    @property
    def local_path(self) -> Path | None:
        """The repository directory, for a git repository on this machine (`file://` URL)."""
        if self.url is None:
            return None
        parts = urlsplit(self.url)
        return Path(unquote(parts.path)) if parts.scheme == "file" else None

    @property
    def github(self) -> tuple[str, str] | None:
        """Owner and repository, for a repository on github.com."""
        if self.url is None:
            return None
        parts = urlsplit(self.url)
        segments = [s for s in parts.path.split("/") if s]
        if parts.hostname != "github.com" or len(segments) != 2:  # noqa: PLR2004 - owner/repository
            return None
        return segments[0], segments[1].removesuffix(".git")

    def git_requirement(self, name: str | None, revision: str | None) -> str:
        """The requirement uv installs: `name @ git+URL@REV#subdirectory=...`, with what is known of each."""
        ref = revision or self.ref
        fragment = f"#subdirectory={self.subdirectory}" if self.subdirectory else ""
        url = f"git+{self.url}{'@' + ref if ref else ''}{fragment}"
        return f"{name} @ {url}" if name else url


def refused(spec: str, why: str) -> NoReturn:
    """Refuse a source `add` doesn't take, saying what it does take.

    Raises:
        HeinzelError: Always.
    """
    msg = (
        f"Can't add {spec!r}: {why}. `hz system plugin add` takes a catalog short name (`hz system plugin search`), "
        f"a PyPI package named {PREFIX}<name>, a git URL over https "
        "(`git+https://github.com/acme-example/heinzel-acme@v1.0.0`), or a git repository on this machine "
        "(an absolute path such as `~/Code/heinzel-acme`, or `git+file:///abs/path@v1.0.0`); an editable checkout "
        "goes with `hz system plugin develop PATH`."
    )
    raise HeinzelError(msg)


Origin = Literal["user", "catalog"]
"""Where a spec came from: typed by the person (`user`), or built from a catalog, a plugin's needs or an installed
record (`catalog`). Only the person's own input may name a path on this machine; the default is the safe one."""


def parse(spec: str, *, origin: Origin = "catalog") -> PluginSource:
    """Parse what `add` was given into a PyPI requirement or an https git repository.

    A local path or file URL is accepted only when `origin` is `user`; from a catalog it is refused before any git runs.

    Raises:
        HeinzelError: If the source is anything else, a malformed one, or local and not from the person.
    """
    text = spec.strip()
    if not text:
        refused(spec, "it is empty")
    if text.startswith("-") or any(c in text for c in "\0\r\n\t"):
        refused(spec, "it looks like an option or holds control characters")
    if text.startswith(PATH_LIKE) or text.startswith("file:") or (len(text) > 1 and text[1] == ":"):
        if origin != "user":
            refused(spec, "a local path comes only from what you type, never from a catalog or another plugin")
        return _local_spec(spec, text)
    if text.startswith("https://") and " " not in text:
        text = f"git+{text}"
    if text.startswith("git+"):
        return _git(spec, None, text, origin)
    return _requirement(spec, text, origin)


def _requirement(spec: str, text: str, origin: Origin) -> PluginSource:
    """A PyPI requirement, or `name @ git+URL`.

    Raises:
        HeinzelError: If it is anything else.
    """
    try:
        requirement = Requirement(text)
    except InvalidRequirement:
        requirement = None
    if requirement is None:
        if "://" in text or text.startswith(("git@", "ssh:")):
            refused(spec, "only https URLs are accepted")
        refused(spec, "it is no package name, requirement or URL")
    name = canonicalize_name(requirement.name)
    if requirement.url is not None:
        if requirement.url.startswith("file:"):
            return _git(spec, name, f"git+{requirement.url}", origin)
        if not requirement.url.startswith("git+"):
            refused(spec, "only git repositories over https are accepted, not archives or other URLs")
        return _git(spec, name, requirement.url, origin)
    if name == CORE_DISTRIBUTION:
        refused(spec, "Heinzelmännchen itself is updated with `hz system update`")
    if not name.startswith(PREFIX):
        refused(spec, f"plugins on PyPI are named {PREFIX}<name> (ADR 0025)")
    return PluginSource(kind="pypi", name=name, requirement=requirement)


def _git(spec: str, name: str | None, url: str, origin: Origin) -> PluginSource:
    """A git repository from `git+https://host/path[@ref][#subdirectory=dir]`, or on this machine from the person.

    Raises:
        HeinzelError: If it isn't https (or a local path the person typed), or is otherwise unsafe.
    """
    parts = urlsplit(url.removeprefix("git+"))
    if parts.scheme != "file":
        return _https(spec, name, parts)
    if origin != "user":
        refused(spec, "a local path comes only from what you type, never from a catalog or another plugin")
    return _local_url(spec, name, parts)


def _https(spec: str, name: str | None, parts: SplitResult) -> PluginSource:  # noqa: C901 - one rule per refusal reads best flat
    """An https git repository from its split URL.

    Raises:
        HeinzelError: If it isn't https, carries credentials, a query or an unsafe ref or subdirectory.
    """
    if parts.scheme != "https":
        refused(spec, f"only git over https or file is accepted, not {parts.scheme or 'no scheme'}")
    if "@" in parts.netloc or not parts.hostname:
        refused(spec, "a URL must not carry a user name or token; private GitHub repositories use your gh login")
    if parts.query:
        refused(spec, "a git URL takes no query; a ref goes after @, a subdirectory in #subdirectory=")
    if parts.path.lower().endswith(ARCHIVES):
        refused(spec, "archives aren't accepted, only git repositories")
    path, ref = parts.path, None
    if "@" in path:
        path, ref = path.rsplit("@", 1)
    subdirectory = None
    if parts.fragment:
        key, _, value = parts.fragment.partition("=")
        if key != "subdirectory" or not value:
            refused(spec, "the only fragment a git URL takes is #subdirectory=<dir>")
        subdirectory = value
    for part in (ref, subdirectory):
        if part is not None and (not SAFE_PART.match(part) or ".." in part.split("/") or part.endswith(("/", ".lock"))):
            refused(spec, f"{part!r} is no git ref or subdirectory")
    if not path.strip("/"):
        refused(spec, "the URL names no repository")
    if "%" in path or any(segment in {".", ".."} for segment in path.split("/")):
        refused(spec, "the repository path has dot segments or escapes; give it as the repository shows it")
    netloc = parts.netloc.lower()
    return PluginSource(
        kind="git", name=name, url=f"https://{netloc}{path.rstrip('/')}", ref=ref, subdirectory=subdirectory
    )


def _local_spec(spec: str, text: str) -> PluginSource:
    """A bare absolute or `~/` path, or a `file://` URL; anything else path-like is refused.

    Raises:
        HeinzelError: If it is a relative or Windows path, or not a usable local repository.
    """
    if text.startswith(("/", "~")):
        if "@" in text:
            refused(spec, "a path holding @ is ambiguous; write it as `git+file:///abs/path@ref`")
        return _local(spec, None, Path(text).expanduser(), None, None)
    if text.startswith("file:"):
        return _git(spec, None, f"git+{text}", "user")
    refused(spec, "a local repository is given as an absolute path (or `~/...`), `file://` or `git+file://` URL")


def _local_url(spec: str, name: str | None, parts: SplitResult) -> PluginSource:
    """A git repository on this machine from `git+file:///abs/path[@ref][#subdirectory=dir]`.

    Raises:
        HeinzelError: If it names another host, a query, a malformed fragment or no usable repository.
    """
    if parts.netloc not in {"", "localhost"} or parts.query:
        refused(spec, "a file URL names a path on this machine: `git+file:///abs/path[@ref][#subdirectory=dir]`")
    subdirectory = None
    if parts.fragment:
        key, _, value = parts.fragment.partition("=")
        if key != "subdirectory" or not value:
            refused(spec, "the only fragment a git URL takes is #subdirectory=<dir>")
        subdirectory = value
    raw, ref = parts.path, None
    if "@" in raw:  # a literal @ in a path is written %40, so this one starts the ref
        raw, ref = raw.rsplit("@", 1)
        if Path(unquote(parts.path)).exists():
            refused(spec, f"{unquote(parts.path)} exists as a path and as {unquote(raw)} at ref {ref}; it is ambiguous")
    path = unquote(raw)
    if not path.startswith("/"):
        refused(spec, "a file URL needs an absolute path")
    return _local(spec, name, Path(path), ref, subdirectory)


def _local(spec: str, name: str | None, path: Path, ref: str | None, subdirectory: str | None) -> PluginSource:
    """A checked git repository on this machine, as an absolute real path in a `file://` URL.

    Raises:
        HeinzelError: If the path is relative, holds control characters, doesn't exist or is no git repository, or
            the ref or subdirectory is unsafe.
    """
    text = str(path)
    if CONTROL.search(text) or text.startswith("-"):
        refused(spec, "the path holds control characters or looks like an option")
    if not path.is_absolute():
        refused(spec, "a local repository is given as an absolute path (or `~/...`), not a relative one")
    for part in (ref, subdirectory):
        if part is not None and (not SAFE_PART.match(part) or ".." in part.split("/") or part.endswith(("/", ".lock"))):
            refused(spec, f"{part!r} is no git ref or subdirectory")
    real = Path(os.path.realpath(path))
    try:
        is_repository = real.is_dir() and (real / ".git").exists()
    except OSError:
        is_repository = False
    if not is_repository:
        refused(spec, f"{text} is no git repository on this machine (a directory with a .git)")
    return PluginSource(kind="git", name=name, url=real.as_uri(), ref=ref, subdirectory=subdirectory)


@dataclass(frozen=True, slots=True)
class Metadata:
    """What a plugin says about itself, read before it is installed."""

    name: str | None = None
    version: str | None = None
    summary: str = ""
    publisher: str | None = None
    private: bool | None = None
    revision: str | None = None
    page: str | None = None
    subdirectory: str | None = None
    dependencies: tuple[str, ...] = ()
    """The project's `[project].dependencies`, as written."""
    requires: tuple[str, ...] = ()
    """Other plugins it can't work without (`[tool.heinzel.plugin] requires-plugins`): installed with it, first."""
    recommends: tuple[str, ...] = ()
    """Other plugins it works better with (`[tool.heinzel.plugin] recommends-plugins`): offered, never forced."""


NEEDS = "\x00heinzel-plugin-needs"
"""The key `github_project_at` files a plugin's `[tool.heinzel.plugin]` under in the project table it returns."""
MAX_NEEDS = 16
"""How many plugins one plugin may require or recommend: a bound on what one install can pull in."""


def plugin_needs(document: object) -> dict[str, tuple[str, ...]]:
    """The plugins a pyproject's `[tool.heinzel.plugin]` requires and recommends, as checked requirements.

    Read from `requires-plugins` and `recommends-plugins`; the table's `requires` names capability contracts.

    Each entry is a plugin distribution with an optional version, such as `heinzel-github>=0.3`: no URL, extras or
    markers, as where it comes from is the catalog's word, never the requirer's. A malformed table declares nothing.
    """
    tool = cast("dict[str, object]", document).get("tool") if isinstance(document, dict) else None
    heinzel = cast("dict[str, Any]", tool).get("heinzel") if isinstance(tool, dict) else None
    table = cast("dict[str, Any]", heinzel).get("plugin") if isinstance(heinzel, dict) else None
    found: dict[str, tuple[str, ...]] = {"requires": (), "recommends": ()}
    if not isinstance(table, dict):
        return found
    for key in found:
        entries = cast("dict[str, Any]", table).get(f"{key}-plugins")
        if not isinstance(entries, list) or len(cast("list[object]", entries)) > MAX_NEEDS:
            continue
        checked: list[str] = []
        for entry in cast("list[object]", entries):
            try:
                requirement = Requirement(str(entry))
            except InvalidRequirement:
                continue
            name = canonicalize_name(requirement.name)
            if (
                name.startswith(PREFIX)
                and name != CORE_DISTRIBUTION
                and not requirement.url
                and not requirement.extras
                and requirement.marker is None
            ):
                checked.append(f"{name}{requirement.specifier}")
        found[key] = tuple(checked)
    return found


def github_project_at(get: JsonGetter, base: str, revision: str, directory: str | None) -> dict[str, Any]:
    """Read bounded project metadata at one commit, including GitHub-resolved links within that commit.

    Raises:
        ValueError: If the response is malformed or is not a bounded file response.
        TypeError: If its project metadata is not a table.
    """
    where = f"{directory}/pyproject.toml" if directory else "pyproject.toml"
    content = cast("dict[str, Any]", get(f"{base}/contents/{quote(where)}?ref={revision}"))
    encoded = str(content["content"])
    if content.get("type") != "file" or len(encoded) > 128 * 1024:
        msg = "Plugin project metadata must be a bounded file response"
        raise ValueError(msg)
    document = tomllib.loads(base64.b64decode("".join(encoded.split()), validate=True).decode())
    project: object = document.get("project") or {}
    if not isinstance(project, dict):
        msg = "Plugin project metadata must be a table"
        raise TypeError(msg)
    return {**cast("dict[str, Any]", project), NEEDS: plugin_needs(document)}


def _github_root_project(source: PluginSource, get: JsonGetter, base: str, revision: str) -> dict[str, Any]:
    """Root metadata is optional for collections; an explicitly selected project must exist.

    Raises:
        LookupError: If the explicitly selected directory has no project metadata.
    """
    try:
        return github_project_at(get, base, revision, source.subdirectory)
    except LookupError:
        if source.subdirectory:
            raise
        return {}


def _github_project(
    source: PluginSource, get: JsonGetter, base: str, revision: str
) -> tuple[dict[str, Any], str | None]:
    """Read a standalone project or select one unambiguous metadata-declared collection project.

    Raises:
        HeinzelError: If a collection has no matching plugin or requires a distribution name to disambiguate.
        ValueError: If project metadata is malformed or exceeds its bounded discovery budget.
    """
    project = _github_root_project(source, get, base, revision)
    if _declares_plugin(project):
        return project, source.subdirectory
    if source.subdirectory:
        msg = "The selected directory has no installable plugin project"
        raise HeinzelError(msg)
    listing = get(f"{base}/contents/plugins?ref={revision}")
    if not isinstance(listing, list) or len(cast("list[object]", listing)) > 64:  # noqa: PLR2004 - bounded collection discovery
        msg = "Choose an explicit plugin project; collection discovery exceeds its budget"
        raise ValueError(msg)
    candidates: list[tuple[dict[str, Any], str]] = []
    declared: list[str] = []
    for entry in cast("list[dict[str, Any]]", listing):
        folder = entry.get("name")
        if entry.get("type") != "dir" or not isinstance(folder, str) or not NAME.fullmatch(folder):
            continue
        directory = f"plugins/{folder}"
        try:
            child = github_project_at(get, base, revision, directory)
        except LookupError:
            continue
        name = child.get("name")
        if not isinstance(name, str) or not _declares_plugin(child):
            continue
        declared.append(clean(name))
        if source.name is None or canonicalize_name(name) == source.name:
            candidates.append((child, directory))
    if len(candidates) != 1:
        found = f"It holds: {', '.join(sorted(declared))}." if declared else "No plugin project was found in it."
        how = f"name @ git+{source.url}{'@' + source.ref if source.ref else ''}"
        msg = f"Choose a distribution from this collection with `{how}`; no unique plugin was selected. {found}"
        raise HeinzelError(msg)
    return candidates[0]


def _declares_plugin(project: dict[str, Any]) -> bool:
    """An installable plugin declares the SDK's module entry-point group, independent of its folder or name."""
    points: object = project.get("entry-points")
    return isinstance(points, dict) and bool(cast("dict[str, object]", points).get("heinzel.modules"))


def from_pypi(source: PluginSource, get: JsonGetter) -> Metadata:
    """The release a PyPI requirement resolves to (the newest matching its specifier), its summary and author.

    Raises:
        HeinzelError: If PyPI has no such project, or no release matches the specifier.
        HTTPError: If PyPI answers with another error.
        OSError: If PyPI can't be reached.
        ValueError: If the answer isn't the JSON PyPI sends.
    """
    if source.name is None or source.requirement is None:  # pragma: no cover - parse() sets both for PyPI
        msg = "a PyPI source has a name"
        raise ValueError(msg)
    try:
        data = get(f"{PYPI}/pypi/{quote(source.name)}/json")
    except urllib.error.HTTPError as exc:
        if exc.code == 404:  # noqa: PLR2004 - not found
            exc.close()
            msg = f"PyPI has no project {source.name!r}; check the name with `hz system plugin search`."
            raise HeinzelError(msg) from None
        raise
    info = cast("dict[str, Any]", data["info"])
    releases = cast("dict[str, list[dict[str, Any]]]", data.get("releases") or {})
    available = [v for v, files in releases.items() if files and not all(f.get("yanked") for f in files)]
    matching = sorted(source.requirement.specifier.filter(available), key=_version_key)
    if source.requirement.specifier and not matching:
        msg = f"No release of {source.name} on PyPI matches {source.requirement.specifier}."
        raise HeinzelError(msg)
    latest = str(info.get("version") or "")
    version = matching[-1] if matching else (latest if _version_key(latest)[0] else None)
    author = info.get("author") or info.get("maintainer") or _name_of(info.get("author_email"))
    return Metadata(
        name=source.name,
        version=version,
        summary=clean(info.get("summary")),
        publisher=clean(author) or None,
        page=f"{PYPI}/project/{source.name}/",
    )


def from_github(source: PluginSource, get: JsonGetter) -> Metadata:
    """A GitHub repository's owner, visibility, the commit its ref points at, and its pyproject's name and version.

    Raises:
        HeinzelError: If the repository, the ref or the pyproject can't be found.
        OSError: If GitHub can't be reached.
        ValueError: If an answer isn't the JSON GitHub sends.
    """
    owner, repository = source.github or ("", "")
    base = f"repos/{quote(owner)}/{quote(repository)}"
    try:
        repo = cast("dict[str, Any]", get(base))
        ref = source.ref or str(repo["default_branch"])
        revision = str(cast("dict[str, Any]", get(f"{base}/commits/{quote(ref, safe='')}"))["sha"])
        project, directory = _github_project(source, get, base, revision)
    except LookupError as exc:  # a missing repository, ref or file: gh and urllib both end up here
        hint = exc.hint if isinstance(exc, gh_errors.GitHubNotFoundError) else gh_errors.UNKNOWN_HINT
        where = f"{source.url}{'@' + source.ref if source.ref else ''}"
        msg = f"Can't read {where} on GitHub ({exc}). Check the URL; {hint}"
        raise HeinzelError(msg) from exc
    authors = cast("list[dict[str, Any]]", project.get("authors") or [])
    owner_info = cast("dict[str, Any]", repo.get("owner") or {})
    publisher = clean(owner_info.get("login") or owner)
    if authors and authors[0].get("name"):
        publisher = f"{publisher} ({clean(authors[0]['name'])})"
    version = clean(project.get("version"))
    needs = cast("dict[str, tuple[str, ...]]", project.get(NEEDS) or {})
    return Metadata(
        name=checked_name(str(project["name"]), str(source.url)),
        version=version if _version_key(version)[0] else None,
        summary=clean(project.get("description") or repo.get("description")),
        publisher=publisher,
        private=bool(repo.get("private")),
        revision=revision,
        page=str(repo.get("html_url") or source.url),
        subdirectory=directory,
        requires=needs.get("requires", ()),
        recommends=needs.get("recommends", ()),
        dependencies=_dependency_texts(project),
    )


LOCAL_BASE = "local"
"""The `base` of the paths `local_getter` answers, in the place of `repos/<owner>/<repository>`."""
CONTENTS = re.compile(r"^local/contents/(?P<path>[^?]*)\?ref=(?P<ref>[0-9a-f]{40,64})$")


def _run_git(repository: Path, *arguments: str) -> bytes:
    """Run git in `repository` without a shell; a failure raises `LookupError` (nothing there) or `OSError`.

    Raises:
        LookupError: If git answers with an error: the revision, path or repository isn't there.
        OSError: If git can't be run or takes too long.
    """
    try:
        result = subprocess.run(  # noqa: S603 - resolved git, argument list, no shell
            [shutil.which("git") or "git", "-C", str(repository), *arguments],
            capture_output=True,
            check=False,
            timeout=TIMEOUT,
            env={k: v for k, v in subprocess_environment().items() if not k.startswith("GIT_")},
        )
    except subprocess.TimeoutExpired as exc:
        msg = f"git {arguments[0]} timed out"
        raise OSError(msg) from exc
    if result.returncode != 0:
        raise LookupError(result.stderr.decode(errors="replace").strip() or f"git {arguments[0]} failed")
    return result.stdout


def local_getter(repository: Path) -> JsonGetter:
    """Answers what `github_project_at` asks of GitHub's contents API from a local repository, with git.

    Only `local/contents/<path>?ref=<full commit>` is answered: a file as `{type, content}` (base64), a directory as
    its entries. Anything else, or a path git doesn't know at that commit, raises `LookupError`.
    """

    def get(path: str) -> Any:  # noqa: ANN401 - free-form JSON
        match = CONTENTS.match(path)
        if match is None:
            msg = f"not found: {path}"
            raise LookupError(msg)
        where, ref = unquote(match["path"]).strip("/"), match["ref"]
        if any(part in {"", ".", ".."} for part in where.split("/")) and where:  # a plain path, never an escape
            msg = f"not found: {path}"
            raise LookupError(msg)
        if where.endswith(".toml"):
            body = _run_git(repository, "show", f"{ref}:{where}")
            return {"type": "file", "content": base64.b64encode(body).decode()}
        listing = _run_git(repository, "ls-tree", "-z", f"{ref}:{where}")
        entries = [item.split(b"\t", 1) for item in listing.split(b"\0") if item]
        return [
            {"name": name.decode(errors="replace"), "type": "dir" if meta.split()[1] == b"tree" else "file"}
            for meta, name in entries
        ]

    return get


def _local_revision(repository: Path, ref: str | None) -> str:
    """The commit `ref` (else HEAD) names in a repository on this machine.

    Raises:
        HeinzelError: If the repository has no commit yet, or no commit has that ref.
        OSError: If git can't be run.
    """

    def commit(name: str) -> str | None:
        try:  # `--quiet` prints nothing when there is no such commit, so what is wrong is said here
            return _run_git(repository, "rev-parse", "--verify", "--quiet", f"{name}^{{commit}}").decode().strip()
        except LookupError:
            return None

    if (found := commit(ref or "HEAD")) is not None:
        return found
    if commit("HEAD") is None and not _run_git(repository, "for-each-ref", "--count=1"):
        git = f"git -C {shlex.quote(str(repository))}"
        why = (
            "it has no commit yet, and a plugin is installed from a commit. Commit first: "
            f'{git} add -A && {git} commit -m "first"'
        )
    elif ref is not None:
        why = f"it has no commit, branch or tag named {ref!r}. Name one that exists, or leave out @{ref}."
    else:
        why = f"it has no commit checked out. Check out a branch, or name one: {repository}@BRANCH."
    msg = f"Can't read {repository}: {why}"
    raise HeinzelError(msg)


def from_local(source: PluginSource) -> Metadata:
    """A local git repository's commit (the ref's, else HEAD's) and its pyproject's name and version, read with git.

    Raises:
        HeinzelError: If the repository, the ref or the pyproject can't be found.
        OSError: If git can't be run.
        ValueError: If the pyproject is malformed.
    """
    repository = source.local_path
    if repository is None:  # pragma: no cover - the caller checks
        msg = "a local source has a path"
        raise ValueError(msg)
    get = local_getter(repository)
    revision = _local_revision(repository, source.ref)
    try:
        project, directory = _github_project(source, get, LOCAL_BASE, revision)
    except LookupError as exc:
        msg = f"Can't read {repository}{'@' + source.ref if source.ref else ''} ({exc}). Check the path and the ref."
        raise HeinzelError(msg) from exc
    authors = cast("list[dict[str, Any]]", project.get("authors") or [])
    version = clean(project.get("version"))
    needs = cast("dict[str, tuple[str, ...]]", project.get(NEEDS) or {})
    return Metadata(
        name=checked_name(str(project["name"]), str(repository)),
        version=version if _version_key(version)[0] else None,
        summary=clean(project.get("description")),
        publisher=clean(authors[0].get("name")) if authors and authors[0].get("name") else None,
        revision=revision,
        page=str(repository),
        subdirectory=directory,
        requires=needs.get("requires", ()),
        recommends=needs.get("recommends", ()),
        dependencies=_dependency_texts(project),
    )


def _dependency_texts(project: dict[str, Any]) -> tuple[str, ...]:
    """The strings of a project's `dependencies` list; anything else in it is ignored."""
    declared: object = project.get("dependencies")
    values = cast("list[object]", declared) if isinstance(declared, list) else []
    return tuple(item for item in values if isinstance(item, str))


MAX_SIBLINGS = 8
"""Most sibling plugins one install brings along; a bigger closure is not a plugin collection."""


@dataclass(frozen=True)
class Sibling:
    """A plugin of the same repository at the same commit that another plugin of it depends on."""

    name: str
    version: str | None
    requirement: str
    directory: str


def siblings_from_github(
    source: PluginSource, get: JsonGetter, metadata: Metadata, *, skip: Collection[str] = ()
) -> list[Sibling]:
    """The sibling plugins `metadata` needs, dependencies first, each pinned to the commit of `metadata`.

    Only a dependency that is a plugin project of the same repository (the root or `plugins/<name>`) at that commit
    counts; every spec derives from the source the person is already shown, so nothing new is trusted. Anything else
    is left to uv, as before. Names in `skip` (installed already, core) are left out.

    Raises:
        HeinzelError: If the closure exceeds `MAX_SIBLINGS`.
        OSError: If GitHub can't be reached.
        ValueError: If an answer isn't the JSON GitHub sends.
    """
    owner, repository = source.github or ("", "")
    if not metadata.revision or not (owner or source.local_path):
        return []
    base = LOCAL_BASE if source.local_path else f"repos/{quote(owner)}/{quote(repository)}"
    ordered: dict[str, Sibling] = {}
    visiting = {canonicalize_name(metadata.name or "")}

    def visit(dependencies: Iterable[str]) -> None:
        for text in dependencies:
            try:
                name = canonicalize_name(Requirement(text).name)
            except InvalidRequirement:
                continue
            if name in visiting or name in skip or name == "heinzel":
                continue
            visiting.add(name)
            found = _sibling_project(get, base, str(metadata.revision), name)
            if found is None:
                continue
            project, directory = found
            visit(_dependency_texts(project))
            if len(ordered) >= MAX_SIBLINGS:
                msg = f"This plugin needs more than {MAX_SIBLINGS} plugins of its repository; add them one by one."
                raise HeinzelError(msg)
            version = clean(project.get("version"))
            ordered[name] = Sibling(
                name=name,
                version=version if _version_key(version)[0] else None,
                requirement=replace(source, subdirectory=directory or None).git_requirement(name, metadata.revision),
                directory=directory,
            )

    visit(metadata.dependencies)
    return list(ordered.values())


def _sibling_project(get: JsonGetter, base: str, revision: str, name: str) -> tuple[dict[str, Any], str] | None:
    """The plugin project called `name` in the repository's root or `plugins/<name>` at `revision`, if any."""
    for directory in ("", f"plugins/{name}"):
        try:
            project = github_project_at(get, base, revision, directory or None)
        except LookupError:
            continue
        if canonicalize_name(str(project.get("name") or "")) == name and _declares_plugin(project):
            return project, directory
    return None


def github_getter(token: SecretStr | None) -> JsonGetter:
    """Reads the GitHub API through the gh CLI when it is installed, so private repositories work with your login.

    Without gh, it falls back to an https GET with `token` (public repositories only, ADR 0033). Either way a missing
    repository, ref or file raises `LookupError`.
    """
    gh = shutil.which("gh")

    def through_gh(path: str) -> Any:  # noqa: ANN401 - free-form JSON
        try:
            result = subprocess.run(  # noqa: S603 - resolved gh, fixed arguments, no shell
                [gh or "gh", "api", "--cache", "10m", "-H", "Accept: application/vnd.github+json", path],
                capture_output=True,
                text=True,
                check=False,
                timeout=TIMEOUT,
                env=subprocess_environment(),
            )
        except subprocess.TimeoutExpired as exc:
            msg = f"gh api {path} timed out"
            raise OSError(msg) from exc
        if result.returncode != 0:
            problem = result.stderr.strip() or f"gh api {path} failed"
            if "gh auth login" in problem or "not logged" in problem.lower():
                return through_https(path, gh_errors.GH_SIGNED_OUT_HINT)
            if rate_limit_in(problem):
                raise RateLimitedError(None, authenticated=True)
            if "404" in problem or "Not Found" in problem:
                raise gh_errors.GitHubNotFoundError(problem, gh_errors.GH_NO_ACCESS_HINT)
            raise OSError(problem)
        return json.loads(result.stdout)

    def through_https(path: str, hint: str = gh_errors.GH_MISSING_HINT) -> Any:  # noqa: ANN401 - free-form JSON
        try:
            return get_json(f"{GITHUB_API}/{path}", token, TIMEOUT)
        except urllib.error.HTTPError as exc:
            if exc.code == 404:  # noqa: PLR2004 - not found
                exc.close()
                msg = f"not found: {path}"
                raise gh_errors.GitHubNotFoundError(msg, hint) from None
            raise

    return through_gh if gh else through_https


def pypi_get(url: str) -> Any:  # noqa: ANN401 - free-form JSON
    """GET a PyPI JSON URL with a `heinzel/<version>` User-Agent.

    Raises:
        OSError: If PyPI can't be reached or answers with an error (an `HTTPError` for 404).
        ValueError: If the URL is not PyPI's, or the answer is too large or not JSON.
    """
    if not url.startswith(f"{PYPI}/pypi/"):
        msg = f"not a PyPI JSON URL: {url}"
        raise ValueError(msg)
    request = urllib.request.Request(url, headers={"User-Agent": f"heinzel/{__version__}"})  # noqa: S310 - https, checked
    with urllib.request.urlopen(request, timeout=TIMEOUT) as response:  # noqa: S310 - https, checked above
        body: bytes = response.read(MAX_BYTES + 1)
    if len(body) > MAX_BYTES:
        msg = f"the answer is larger than {MAX_BYTES} bytes"
        raise ValueError(msg)
    return json.loads(body)


def git_credentials(environment: dict[str, str]) -> dict[str, str]:
    """Variables that let git (run by uv) ask the gh CLI for github.com credentials; none without gh.

    So `uv tool install` can fetch a private repository with your gh login without the token ever passing through
    Heinzelmännchen: git asks `gh auth git-credential` itself. Appended after any `GIT_CONFIG_*` already set.
    """
    gh = shutil.which("gh")
    if gh is None:
        return {}
    try:
        count = int(environment.get("GIT_CONFIG_COUNT", "0"))
    except ValueError:
        count = 0
    quoted = shlex.quote(gh)  # git runs a `!` helper through the shell
    return {
        "GIT_CONFIG_COUNT": str(count + 1),
        f"GIT_CONFIG_KEY_{count}": "credential.https://github.com.helper",
        f"GIT_CONFIG_VALUE_{count}": f"!{quoted} auth git-credential",
    }


def clean(text: object) -> str:
    """Metadata text as it may be shown: control characters dropped, outer whitespace trimmed; empty for none."""
    return CONTROL.sub("", str(text)).strip() if text else ""


def checked_name(name: str, where: str) -> str:
    """A plugin's canonical name as its own metadata gives it, refused when it can't name a plugin.

    Raises:
        HeinzelError: If it isn't a valid distribution name, or claims to be Heinzelmännchen itself.
    """
    if not NAME.match(name):
        msg = f"{where} names its distribution {clean(name)!r}, which is no valid name; it isn't added."
        raise HeinzelError(msg)
    canonical = canonicalize_name(name)
    if canonical == CORE_DISTRIBUTION:
        msg = f"{where} calls itself {CORE_DISTRIBUTION}; Heinzelmännchen is updated with `hz system update`."
        raise HeinzelError(msg)
    return canonical


def browser_url(url: str | None, ref: str | None = None, subdirectory: str | None = None) -> str | None:
    """A browser's repository URL: https, no credentials or `.git`, `/tree/<ref>/<dir>` for a subdirectory, or None."""
    if not url:
        return None
    parts = urlsplit(url.removeprefix("git+"))
    if parts.scheme != "https" or not parts.hostname:
        return None
    host = parts.hostname + (f":{parts.port}" if parts.port else "")  # drops `user:token@`
    base = f"https://{host}{parts.path.rstrip('/').removesuffix('.git')}"
    if subdirectory:
        return f"{base}/tree/{ref or 'HEAD'}/{subdirectory.strip('/')}"
    return base


def installed_repository_url(url: str | None, ref: str | None = None, subdirectory: str | None = None) -> str | None:
    """Where a browser shows the repository a plugin was installed from, per its `direct_url.json` (PEP 610).

    `url` is the `url` beside its `vcs_info`: `git+` and credentials are dropped, and a GitHub remote over ssh
    (`ssh://git@github.com/o/r.git`, `git@github.com:o/r.git`) becomes its https page. A GitHub repository gets
    `/tree/<ref>` (and `/<subdirectory>` for a plugin in one), so the link opens the code that is installed; another
    host gets what `browser_url` makes of it. None when it can't be shown over https.
    """
    if not url:
        return None
    text = url.strip().removeprefix("git+")
    if match := SCP_GITHUB.match(text):
        text = f"https://github.com/{match['path'].lstrip('/')}"
    parts = urlsplit(text)
    if parts.scheme == "ssh" and parts.hostname == "github.com":
        text = f"https://github.com{parts.path}"
        parts = urlsplit(text)
    base = browser_url(text)
    if base is None or parts.hostname != "github.com" or not ref:
        return browser_url(text, ref, subdirectory)
    return f"{base}/tree/{ref}" + (f"/{subdirectory.strip('/')}" if subdirectory else "")


def repository_url(spec: str) -> str | None:
    """The repository an install spec names, as `browser_url` shows it; None when it names none over https."""
    url = spec.split(" @ ", 1)[-1].strip()
    if not url.startswith(("git+https://", "https://")):
        return None
    parts = urlsplit(url.removeprefix("git+"))
    path, ref = parts.path, None
    if "@" in path:
        path, ref = path.rsplit("@", 1)
    key, _, subdirectory = parts.fragment.partition("=")
    return browser_url(
        f"https://{parts.netloc}{path}", ref, subdirectory if key == "subdirectory" and subdirectory else None
    )


def _version_key(version: str) -> tuple[int, Version | str]:
    try:
        return (1, Version(version))
    except InvalidVersion:
        return (0, version)


def _name_of(email: object) -> str | None:
    """`Ada <ada@example.com>` → `Ada`; the address alone when there is no name."""
    if not email:
        return None
    text = str(email).split(",", 1)[0].strip()
    return text.split("<", 1)[0].strip().strip('"') or text


def required_by(installed: Iterable[Distribution]) -> dict[str, set[str]]:
    """Which installed distributions require each one, by canonical name: plugins that depend on plugins.

    Read from each distribution's `Requires-Dist`, without running it; a requirement only for an extra, or whose
    marker doesn't hold here, doesn't count. An unreadable requirement counts as nothing rather than failing the read.
    """
    result: dict[str, set[str]] = {}
    for distribution in installed:
        name = canonicalize_name(distribution.metadata["Name"] or "")
        for line in distribution.requires or ():
            try:
                requirement = Requirement(line)
            except InvalidRequirement:
                continue
            try:
                if requirement.marker is not None and not requirement.marker.evaluate({"extra": ""}):
                    continue
            except (UndefinedComparison, UndefinedEnvironmentName, InvalidVersion):
                continue
            result.setdefault(canonicalize_name(requirement.name), set()).add(name)
    return result


def dependents(name: str, graph: dict[str, set[str]]) -> set[str]:
    """Every distribution that requires `name`, directly or through others, from `required_by`."""
    found: set[str] = set()
    todo: list[str] = [canonicalize_name(name)]
    while todo:
        for requirer in graph.get(todo.pop(), set()) - found:
            found.add(requirer)
            todo.append(requirer)
    found.discard(canonicalize_name(name))
    return found

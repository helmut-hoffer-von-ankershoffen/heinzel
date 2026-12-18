"""Newer stable releases of installed plugins, for automatic updates (ADR 0116, ADR 0137).

A plugin whose receipt says it follows the package index is asked cheaply: one GET of PyPI's JSON for its project. A
plugin pinned to a commit of a GitHub repository is asked through its release tags, `<distribution>/vX.Y.Z` (ADR
0094): one listing of its tags, and for the newest one the commit it names and when. A plugin from a git branch, a
local folder or a URL is left out; `hz system update` still refreshes it when an update runs for another reason.

What one plugin needs of another is read from metadata, never by running it (`Requires-Dist`, or the project table of
the tagged commit): a plugin moves only together with the plugins its new release needs newer, and is held back, in
one line, when one of them can't move. That never holds hz or an unrelated plugin.
"""

__lazy_modules__ = [
    "heinzel.modules.system.plugin._sources",
    "heinzel.modules.system.updater._announced",
    "heinzel.modules.system.updater._plugin_attestation",
]

import re
import shutil
import subprocess
import urllib.parse
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field, replace
from datetime import datetime
from typing import Any, cast

from packaging.markers import UndefinedEnvironmentName
from packaging.requirements import InvalidRequirement, Requirement
from packaging.specifiers import SpecifierSet
from packaging.utils import canonicalize_name
from packaging.version import InvalidVersion, Version

from heinzel.kernel import (
    CorePin,
    Installation,
    Kernel,
    PluginNews,
    PluginRelease,
    PluginReleases,
    subprocess_environment,
)
from heinzel.modules.system._pypi import PYPI
from heinzel.modules.system._pypi import fetch as _fetch
from heinzel.modules.system.plugin._sources import JsonGetter, PluginSource, github_getter, github_project_at
from heinzel.modules.system.updater._announced import plugin_requires
from heinzel.modules.system.updater._plugin_attestation import BASE as PLUGINS_REPOSITORY
from heinzel.modules.system.updater._plugin_attestation import attested as _attested

MAX_TAGS = 1000
"""At most this many release tags of one plugin are read; a repository with more is read only that far."""
COMMIT = re.compile(r"[0-9a-f]{40}")
"""A full commit; always matched whole (`fullmatch`), so a trailing newline is no commit."""
SHA256 = re.compile(r"[0-9a-f]{64}")
"""A file's SHA-256 as PyPI and GitHub write it; always matched whole."""
FIRST_PARTY = frozenset(
    {("helmut-hoffer-von-ankershoffen", "heinzel"), ("helmut-hoffer-von-ankershoffen", "heinzel-plugins")}
)
"""The maintainer's repositories, as GitHub owner and name; the same as `plugin._provenance.is_first_party`, which a
system submodule may not import."""
UNRELEASED = "its release tag has no published GitHub Release"
"""Why a tagged plugin release waits: only a published GitHub Release dates a tag (ADR 0137)."""

LS_REMOTE_SECONDS = 20
"""How long one anonymous `git ls-remote` of a plugin repository may take."""
ANONYMOUS_GIT = {
    "GIT_CONFIG_GLOBAL": "/dev/null",
    "GIT_CONFIG_NOSYSTEM": "1",
    "GIT_TERMINAL_PROMPT": "0",
    "GIT_ASKPASS": "",
    "SSH_ASKPASS": "",
}
"""git without the user's configuration, credential helpers, URL rewrites or prompts: a public repository only."""

type Fetch = Callable[[str, float], Any]
type Requires = Callable[[str], list[str]]


@dataclass(frozen=True)
class PinnedPlugins:
    """What an update a person confirmed may do about the plugins an install spec pins.

    `hz system plugin add` records exactly what its preview showed: an exact version from the package index, or the
    commit of a GitHub repository. Those pins record what was installed; they are not a decision to stay there.
    """

    newer: dict[str, PluginRelease] = field(default_factory=dict[str, PluginRelease])
    """Each pinned plugin with a newer stable release: on the index, or tagged `<distribution>/vX.Y.Z` (its commit)."""
    current: list[str] = field(default_factory=list[str])
    """Pinned plugins installed at exactly their newest stable release."""
    ahead: dict[str, str] = field(default_factory=dict[str, str])
    """Pinned plugins installed NEWER than their newest stable release (a pre-release, a yanked or an untagged
    version), mapped to that release: an update never lowers a version, so their pin stays."""
    unasked: dict[str, str] = field(default_factory=dict[str, str])
    """Pinned plugins whose releases couldn't be asked, each with why; they stay as they are."""
    to_index: dict[str, PluginRelease] = field(default_factory=dict[str, PluginRelease])
    """First-party plugins pinned to a GitHub commit whose newest release is on PyPI, as exactly the files of its
    GitHub Release, and not older than the installed version: an update moves them to the package index."""


class PyPIPluginReleases(PluginReleases):
    """Asks PyPI for each plugin from the package index and GitHub for each one pinned to a commit; stable only."""

    def __init__(
        self,
        installation: Installation,
        fetch: Fetch = _fetch,
        github: JsonGetter | None = None,
        requires: Requires | None = None,
    ) -> None:
        """Ask about the plugins in `installation`'s receipt: PyPI through `fetch`, GitHub through `github`.

        `requires` reads what an installed plugin needs (its `Requires-Dist`); by default from the tool folder.
        """
        self._installation = installation
        self._fetch = fetch
        self._github = github
        self._requires = requires or self._installed_requires
        self._unread: list[str] = []
        """One line for each plugin whose repository couldn't be read, at the last look."""
        self._followed: list[str] = []
        """The plugins pinned to a GitHub commit whose repository tags their releases, at the last look."""
        self._pinned_out: list[str] = []
        """One line for each exactly pinned index plugin with a newer stable release, at the last look."""

    def _installed_requires(self, name: str) -> list[str]:
        return plugin_requires(self._installation.prefix.resolve(strict=True), name)

    def _get(self) -> JsonGetter:
        if self._github is None:
            self._github = github_getter(None)
        return self._github

    def newer(self, timeout: float) -> dict[str, str]:
        """Each plugin whose latest stable release (unyanked, or tagged) is newer than the installed one, mapped to it.

        Raises:
            HeinzelError: If the installed versions can't be read safely (from `Installation`).
        """
        return {name: release.version for name, release in self.newer_releases(timeout).items()}

    def newer_releases(self, timeout: float) -> dict[str, PluginRelease]:
        """Like `newer`, with when each release was uploaded or tagged, and the commit a tag names.

        Raises:
            HeinzelError: If the installed versions can't be read safely (from `Installation`).
        """
        found, self._followed = self._scan(timeout)
        return found

    def _scan(self, timeout: float) -> tuple[dict[str, PluginRelease], list[str]]:
        """The newer releases, and the plugins pinned to a GitHub commit whose repository tags their releases."""
        indexed: dict[str, Requirement] = {}
        tagged: dict[str, tuple[str, str]] = {}
        self._pinned_out, self._unread = [], []
        pins = self._installation.plugin_pins()
        for pin in pins:
            try:
                requirement = Requirement(pin.requirement)
            except InvalidRequirement:
                continue
            name = canonicalize_name(requirement.name)
            if pin.kind == "index":
                indexed[name] = requirement
            elif (repository := _github(pin)) is not None:
                tagged[name] = repository
        if not indexed and not tagged:
            return {}, []
        installed = self._installation.installed_versions([*indexed, *tagged])
        newer = self._indexed(indexed, installed, timeout)
        followed: list[str] = []
        for plugin, repository in tagged.items():
            self._tagged_news(plugin, _base(repository), installed.get(plugin), newer, followed)
        return newer, sorted(followed)

    def _tagged_news(
        self, plugin: str, base: str, current: str | None, newer: dict[str, PluginRelease], followed: list[str]
    ) -> None:
        """File a tagged plugin's newer release.

        A repository GitHub doesn't show holds its plugin only; a network or service failure fails the whole look, so
        the news already found stays.
        """
        try:
            tags = self._tags(base, plugin)
            release = self._newest_tag(base, plugin, tags, current) if tags else None
        except LookupError:
            self._unread.append(
                f"{plugin} waits: its repository can't be read. `hz system keep {plugin}` keeps it as installed."
            )
            return
        if tags:
            followed.append(plugin)
        if release is not None:
            newer[plugin] = release

    def pinned(self, timeout: float) -> PinnedPlugins:
        """Ask the releases of every plugin pinned to an exact index version or to a commit of a GitHub repository.

        A plugin from the index is asked on PyPI; one from GitHub through its release tags, and is left out when its
        repository tags no release of it: nothing says where it should go. A plugin from a branch, a folder or a URL
        is never asked. One that can't be asked (offline, rate limit) is reported, never guessed.

        Raises:
            HeinzelError: If the installed versions can't be read safely (from `Installation`).
        """
        exact: list[str] = []
        tagged: dict[str, tuple[str, str]] = {}
        for pin in self._installation.plugin_pins():
            try:
                requirement = Requirement(pin.requirement)
            except InvalidRequirement:
                continue
            name = str(canonicalize_name(requirement.name))
            if pin.kind == "index" and exact_version(requirement) is not None:
                exact.append(name)
            elif (repository := _github(pin)) is not None:
                tagged[name] = repository
        if not exact and not tagged:
            return PinnedPlugins()
        installed = self._installation.installed_versions([*exact, *tagged])
        found = PinnedPlugins()
        for plugin in exact:
            try:
                latest = self._latest(plugin, timeout)
            except (OSError, ValueError) as exc:
                found.unasked[plugin] = f"PyPI couldn't be asked ({exc})"
                continue
            self._sort(found, plugin, installed.get(plugin), latest, "PyPI names no stable release of it")
        for plugin, repository in tagged.items():
            if not self._ask_index(found, plugin, repository, installed.get(plugin), timeout):
                self._ask_tags(found, plugin, _base(repository), installed.get(plugin), timeout)
        return found

    def _ask_index(
        self, found: PinnedPlugins, name: str, repository: tuple[str, str], current: str | None, timeout: float
    ) -> bool:
        """File a first-party plugin pinned to a GitHub commit under `to_index` when PyPI has its newest release.

        It was installed from git before its releases went to PyPI; the package index is where it is released now.
        PyPI's files must be exactly files of the published GitHub Release of that version (the same SHA-256), so a
        project of that name on PyPI that the plugin's own repository did not release is never installed, and a
        private plugin, which PyPI doesn't have, stays. A release older than the installed version never moves it
        back. Whatever can't be asked or doesn't match leaves the plugin to its release tags (False).
        """
        if current is None or (repository[0].lower(), repository[1].lower().removesuffix(".git")) not in FIRST_PARTY:
            return False
        try:
            latest = self._latest(name, timeout)
            if latest is None or Version(latest.version) < Version(current):
                return False
            files = self._index_digests(name, latest.version, timeout)
            released = self._release_digests(_base(repository), name, latest.version)
        except (OSError, ValueError, LookupError):
            return False
        if not files or not files <= released:
            return False
        found.to_index[name] = latest
        return True

    def _index_digests(self, name: str, version: str, timeout: float) -> set[str]:
        """The SHA-256 of each file of release `version` on PyPI; empty when one is yanked or has no digest."""
        return self._index_files(name, version, timeout)[0]

    def _index_files(self, name: str, version: str, timeout: float) -> tuple[set[str], datetime | None]:
        """The SHA-256 of each file of release `version` on PyPI, and when the last one was uploaded.

        Empty digests when a file is yanked or has no digest; no time when a file has none (it can't be bounded).
        """
        url = f"{PYPI}/pypi/{urllib.parse.quote(name)}/{urllib.parse.quote(version)}/json"
        data: object = self._fetch(url, timeout)
        files = cast("dict[str, object]", data).get("urls") if isinstance(data, dict) else None
        if not isinstance(files, list):
            return set(), None
        digests: set[str] = set()
        listed = cast("list[object]", files)
        uploads = _uploads(listed)
        for entry in listed:
            item = cast("dict[str, Any]", entry) if isinstance(entry, dict) else {}
            digest = cast("dict[str, Any]", item.get("digests") or {}).get("sha256")
            if item.get("yanked") or not isinstance(digest, str) or not SHA256.fullmatch(digest):
                return set(), None
            digests.add(digest)
        return digests, (max(uploads) if uploads and len(uploads) == len(listed) else None)

    def _release_digests(self, base: str, name: str, version: str) -> set[str]:
        """The SHA-256 of each file of the published GitHub Release `<name>/v<version>`; empty for a draft.

        Raises:
            LookupError: If the repository has no such Release.
        """
        release: object = self._get()(f"{base}/releases/tags/{urllib.parse.quote(name)}/v{urllib.parse.quote(version)}")
        item = cast("dict[str, Any]", release) if isinstance(release, dict) else {}
        if item.get("draft") or item.get("prerelease") or not isinstance(item.get("assets"), list):
            return set()
        digests: set[str] = set()
        for asset in cast("list[object]", item["assets"]):
            digest = cast("dict[str, Any]", asset).get("digest") if isinstance(asset, dict) else None
            if isinstance(digest, str) and SHA256.fullmatch(digest.removeprefix("sha256:")):
                digests.add(digest.removeprefix("sha256:"))
        return digests

    def _ask_tags(self, found: PinnedPlugins, name: str, base: str, current: str | None, timeout: float) -> None:
        """Sort a plugin pinned to a GitHub commit by its newest release tag; one without tags is left out.

        A newer tag counts only when its commit says the tag's version, as for automatic updates.
        """
        try:
            tags = self._tags(base, name)
            if not tags:
                return
            version = max(tags)
            release = self._tagged(base, name, str(version), tags[version])
            if (
                release is not None
                and current is not None
                and _newer(release.version, current)
                and self.release_requires(name, release, timeout) is None
            ):
                found.unasked[name] = f"its tag v{release.version} names a commit that doesn't say that version"
                return
        except (OSError, ValueError, LookupError) as exc:
            found.unasked[name] = f"GitHub couldn't be asked ({exc})"
            return
        self._sort(found, name, current, release, "its newest release tag names no commit")

    @staticmethod
    def _sort(found: PinnedPlugins, name: str, current: str | None, latest: PluginRelease | None, missing: str) -> None:
        """File one pinned plugin: newer release, exactly the newest, ahead of it, or not asked."""
        if current is None:
            found.unasked[name] = "its installed version couldn't be read"
        elif latest is None:
            found.unasked[name] = missing
        elif _newer(latest.version, current):
            found.newer[name] = latest
        elif _same(latest.version, current):
            found.current.append(name)
        else:  # a pre-release, a yanked release or an untagged commit: newer than anything an update could install
            found.ahead[name] = latest.version

    def _indexed(
        self, indexed: dict[str, Requirement], installed: dict[str, str], timeout: float
    ) -> dict[str, PluginRelease]:
        """Each index plugin whose latest stable release is newer than the installed one and allowed by its pin.

        An exact pin that keeps a newer release out gets one held line, naming the update that moves it.
        """
        newer: dict[str, PluginRelease] = {}
        for name, requirement in indexed.items():
            current = installed.get(name)
            latest = self._latest(name, timeout)
            if current is None or latest is None or not _newer(latest.version, current):
                continue
            if not requirement.specifier.contains(latest.version):
                if (pinned := exact_version(requirement)) is not None:
                    self._pinned_out.append(
                        f"{name} {latest.version} waits: it is pinned to {pinned}; `hz system update` moves it and "
                        "then it follows the package index."
                    )
                continue
            newer[name] = latest
        return newer

    def _newest_tag(
        self, base: str, name: str, tags: dict[Version, dict[str, Any]], current: str | None
    ) -> PluginRelease | None:
        """The newest tagged release when it is newer than `current`, with its commit."""
        version = max(tags)
        if current is None or not _newer(str(version), current):
            return None
        return self._tagged(base, name, str(version), tags[version])

    def _tags(self, base: str, name: str) -> dict[Version, dict[str, Any]]:
        """The stable release tags `<name>/vX.Y.Z` of a repository, by version, with the git object each names.

        Listed first by an anonymous `git ls-remote` over github.com's git smart HTTP, which has no per-address hourly
        limit like the REST API's; a repository it can't read (a private one, no git) is asked through the REST API.
        """
        try:
            listing: object = _listed(_ls_remote(*_repository(base), f"refs/tags/{name}/v*", LS_REMOTE_SECONDS))
        except OSError:
            listing = self._get()(f"{base}/git/matching-refs/tags/{urllib.parse.quote(name)}/v")
        if not isinstance(listing, list):
            return {}
        prefix = f"refs/tags/{name}/v"
        tags: dict[Version, dict[str, Any]] = {}
        for entry in cast("list[object]", listing)[:MAX_TAGS]:
            item = cast("dict[str, Any]", entry) if isinstance(entry, dict) else {}
            ref, target = item.get("ref"), item.get("object")
            if not isinstance(ref, str) or not ref.startswith(prefix) or not isinstance(target, dict):
                continue
            text = ref.removeprefix(prefix)
            try:
                version = Version(text)
            except InvalidVersion:
                continue
            if str(version) == text and not (version.is_prerelease or version.is_devrelease or version.local):
                tags[version] = cast("dict[str, Any]", target)
        return tags

    def _target(self, base: str, target: dict[str, Any]) -> tuple[str, datetime | None] | None:
        """The commit a tag's git object names, and when an annotated tag was made; None for anything else."""
        sha, kind, made = target.get("sha"), target.get("type"), None
        if kind == "tag" and isinstance(sha, str):
            tag = cast("dict[str, Any]", self._get()(f"{base}/git/tags/{sha}"))
            inner = cast("dict[str, Any]", tag.get("object") or {})
            sha, kind = inner.get("sha"), inner.get("type")
            made = _when(cast("dict[str, Any]", tag.get("tagger") or {}).get("date"))
        if kind != "commit" or not isinstance(sha, str) or not COMMIT.fullmatch(sha):
            return None
        return sha, made

    def _tagged(self, base: str, name: str, version: str, target: dict[str, Any]) -> PluginRelease | None:
        """A tagged release with its commit, as old as its published GitHub Release.

        Git dates can be set by anyone (a backdated commit would age at once), so the age is the Release's
        `published_at`, never earlier than its commit or, for an annotated tag, the tag. A tag without a published
        Release has no age (`uploaded_at` None): it counts as too new and is never announced.
        """
        named = self._target(base, target)
        if named is None:
            return None
        sha, made = named
        commit = cast("dict[str, Any]", self._get()(f"{base}/commits/{sha}"))
        committed = _when(
            cast("dict[str, Any]", cast("dict[str, Any]", commit.get("commit") or {}).get("committer") or {}).get(
                "date"
            )
        )
        published = self._published(base, name, version)
        when = None if published is None else max(d for d in (published, committed, made) if d is not None)
        return PluginRelease(version, when, commit=sha)

    def _published(self, base: str, name: str, version: str) -> datetime | None:
        """When the GitHub Release of the tag `<name>/v<version>` was published; None without one, or for a draft."""
        try:
            release: object = self._get()(
                f"{base}/releases/tags/{urllib.parse.quote(name)}/v{urllib.parse.quote(version)}"
            )
        except LookupError:
            return None
        if not isinstance(release, dict):
            return None
        item = cast("dict[str, Any]", release)
        if item.get("draft") or item.get("prerelease"):
            return None
        return _when(item.get("published_at"))

    def tag_commit(self, name: str, version: str, timeout: float) -> str | None:
        """The commit the tag `<name>/v<version>` of a plugin pinned to a GitHub commit names now.

        None when the plugin isn't pinned so or the tag is gone (`LookupError`). GitHub is given its own time limit.

        Raises:
            OSError: If GitHub can't be reached.
        """
        del timeout
        for pin in self._installation.plugin_pins():
            repository = _github(pin)
            if repository is None or canonicalize_name(Requirement(pin.requirement).name) != name:
                continue
            base = _base(repository)
            ref_name = f"refs/tags/{name}/v{version}"
            try:  # anonymous git first: no REST API request for a public repository
                return _named(_ls_remote(*repository, ref_name, LS_REMOTE_SECONDS), ref_name)
            except OSError:
                pass
            try:
                ref = self._get()(f"{base}/git/ref/tags/{urllib.parse.quote(name)}/v{urllib.parse.quote(version)}")
                named = self._target(base, cast("dict[str, Any]", ref).get("object") or {})
            except LookupError:
                return None
            return None if named is None else named[0]
        return None

    def announceable(self, timeout: float, old_enough: Callable[[PluginRelease], bool]) -> PluginNews:
        """The newer releases that are `old_enough` and can move with what they need; dependencies first.

        A release whose plugin needs another plugin newer moves only with that plugin's own release, in the same
        update; when that one can't move (too new, held, not released), it waits too, and so does a release that an
        installed plugin doesn't allow. One line says so for each. A tagged release must say the version of its tag.
        When `old_enough` also has `waiting(name, release)` (an `AgeGate`), a release still too new gets its line too,
        with when automatic updates accept it.

        Raises:
            HeinzelError: If the installed versions can't be read safely (from `Installation`).
        """
        found = self.newer_releases(timeout)
        followed = list(self._followed)
        at_once = self._at_once(found, old_enough, timeout)
        moving = {
            name: replace(release, attested_until=at_once[name]) if name in at_once else release
            for name, release in found.items()
            if name in at_once or old_enough(release)
        }
        held: list[str] = [*self._pinned_out, *self._unread]  # a pin never moves by itself: say which update moves it
        too_new: Callable[[str, PluginRelease], str | None] | None = getattr(old_enough, "waiting", None)
        if too_new is not None:
            held += [
                line
                for name, release in found.items()
                if name not in at_once and (line := too_new(name, release)) is not None
            ]
        for name, release in found.items():
            if release.commit is not None and release.uploaded_at is None:
                held.append(f"{name} {release.version} waits: {UNRELEASED}.")
                moving.pop(name, None)
        needs: dict[str, list[str]] = {}
        for name, release in list(moving.items()):
            lines = self.release_requires(name, release, timeout)
            if lines is None:
                held.append(f"{name} {release.version} waits: its tag names a commit that doesn't say that version.")
                del moving[name]
            else:
                needs[name] = lines
        if not moving:
            return PluginNews({}, held, followed)
        names = [canonicalize_name(Requirement(pin.requirement).name) for pin in self._installation.plugin_pins()]
        installed = self._installation.installed_versions(names)
        requires = {name: self._requires(name) for name in installed}
        order, waiting = closure(
            installed,
            requires,
            {name: release.version for name, release in moving.items()},
            needs,
            {name: release.version for name, release in found.items()},
        )
        return PluginNews({name: moving[name] for name in order}, [*held, *waiting], followed)

    def _at_once(
        self, found: dict[str, PluginRelease], old_enough: Callable[[PluginRelease], bool], timeout: float
    ) -> dict[str, datetime]:
        """The releases too new for the gate that install at once, each with its cutoff.

        On edge, first-party ones whose files are attested; the cutoff is the upload time of the last file verified.

        Only a gate that says `edge` asks; a release from PyPI only (a tagged one installs from its commit, which no
        attestation covers); and only when `attested_until` proves it. Everything else keeps the minimum age.
        """
        if not getattr(old_enough, "edge", False):
            return {}
        cutoffs: dict[str, datetime] = {}
        for name, release in found.items():
            if release.commit is None and not old_enough(release):
                until = self.attested_until(name, release.version, timeout)
                if until is not None:
                    cutoffs[name] = until
        return cutoffs

    def attested(self, name: str, version: str, timeout: float) -> bool:
        """Whether every file of release `version` of `name` on PyPI passes `attested_until`."""
        return self.attested_until(name, version, timeout) is not None

    def attested_until(self, name: str, version: str, timeout: float) -> datetime | None:
        """The upload time of the last file of release `version` of `name`, when every file passes the gate; else None.

        The release must be a published GitHub Release (no draft, no pre-release) of the first-party plugin repository
        on the tag `<name>/v<version>`, PyPI's files must be exactly files of it (the same SHA-256, none yanked), and
        each one must carry a statement of the release workflow's build provenance (`_plugin_attestation`: the
        signature is not verified, so this is what the statement's writer says, not proof the workflow built it).
        Fail closed: anything that can't be read or doesn't match is None. The install must resolve nothing uploaded
        after this time: files added to the version later are never installed.
        """
        try:
            files, last = self._index_files(name, version, timeout)
            released = self._release_digests(PLUGINS_REPOSITORY, name, version)
        except (OSError, ValueError, LookupError):
            return None
        github = self._get()
        return (
            last
            if last is not None and files and files <= released and all(_attested(github, d) for d in files)
            else None
        )

    def release_requires(self, name: str, release: PluginRelease, timeout: float) -> list[str] | None:
        """What a new release needs, from its metadata (PyPI, or its tag's commit); None when it says another version.

        Raises:
            OSError: If PyPI or GitHub can't be reached.
            ValueError: If an answer isn't the JSON they send.
        """
        if release.commit is None:
            url = f"{PYPI}/pypi/{urllib.parse.quote(name)}/{urllib.parse.quote(release.version)}/json"
            data: object = self._fetch(url, timeout)
            info = cast("dict[str, Any]", data).get("info") if isinstance(data, dict) else None
            lines = cast("dict[str, Any]", info).get("requires_dist") if isinstance(info, dict) else None
            return [str(line) for line in cast("list[object]", lines)] if isinstance(lines, list) else []
        for pin in self._installation.plugin_pins():
            repository = _github(pin)
            if repository is None or canonicalize_name(Requirement(pin.requirement).name) != name:
                continue
            base = _base(repository)
            project = github_project_at(self._get(), base, release.commit, pin.subdirectory)
            if str(project.get("version") or "") != release.version:
                return None
            dependencies: object = project.get("dependencies") or []
            return [str(line) for line in cast("list[object]", dependencies)] if isinstance(dependencies, list) else []
        return None

    def _latest(self, name: str, timeout: float) -> PluginRelease | None:
        """The highest stable release on PyPI none of whose files is yanked, with its last upload time.

        The last one: a file added today to an older release is as new as today.
        """
        found = self.releases(name, timeout)
        return found[0] if found else None

    def releases(self, name: str, timeout: float) -> list[PluginRelease]:
        """Every stable release on PyPI none of whose files is yanked, newest first, each with its last upload time.

        Raises:
            OSError: If PyPI can't be reached or answers with an error.
            ValueError: If the answer is too large or not JSON.
        """
        data: object = self._fetch(f"{PYPI}/pypi/{urllib.parse.quote(name)}/json", timeout)
        releases = cast("dict[str, object]", data).get("releases") if isinstance(data, dict) else None
        if not isinstance(releases, dict):
            return []
        found: list[tuple[Version, datetime | None]] = []
        for version, files in cast("dict[str, object]", releases).items():
            try:
                parsed = Version(version)
            except InvalidVersion:
                continue
            uploads = _uploads(files)
            if parsed.is_prerelease or parsed.is_devrelease or uploads is None:
                continue
            found.append((parsed, max(uploads, default=None)))
        return [PluginRelease(str(version), uploaded) for version, uploaded in sorted(found, reverse=True)]

    def release(self, name: str, version: str, timeout: float) -> PluginRelease | None:
        """Release `version` of `name` on PyPI with its last upload time; None if it's missing, yanked or has no files.

        Raises:
            OSError: If PyPI can't be reached or answers with an error.
            ValueError: If the answer is too large or not JSON.
        """
        url = f"{PYPI}/pypi/{urllib.parse.quote(name)}/{urllib.parse.quote(version)}/json"
        data: object = self._fetch(url, timeout)
        files = cast("dict[str, object]", data).get("urls") if isinstance(data, dict) else None
        uploads = _uploads(files)
        return None if not uploads else PluginRelease(version, max(uploads))


def _uploads(files: object) -> list[datetime] | None:
    """When each file of a release was uploaded; None for a release with no files or a yanked one."""
    if not isinstance(files, list) or not files:
        return None
    times: list[datetime] = []
    for entry in cast("list[object]", files):
        if not isinstance(entry, dict):
            return None
        item = cast("dict[str, object]", entry)
        if item.get("yanked"):
            return None
        stamp = item.get("upload_time_iso_8601")
        if isinstance(stamp, str):
            try:
                times.append(datetime.fromisoformat(stamp))
            except ValueError:
                continue
    return times


def closure(
    installed: dict[str, str],
    requires: dict[str, list[str]],
    moving: dict[str, str],
    needs: dict[str, list[str]],
    known: dict[str, str],
) -> tuple[list[str], list[str]]:
    """Which of the `moving` plugin releases can move together, dependencies first, and a line for each that waits.

    `installed` and `requires` are the plugins as they are; `moving` maps each candidate to its new version and `needs`
    to what that version requires; `known` holds every newer release found, also those too new to move. A candidate
    waits when it needs another plugin at a version that won't be there, or when a plugin that stays doesn't allow it.
    Only plugins in the graph count: hz itself and other packages are left to uv.
    """
    graph = _Graph(installed, requires, dict(moving), needs, known)
    held: list[str] = []
    while (line := graph.one_waits()) is not None:
        held.append(line)
    order: list[str] = []
    seen: set[str] = set()

    def visit(name: str) -> None:
        if name in seen:
            return
        seen.add(name)
        for dependency in sorted(_edges(needs.get(name, []), set(graph.moving) - {name})):
            visit(dependency)
        order.append(name)

    for name in sorted(graph.moving):
        visit(name)
    return order, held


@dataclass
class _Graph:
    """The installed plugins and the releases that may still move, for `closure`."""

    installed: dict[str, str]
    requires: dict[str, list[str]]
    moving: dict[str, str]
    needs: dict[str, list[str]]
    known: dict[str, str]

    def one_waits(self) -> str | None:
        """Take the first release that can't move out of `moving`, and say why; None when all of them can."""
        plugins = set(self.installed) | set(self.moving)
        for name in sorted(plugins):
            lines = self.needs.get(name, []) if name in self.moving else self.requires.get(name, [])
            for dependency, specifier in sorted(_edges(lines, plugins - {name}).items()):
                version = self.moving.get(dependency) or self.installed.get(dependency)
                if version is None or specifier.contains(version, prereleases=True):
                    continue
                if name in self.moving:
                    why, new = self._why(dependency, specifier), self.moving.pop(name)
                    return f"{name} {new} waits for {dependency}: it needs {dependency}{specifier}, {why}."
                if dependency in self.moving:
                    new = self.moving.pop(dependency)
                    return f"{dependency} {new} waits: {name} {self.installed[name]} needs {dependency}{specifier}."
        return None

    def _why(self, dependency: str, specifier: SpecifierSet) -> str:
        if dependency in self.moving:
            return f"which would move to {self.moving[dependency]}"
        if dependency in self.known and specifier.contains(self.known[dependency], prereleases=True):
            return f"whose update to {self.known[dependency]} can't be installed yet"
        return "and no release of it that does is known yet"


def _edges(lines: Iterable[str], plugins: set[str]) -> dict[str, SpecifierSet]:
    """What `lines` (`Requires-Dist`) require of `plugins`, by name; extras and other platforms left out."""
    edges: dict[str, SpecifierSet] = {}
    for line in lines:
        try:
            requirement = Requirement(line)
            if requirement.marker is not None and not requirement.marker.evaluate({"extra": ""}):
                continue
        except (InvalidRequirement, UndefinedEnvironmentName):
            continue
        name = canonicalize_name(requirement.name)
        if name in plugins:
            edges[name] = edges.get(name, SpecifierSet()) & requirement.specifier
    return edges


def _ls_remote(owner: str, repository: str, pattern: str, timeout: float) -> list[tuple[str, str]]:
    """The refs matching `pattern` of a public github.com repository with their objects, `^{}` lines included.

    Asked anonymously: no token, no credential helper, no configuration of the user's that could add one. The seam
    tests fake.

    Raises:
        OSError: If git is missing, the repository can't be read anonymously, or it takes too long.
    """
    git = shutil.which("git")
    if git is None:
        msg = "git is not installed"
        raise OSError(msg)
    url = f"https://github.com/{urllib.parse.quote(owner)}/{urllib.parse.quote(repository)}.git"
    try:
        result = subprocess.run(  # noqa: S603 - resolved git, fixed arguments, no shell
            [git, "-c", "credential.helper=", "ls-remote", "--tags", "--", url, pattern],
            capture_output=True,
            text=True,
            check=False,
            timeout=timeout,
            env=subprocess_environment() | ANONYMOUS_GIT,
        )
    except subprocess.TimeoutExpired as exc:
        msg = f"git ls-remote {url} timed out"
        raise OSError(msg) from exc
    if result.returncode != 0:
        raise OSError(result.stderr.strip() or f"git ls-remote {url} failed")
    pairs: list[tuple[str, str]] = []
    for line in result.stdout.splitlines():
        sha, _, ref = line.partition("\t")
        if COMMIT.fullmatch(sha) and ref:
            pairs.append((ref, sha))
    return pairs


def _listed(pairs: list[tuple[str, str]]) -> list[dict[str, Any]]:
    """`git ls-remote` pairs in the REST API's `matching-refs` shape: an annotated tag names its tag object."""
    peeled = {ref.removesuffix("^{}") for ref, _ in pairs if ref.endswith("^{}")}
    return [
        {"ref": ref, "object": {"type": "tag" if ref in peeled else "commit", "sha": sha}}
        for ref, sha in sorted(pairs)
        if not ref.endswith("^{}")
    ]


def _named(pairs: list[tuple[str, str]], ref: str) -> str | None:
    """The commit `ref` names in `git ls-remote` pairs: the peeled one of an annotated tag; None without the tag."""
    found = dict(pairs)
    return found.get(f"{ref}^{{}}") or found.get(ref)


def _repository(base: str) -> tuple[str, str]:
    """Owner and repository of a GitHub API path made by `_base`."""
    _, owner, repository = base.split("/")
    return urllib.parse.unquote(owner), urllib.parse.unquote(repository)


def _base(repository: tuple[str, str]) -> str:
    """The GitHub API path of a repository."""
    return f"repos/{urllib.parse.quote(repository[0])}/{urllib.parse.quote(repository[1])}"


def _github(pin: CorePin) -> tuple[str, str] | None:
    """Owner and repository of a plugin pinned to a full commit of a GitHub repository; None for any other pin."""
    if pin.kind != "commit" or pin.git is None or not COMMIT.fullmatch(pin.ref or ""):
        return None
    return PluginSource(kind="git", name=None, url=pin.git).github


def exact_version(requirement: Requirement) -> str | None:
    """The version of a requirement that is one exact pin (`name==1.2.3`); None for a range, a wildcard or a URL."""
    specifiers = list(requirement.specifier)
    if requirement.url is not None or len(specifiers) != 1:
        return None
    only = specifiers[0]
    return only.version if only.operator == "==" and not only.version.endswith(".*") else None


def _same(version: str, current: str) -> bool:
    try:
        return Version(version) == Version(current)
    except InvalidVersion:
        return False


def _newer(version: str, current: str) -> bool:
    try:
        return Version(version) > Version(current)
    except InvalidVersion:
        return False


def _when(stamp: object) -> datetime | None:
    try:
        return datetime.fromisoformat(stamp) if isinstance(stamp, str) else None
    except ValueError:
        return None


def plugin_releases(installation: Installation, kernel: Kernel) -> PluginReleases:
    """The system module's `PluginReleases`: PyPI for plugins that follow the index, GitHub for tagged ones.

    GitHub is read through the gh CLI when it is installed (your login), else with the plugin settings' token.
    """
    from heinzel.modules.system.plugin._models import PluginSettings  # noqa: PLC0415 - the submodule's settings

    token = kernel.resolve(PluginSettings).github_token if kernel.provides(PluginSettings) else None
    return PyPIPluginReleases(installation, github=github_getter(token))

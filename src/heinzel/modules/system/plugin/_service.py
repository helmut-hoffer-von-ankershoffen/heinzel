"""Service of the plugin module: plugins are extra requirements of Heinzelmännchen's uv tool environment (ADR 0006).

Adding one runs its code with your rights, so `add` first shows what it would install (source, version, publisher,
pinned to the commit or release it read) and installs only with `confirm`; every change is recorded in
`<data_dir>/plugins.jsonl` (ADR 0047).
"""

import base64
import contextlib
import hashlib
import json
import logging
import re
import shlex
import subprocess
import tempfile
import threading
import time
import tomllib
import urllib.error
from collections.abc import Callable, Collection, Generator, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from http import HTTPStatus
from importlib.metadata import Distribution, distributions, entry_points
from importlib.resources import files
from pathlib import Path
from typing import Any, Literal, cast
from urllib.parse import quote, unquote, urlencode, urlsplit

from packaging.requirements import InvalidRequirement, Requirement
from packaging.utils import canonicalize_name
from packaging.version import InvalidVersion, Version

from heinzel import Check, HeinzelError, Kernel, NoticeKind, Notifications, Progress, ResolveWhen, Status, __version__
from heinzel._phases import Phases
from heinzel.kernel import (
    CORE_DISTRIBUTION,
    ENTRY_POINT_GROUP,
    KERNEL_SECTION,
    ConfigEditor,
    DaemonInstallationLifecycle,
    DaemonMutationScope,
    IndexPluginPin,
    Installation,
    LayerLet,
    ModuleRecord,
    OperationLet,
    PlaybookLet,
    ProviderLet,
    SignalLet,
    ThemeLet,
    subprocess_environment,
)
from heinzel.kernel._logging import get_logger, log_event, step
from heinzel.modules.system._github import GITHUB_API, RateLimitedError
from heinzel.modules.system.plugin._feed import feed_showcase, load_feed, raw_image_size, raw_text, soundscape_hints
from heinzel.modules.system.plugin._models import (
    Action,
    AvailablePlugin,
    CoreExtra,
    ExtraChange,
    PluginBinding,
    PluginCandidate,
    PluginChange,
    PluginEvent,
    PluginInfo,
    PluginLayer,
    PluginNeed,
    PluginOperation,
    PluginPending,
    PluginPendingChange,
    PluginRepair,
    PluginRestore,
    PluginSearch,
    PluginSettings,
    PluginShowcase,
    PluginUnpin,
    RecordedPlugin,
    Source,
    plugin_kinds,
)
from heinzel.modules.system.plugin._receipts import PluginReceipts
from heinzel.modules.system.plugin._showcase import public_showcase, raw_showcase
from heinzel.modules.system.plugin._sources import (
    NAME,
    NEEDS,
    PREFIX,
    SAFE_PART,
    JsonGetter,
    Metadata,
    Origin,
    PluginSource,
    Sibling,
    browser_url,
    dependents,
    from_github,
    from_local,
    from_pypi,
    git_credentials,
    github_getter,
    github_project_at,
    installed_repository_url,
    local_getter,
    parse,
    pypi_get,
    repository_url,
    required_by,
    siblings_from_github,
)

log = get_logger("plugin")

TEMPLATE = "gh:helmut-hoffer-von-ankershoffen/heinzel"
REPOSITORY = "https://github.com/helmut-hoffer-von-ankershoffen/heinzel"
MAINTAINERS = "Heinzelmännchen maintainers"
SEARCH_TTL_SECONDS = 60.0
"""How long a complete Discover answer is kept before GitHub is asked again."""
_PUBLISHED_REPOSITORY = re.compile(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+")
_PUBLISHED_DIRECTORY = re.compile(r"\.|[A-Za-z0-9_][A-Za-z0-9_./-]{0,200}")
_CATALOG_CACHE: dict[str, list[tuple[str, str, str]]] = {}
"""Last successfully read source metadata; a transient source outage retains its catalog."""
TOPIC = "heinzel-plugin"
GITHUB_SEARCH = "https://api.github.com/search/repositories"
GITHUB_REPOS = "https://api.github.com/repos"
MANIFEST = "heinzel-plugins.toml"
PAGE_SIZE = 100
MAX_CATALOG_BYTES = 512 * 1024
CATALOG_ROW_FIELDS = 3
TIMEOUT = 10
VERIFY_LABEL = "Verifying the plugin installation"
RECORD_LABEL = "Recording the add"
BIND_LABEL = "Set up which connector serves what"
BIND_NOTE = (
    "A company plugin among them then sets which connector serves what, as its playbook recommends; a connector you "
    "chose stays yours, and the result lists each binding."
)
"""Said before an add: what the bind step may write. The bindings themselves are known only once it is installed."""
KEPT_NEEDS = frozenset({"installed", "updated", "present"})
"""States of a needed plugin that is installed after the add: its playbook's bindings are set too."""
"""Seconds to wait for GitHub before searching without it."""
HISTORY = "plugins.jsonl"
RESTORE = "hz system plugin restore"
"""The command that adds back the recorded plugins the environment lacks (25i3)."""


def distributions_in_spec(spec: str) -> set[str]:
    """Best-effort guess of the distribution a spec installs, so adding a plugin again replaces the old copy."""
    names: set[str] = set()
    with contextlib.suppress(InvalidRequirement):
        names.add(canonicalize_name(Requirement(spec).name))
    parts = urlsplit(spec.split(" @ ", 1)[-1].removeprefix("git+"))
    key, _, subdirectory = parts.fragment.partition("=")
    if key == "subdirectory" and subdirectory.strip("/"):
        # A monorepo: the plugin is named after its directory, not after the repository or the ref.
        tail = subdirectory.rstrip("/").rsplit("/", 1)[-1]
    else:
        # The ref after `@` may hold slashes (`@feat/x`), so the repository is what comes before it.
        tail = parts.path.split("@", 1)[0].rstrip("/").rsplit("/", 1)[-1].removesuffix(".git")
    if tail:
        names.add(canonicalize_name(tail))
    return names


TEMPLATE_OPERATIONS = frozenset({"info"})
"""Operations every plugin scaffolded from the template has (`hz <name> info`): no feature of its own."""


def short_name(distribution: str) -> str:
    """`heinzel-clock` → `clock`."""
    return canonicalize_name(distribution).removeprefix(PREFIX)


@dataclass
class _PackageMutation:
    scope: DaemonMutationScope
    initial: str
    generation: str | None = None


class PluginService:
    """Lists, adds, removes, enables, disables and scaffolds plugins."""

    def __init__(
        self,
        kernel: Kernel,
        installation: Installation,
        settings: PluginSettings,
        *,
        lifecycle: DaemonInstallationLifecycle | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        """Create the service; the kernel, the installation and the settings are injected."""
        self._kernel = kernel
        self._installation = installation
        self._settings = settings
        self._lifecycle = lifecycle
        self._changing = threading.Lock()
        self._receipts = PluginReceipts(kernel.settings.state_dir)
        self.github_api: JsonGetter = github_getter(settings.github_token)
        """Reads the GitHub API for `add`; tests replace it."""
        self.pypi: JsonGetter = pypi_get
        """Reads PyPI's JSON API for `add`; tests replace it."""
        self.feed: Callable[[], list[dict[str, Any]]] = self._read_feed
        """Reads the published static catalog (no GitHub request); tests replace it."""
        self.raw_text = raw_text
        """Reads a small public file from raw.githubusercontent.com; tests replace it."""
        self.raw_size = raw_image_size
        """The size and type of a public file from raw.githubusercontent.com; tests replace it."""
        self._catalog_warnings: list[str] = []
        self._clock = clock
        self._searches: dict[tuple[str, tuple[str, ...]], tuple[float, PluginSearch]] = {}
        """Discover answers by (words, catalogs): the time they stop counting and what they said."""
        self._pending_signature: tuple[tuple[str, str, str | None], ...] = ()
        self._pending_themes: dict[str, list[str]] = {}
        self._unreadable: set[str] = set()
        """Installed plugin versions whose catalog entry couldn't be read for a repair, so it isn't asked again."""

        self._published_repositories: set[str] = set()
        self.distributions: Mapping[str, Distribution] | None = None
        """Installed plugin distributions by canonical name; read from the entry points when None (tests set it)."""

    def showcase(self, spec: str) -> PluginShowcase:
        """Read a public plugin's immutable screenshots before installation.

        Raises:
            HeinzelError: If the specification or public media is unsafe.
            OSError: If public source metadata cannot be read.
            ValueError: If public metadata is malformed.
        """
        spec = spec.strip()
        origin: Origin
        resolved, origin = spec, "user"
        if spec.replace("-", "").isalnum():
            wanted = canonicalize_name(spec if spec.startswith(PREFIX) else PREFIX + spec)
            matches = [entry for entry in self.search(spec.removeprefix(PREFIX)).plugins if entry.name == wanted]
            if len(matches) > 1:
                message = "Several plugins have that name; preview an exact catalog specification"
                raise HeinzelError(message)
            if matches:
                resolved, origin = matches[0].install_spec, "catalog"
        try:
            return self._preview(parse(resolved, origin=origin))
        except RateLimitedError as error:
            raise HeinzelError(error.message()) from error
        except (OSError, ValueError, KeyError, TypeError) as error:
            message = "The plugin's public previews could not be read. Try again or open its owning repository."
            raise HeinzelError(message) from error

    def _preview(self, source: PluginSource) -> PluginShowcase:
        """Preview a source, spending a GitHub API request only when nothing cheaper can answer.

        Order: the published catalog (if it describes this very revision), then the pinned revision's own files on
        raw.githubusercontent.com, then the GitHub API (to resolve a branch, or to list undeclared soundscapes).
        """
        hints: list[str] = []
        try:
            catalog = self.feed()
            published = feed_showcase(source, catalog)
            hints = soundscape_hints(source, catalog)
        except (OSError, ValueError):
            published = None  # the catalog is an optimisation; GitHub can still answer
        if published is not None:
            return published
        pinned = raw_showcase(source, self.raw_text, self.raw_size, hints)
        if pinned is None:
            return public_showcase(source, self.github_api)
        gallery, discover = pinned
        if not discover:
            return gallery
        try:
            return public_showcase(source, self.github_api)
        except (OSError, ValueError, KeyError, TypeError):
            note = " Soundscape links could not be listed right now."
            return gallery.model_copy(update={"notice": gallery.notice + note})

    def _read_feed(self) -> list[dict[str, Any]]:
        url = self._settings.catalog_feed
        if not url:
            return []
        return load_feed(url, self._kernel.settings.cache_dir)

    # Listing.

    def installed(self, *, fresh: bool = False) -> list[PluginInfo]:
        """Read this process's loaded plugin inventory, or explicitly reconcile the installed environment.

        Raises:
            HeinzelError: If the requested fresh interpreter cannot read the installed environment.
        """
        if fresh:
            # The child uses the default snapshot path; forwarding --fresh would recursively spawn interpreters.
            return self._fresh_list()
        return self._loaded_inventory()

    def pending(self) -> PluginPending:
        """What a restart would load: the installed plugin distributions now, against what this server loaded.

        Both sides are read in this process (installed metadata and the kernel's origins), so a poll costs
        milliseconds. Only when the difference is new does one fresh interpreter ask which themes it brings.
        """
        loaded = self._loaded_versions()
        installed = {name: dist.version for name, dist in self._plugin_distributions().items()}
        names = {name: dist.name for name, dist in self._plugin_distributions().items()}
        found: list[tuple[str, str, str | None]] = []
        for name, version in sorted(installed.items()):
            if name not in loaded:
                found.append((names[name], "installed", version))
            elif loaded[name] not in {None, version}:
                found.append((names[name], "updated", version))
        found.extend((name, "removed", None) for name in sorted(loaded) if name not in installed)
        if not found:
            return PluginPending(changes=[], restart_required=False)
        signature = tuple(found)
        if signature != self._pending_signature:
            self._pending_themes = self._themes_of_changed()
            self._pending_signature = signature
        changes = [
            PluginPendingChange(
                distribution=name,
                change=cast("Literal['installed', 'removed', 'updated']", change),
                version=version,
                themes=self._pending_themes.get(canonicalize_name(name), []),
            )
            for name, change, version in found
        ]
        return PluginPending(changes=changes, restart_required=True)

    def _loaded_versions(self) -> dict[str, str | None]:
        """Distribution -> the version this server loaded (None when it failed to load: no version to compare)."""
        loaded: dict[str, str | None] = {}
        for record in [*self._kernel.modules, *self._kernel.blocked]:
            if not record.origin.builtin:
                loaded[canonicalize_name(record.origin.distribution)] = record.origin.version
        for name in self._errors_by_distribution():
            loaded.setdefault(name, None)
        return loaded

    def _themes_of_changed(self) -> dict[str, list[str]]:
        """The themes of the installed plugins, from one fresh interpreter; none when it cannot be asked."""
        try:
            return {
                canonicalize_name(info.distribution): list(info.themes or []) for info in self.installed(fresh=True)
            }
        except HeinzelError:
            return {}

    def _loaded_inventory(self) -> list[PluginInfo]:
        """Describe the plugins and modules already loaded by this kernel."""
        visibility: dict[str, bool | None] = {}
        for event in self.history():
            if not event.distribution:
                continue
            distribution_name = canonicalize_name(event.distribution)
            if event.action == "remove":
                visibility.pop(distribution_name, None)
            elif event.action in {"add", "develop"}:
                visibility[distribution_name] = event.private_repository
        records: dict[str, list[ModuleRecord]] = {}
        enabled: dict[str, bool] = {}
        for record in self._kernel.modules:
            if not record.origin.builtin:
                records.setdefault(canonicalize_name(record.origin.distribution), []).append(record)
                enabled[canonicalize_name(record.origin.distribution)] = True
        for record in self._kernel.blocked:
            if not record.origin.builtin:
                distribution_name = canonicalize_name(record.origin.distribution)
                records.setdefault(distribution_name, []).append(record)
                enabled.setdefault(distribution_name, False)
        distributions = self._plugin_distributions()
        errors = self._errors_by_distribution()
        tree = self._kernel.layers()
        plugins: list[PluginInfo] = []
        # What the kernel loaded, blocked or failed to load; with `[hz] plugins_enabled` off, that is nothing.
        for plugin_name in sorted(set(records) | set(errors)):
            mine = sorted(records.get(plugin_name, []), key=lambda r: r.path)
            dist = distributions.get(plugin_name)
            origin = mine[0].origin if mine else None
            homepage = origin.url if origin else None
            kind, url, revision = _source_of(dist, homepage)
            lets = [let for record in mine for let in record.module.lets]
            capabilities = sorted({f"{let.adapter}:{let.capability}" for let in lets if isinstance(let, ProviderLet)})
            themes = sorted({let.name for let in lets if isinstance(let, ThemeLet)})
            playbooks = [r.qualname for r in mine if any(isinstance(let, PlaybookLet) for let in r.module.lets)]
            # Signals a theme follows (ADR 0060) are part of the look, not a capability of their own.
            signals = {let.func for let in lets if isinstance(let, SignalLet)}
            features = any(
                isinstance(let, OperationLet) and let.name not in TEMPLATE_OPERATIONS and let.func not in signals
                for let in lets
            )
            plugins.append(
                PluginInfo(
                    distribution=origin.distribution if origin else (dist.name if dist else plugin_name),
                    # The metadata installed now: the kernel read its origin at start, before an upgrade replaced it.
                    version=dist.version if dist else (origin.version if origin else "unknown"),
                    modules=[r.qualname for r in mine],
                    name=short_name(plugin_name),
                    summary=str(dist.metadata.get("Summary") or "") if dist else "",
                    source_kind=kind,
                    source_url=url,
                    source_path=_source_path(dist),
                    revision=revision,
                    homepage=homepage,
                    first_party=_is_first_party(url or homepage),
                    private_repository=visibility.get(plugin_name),
                    enabled=enabled.get(plugin_name, False) and self._kernel.settings.plugins_enabled,
                    error=errors.get(plugin_name),
                    layers=[
                        PluginLayer(
                            module=let.name,
                            parent=let.parent,
                            site=let.site,
                            label=found.label.value if (found := tree.get(let.name)) else None,
                        )
                        for record in mine
                        for let in record.module.lets
                        if isinstance(let, LayerLet)
                    ],
                    capabilities=capabilities,
                    playbooks=playbooks,
                    themes=themes,
                    kinds=plugin_kinds(
                        capabilities=bool(capabilities),
                        themes=bool(themes),
                        features=features,
                        playbooks=bool(playbooks),
                    ),
                )
            )
        return plugins

    def history(self) -> list[PluginEvent]:
        """Plugin changes carried out on this machine, oldest first."""
        path = self._history_path()
        if not path.is_file():
            return []
        events: list[PluginEvent] = []
        for line in path.read_text(encoding="utf-8").splitlines():
            with contextlib.suppress(ValueError):  # a torn or hand-edited line costs that line, not the history
                events.append(PluginEvent.model_validate_json(line))
        return events

    # The recorded set: what the history says is installed, read back after a rebuilt environment dropped it (25i3).

    def recorded(self) -> dict[str, str] | None:
        """The history folded into `{distribution: requirement}`: the last add wins and a remove deletes the entry.

        None when there is no history or a line of it can't be parsed: nothing is guessed then.
        """
        path = self._history_path()
        try:
            lines = path.read_text(encoding="utf-8").splitlines() if path.is_file() else None
        except (OSError, UnicodeError):
            return None
        if lines is None:
            return None
        found: dict[str, str] = {}
        for line in filter(str.strip, lines):
            try:
                event = PluginEvent.model_validate_json(line)
            except ValueError:
                return None
            if event.distribution is None:
                continue
            name = str(canonicalize_name(event.distribution))
            if event.action == "remove":
                found.pop(name, None)
            elif event.action in {"add", "unpin"} and event.requirement:
                found[name] = event.requirement
            elif event.action == "develop" and event.requirement:
                found[name] = f"{name} @ {Path(event.requirement).as_uri()}"
        return found

    def _missing(self, recorded: Mapping[str, str]) -> list[RecordedPlugin]:
        """Each recorded plugin the environment doesn't have, with the requirement a restore adds it with."""
        present = self._present()
        return [
            RecordedPlugin(distribution=name, requirement=_as_floor(requirement))
            for name, requirement in recorded.items()
            if name not in present
        ]

    def _present(self) -> set[str]:
        """The plugins in the environment: the uv receipt's, or the loaded ones outside a uv tool."""
        requirements = self._installation.requirements()
        if requirements is None:
            return {str(canonicalize_name(p.distribution)) for p in self.installed()}
        present: set[str] = set()
        for item in requirements[1:]:
            with contextlib.suppress(InvalidRequirement):
                present.add(str(canonicalize_name(Requirement(item).name)))
        return present

    def missing_check(self) -> Check:
        """Health: every plugin the history records is in the environment; else each one and the fix."""
        name = "recorded plugins"
        recorded = self.recorded()
        if recorded is None:
            detail = (
                "the plugin history can't be read, so nothing is compared"
                if self._history_path().is_file()
                else "no plugin history, so nothing is compared"
            )
            return Check(name=name, status=Status.UP, detail=detail)
        if not (missing := self._missing(recorded)):
            return Check(name=name, status=Status.UP, detail="every recorded plugin is installed")
        names = ", ".join(p.distribution for p in missing)
        verb = "is" if len(missing) == 1 else "are"
        return Check(
            name=name,
            status=Status.DEGRADED,
            detail=f"{names} {verb} recorded but not installed",
            fix=f"Run `{RESTORE}`",
            cause="Plugins dropped from the environment",
        )

    def restore(self, *, confirm: bool = False) -> PluginRestore:
        """Show the recorded plugins the environment lacks; with `confirm`, add them all back in one add run.

        Each goes in as `RecordedPlugin.requirement` says, through the same package change, checks and record as
        `add`. It never signs in anywhere (ADR 0047: preview first, then confirm).

        Raises:
            HeinzelError: If the history can't be read, another plugin change runs, or installing fails.
        """
        recorded = self.recorded()
        if recorded is None:
            msg = "The plugin history is missing or can't be read, so there is nothing to restore from."
            raise HeinzelError(msg)
        missing = self._missing(recorded)
        if not missing:
            return PluginRestore(
                missing=[], done=confirm, restart_required=False, message="Every recorded plugin is installed."
            )
        names = ", ".join(p.distribution for p in missing)
        if not confirm:
            return PluginRestore(
                missing=missing,
                done=False,
                restart_required=False,
                next=[f"{RESTORE} --confirm"],
                message=f"Recorded but not installed: {names}.",
            )
        with (
            step(log, "plugin.restore.run", operation="restore", plugins=[p.distribution for p in missing]),
            self._mutation() as mutation,
            self._receipts.installing(),
            self._exclusive(),
        ):
            *also, last = [p.requirement for p in missing]
            generation = self._run_package_change(
                self.add_command(last, also),
                "Failed to restore the recorded plugins.",
                f"Restoring {names}",
                self._git_environment(),
                context=(mutation, ()),
                adding=last,
                alongside=frozenset(p.distribution for p in missing[:-1]),
            )
            now = self._versions_now()
            if absent := [p.distribution for p in missing if p.distribution not in now]:
                msg = f"uv finished, but {', '.join(absent)} is not present after the restore."
                raise HeinzelError(msg)
            self._verify_candidate_generation(mutation)
            for plugin in missing:
                self._record(
                    "add", plugin.distribution, requirement=plugin.requirement, version=now[plugin.distribution]
                )
            self._remember_package_change(generation)
        return PluginRestore(
            missing=missing, done=True, restart_required=True, message=f"Added back {names}; restart to load them."
        )

    # Adding.

    def candidate(self, spec: str, *, with_recommended: bool = True) -> PluginCandidate:
        """What `add` would install for `spec`, read from PyPI or GitHub and pinned where it can be.

        It also says which plugins it requires that aren't installed (or are too old), each read from the same catalog
        and installed first, and which it recommends: installed with it too, unless `with_recommended` is False,
        then only offered (ADR 0145).

        Raises:
            HeinzelError: If the source isn't one `add` takes, names a package, repository or ref that doesn't exist, or
                requires a plugin that can't be found in a trusted catalog.
        """
        candidate, metadata = self._read_candidate(spec)
        needs = [*candidate.needs, *self._needs(candidate, metadata, with_recommended=with_recommended)]
        return candidate.model_copy(update={"needs": needs, "also": _also(candidate, needs)})

    def _read_candidate(self, spec: str, *, origin: Origin = "user") -> tuple[PluginCandidate, Metadata]:
        """What `add` would install for `spec` alone, and what its metadata said (including what it needs).

        Raises:
            HeinzelError: If the source isn't one `add` takes, or names a package, repository or ref that doesn't exist.
        """
        # Short names resolve through the same metadata-only catalog as Discover, never a code allowlist.
        resolved: str | None = None
        if spec.strip().replace("-", "").isalnum() and not spec.strip().startswith(PREFIX):
            wanted = canonicalize_name(spec.strip().removeprefix(PREFIX))
            # Search without text: a topic search matches repository words, never the plugins inside a repository.
            matches = [entry for entry in self.search().plugins if canonicalize_name(entry.short_name) == wanted]
            if len(matches) > 1:
                msg = "Several catalog plugins have that short name; install an exact catalog specification"
                raise HeinzelError(msg)
            if matches:
                resolved = matches[0].install_spec
        source = parse(resolved or spec, origin="catalog" if resolved else origin)
        warnings: list[str] = []
        metadata, source = self._read_metadata(source, warnings)
        if source.requirement is not None and (source.requirement.extras or source.requirement.marker is not None):
            msg = f"Add {source.requirement.name} without extras or environment markers; a plugin brings what it needs."
            raise HeinzelError(msg)
        distribution = metadata.name or source.name
        _refuse_core_distribution(distribution)
        siblings = self._siblings(source, metadata, warnings)
        _require_git_distribution(source.kind, distribution)
        page: str | None
        if source.kind == "pypi" and source.requirement is not None:
            pinned = f"{distribution}=={metadata.version}" if metadata.version else str(source.requirement)
            requirement, page = pinned, metadata.page or f"https://pypi.org/project/{distribution}/"
        else:
            requirement = source.git_requirement(distribution, metadata.revision)
            page = str(source.local_path) if source.local_path else metadata.page or source.url
        self._check(spec, source, metadata, requirement)
        if distribution is not None and not distribution.startswith(PREFIX):
            warnings.append(f"It is named {distribution}, not {PREFIX}<name> as plugins are (ADR 0025).")
        installed = self._installed_version(distribution)
        candidate = PluginCandidate(
            spec=spec,
            requirement=requirement,
            distribution=distribution,
            version=metadata.version,
            summary=metadata.summary,
            source=source.kind,
            url=page or "",
            publisher=MAINTAINERS if _is_first_party(source.url) else metadata.publisher,
            first_party=_is_first_party(source.url),
            private=metadata.private,
            revision=metadata.revision,
            installed_version=installed,
            warnings=warnings,
            needs=[
                PluginNeed(
                    distribution=item.name,
                    requirement=item.requirement,
                    required=True,
                    needed_by=distribution or spec,
                    state="install",
                    version=item.version,
                    install=item.requirement,
                    with_it=True,
                )
                for item in siblings
            ],
        )
        return candidate, metadata

    def _read_metadata(self, source: PluginSource, warnings: list[str]) -> tuple[Metadata, PluginSource]:
        """What the source says about itself, read from PyPI, GitHub or the local repository, with git.

        Raises:
            HeinzelError: If a local or GitHub repository, ref or pyproject can't be found.
        """
        metadata = Metadata()
        try:
            if source.kind == "pypi":
                metadata = from_pypi(source, self.pypi)
            elif source.local_path is not None:
                metadata = _read_local(source)
                source = replace(source, subdirectory=metadata.subdirectory or source.subdirectory)
            elif source.github is not None:
                metadata = from_github(source, self.github_api)
                source = replace(source, subdirectory=metadata.subdirectory or source.subdirectory)
            else:
                warnings.append(
                    f"{urlsplit(source.url or '').hostname} isn't GitHub: its name, version and publisher can't be "
                    "read before installing; add it only if you trust that repository."
                )
        # Isolation boundary: an unreachable PyPI or GitHub leaves the source unverified, which the warning says.
        except (OSError, ValueError, KeyError, TypeError, UnicodeDecodeError) as exc:
            reason = exc.reason if isinstance(exc, urllib.error.URLError) else exc
            warnings.append(f"What it is couldn't be read ({reason}): only the source below is known.")
        return metadata, source

    # What a plugin needs: other plugins it requires (installed first) or recommends (offered).

    def _needs(
        self, candidate: PluginCandidate, metadata: Metadata, *, with_recommended: bool = False
    ) -> list[PluginNeed]:
        """Every plugin `candidate` requires, dependencies first and each once, then those it recommends.

        With `with_recommended`, a recommended plugin is read and installed like a required one (its own requirements
        first), except that one the catalog can't give is offered instead of stopping the add.

        A required plugin that is installed in a matching version is `present`; one that is missing or too old is read
        from the catalog (`hz system plugin search`), which must be first-party or the requirer's own GitHub owner, and
        its own requirements come before it. A cycle ends where it meets a plugin already visited.

        Raises:
            HeinzelError: If a required plugin can't be read from a trusted catalog, or no version of it matches.
        """
        requirer = candidate.distribution or candidate.spec
        # Sibling plugins of its own repository come with it in one run (`with_it`); a declaration doesn't repeat them.
        seen: set[str] = {canonicalize_name(requirer), *(canonicalize_name(n.distribution) for n in candidate.needs)}
        ordered: list[PluginNeed] = []
        installed = self._versions_now()

        def visit(declared: str, needed_by: str, owner: PluginCandidate, depth: int) -> None:
            requirement = Requirement(declared)
            name = canonicalize_name(requirement.name)
            if name in seen:
                return
            seen.add(name)
            have = installed.get(name)
            install = short_name(name)
            if have is not None and _satisfies(requirement, have):
                ordered.append(
                    PluginNeed(
                        distribution=name,
                        requirement=declared,
                        required=True,
                        needed_by=needed_by,
                        state="present",
                        installed_version=have,
                        version=have,
                        install=install,
                    )
                )
                return
            if depth > MAX_NEED_DEPTH:
                msg = f"{needed_by} needs {name} through more than {MAX_NEED_DEPTH} plugins; nothing was installed."
                raise HeinzelError(msg)
            try:
                found, found_metadata = self._read_candidate(install, origin="catalog")
            except HeinzelError as exc:
                msg = f"{needed_by} needs {declared}, which can't be read from the plugin catalog: {exc}"
                raise HeinzelError(msg) from exc
            _require_trusted_need(owner, found, needed_by)
            if found.version is not None and not _satisfies(requirement, found.version):
                msg = (
                    f"{needed_by} needs {declared}, but the catalog has {name} {found.version}; nothing was installed."
                )
                raise HeinzelError(msg)
            for nested in found_metadata.requires:
                visit(nested, found.distribution or name, found, depth + 1)
            ordered.append(
                PluginNeed(
                    distribution=name,
                    requirement=declared,
                    required=True,
                    needed_by=needed_by,
                    state="install" if have is None else "update",
                    installed_version=have,
                    version=found.version,
                    install=install,
                    candidate=found,
                )
            )

        for declared in metadata.requires:
            visit(declared, requirer, candidate, 1)
        if with_recommended:
            ordered.extend(self._recommended(metadata.recommends, requirer, candidate, seen=seen, visit=visit))
        ordered.extend(_offered(metadata.recommends, requirer, seen, installed))
        return ordered

    def _recommended(
        self,
        recommends: Sequence[str],
        requirer: str,
        owner: PluginCandidate,
        *,
        seen: set[str],
        visit: Callable[[str, str, PluginCandidate, int], None],
    ) -> list[PluginNeed]:
        """The recommended plugins to install with the add, each after its own requirements.

        One installed already is left out; one that can't be read from a trusted catalog stays unseen, so `_offered`
        offers it instead.
        """
        installed = self._versions_now()
        found_needs: list[PluginNeed] = []
        for declared in recommends:
            name = _need_name(declared)
            if name in seen or name in installed:
                continue
            try:
                found, found_metadata = self._read_candidate(short_name(name), origin="catalog")
                _require_trusted_need(owner, found, requirer)
            except HeinzelError as exc:
                log_event(
                    log,
                    "plugin.add.recommends",
                    operation="add",
                    step=f"recommends:{name}",
                    plugin=name,
                    dependency_of=requirer,
                    outcome="offered",
                    error=str(exc),
                )
                continue
            seen.add(name)
            for nested in found_metadata.requires:
                visit(nested, found.distribution or name, found, 2)
            found_needs.append(
                PluginNeed(
                    distribution=name,
                    requirement=declared,
                    required=False,
                    needed_by=requirer,
                    state="install",
                    version=found.version,
                    install=short_name(name),
                    candidate=found,
                )
            )
        return found_needs

    def _install_needs(
        self, candidate: PluginCandidate, phases: Phases | None, operation: Literal["add", "repair"] = "add"
    ) -> list[PluginNeed]:
        """Install or update each plugin `candidate` requires that is missing or too old, in order, one step each.

        Each is its own checked add, exactly as shown before confirming; one already there by now (another add
        installed it) is left as it is. The first failure stops: later ones are `not-reached`.

        Raises:
            HeinzelError: If a required plugin fails to install; what was installed before it stays installed.
        """
        results: list[PluginNeed] = []
        failed: str | None = None
        for need in candidate.needs:
            if need.candidate is None:
                results.append(need)
                continue
            result = self._install_need(need, phases, failed, operation)
            results.append(result)
            if result.state == "failed" and need.required:  # a recommended one that fails is said, not fatal
                failed = need.distribution
        if failed is not None:
            requirer = candidate.distribution or candidate.spec
            reason = next(n.detail for n in results if n.state == "failed" and n.required)
            msg = f"{failed}, which {requirer} needs, couldn't be installed, so {requirer} wasn't either: {reason}"
            raise HeinzelError(msg)
        return results

    def _install_need(
        self, need: PluginNeed, phases: Phases | None, failed: str | None, operation: Literal["add", "repair"]
    ) -> PluginNeed:
        """Install or update one plugin it needs as one step, logged as `plugin.<operation>.requires` (ADR 0138).

        A recommended one is the step `recommends:<distribution>`, logged as `plugin.<operation>.recommends`.
        """
        step_id, label = _need_step(need), _need_label(need)
        with step(
            log,
            f"plugin.{operation}.{'requires' if need.required else 'recommends'}",
            operation=operation,
            step=step_id,
            plugin=need.distribution,
            version=need.version,
            dependency_of=need.needed_by,
        ) as running:
            result = self._install_need_step(need, phases, failed, step_id, label)
            running.note(version=result.version, state=result.state)
            if result.state == "failed":
                running.outcome = "error"
                running.note(error=result.detail)
            elif result.state in {"present", "not-reached"}:
                running.skip(result.state)
        return result

    def _install_need_step(
        self, need: PluginNeed, phases: Phases | None, failed: str | None, step: str, label: str
    ) -> PluginNeed:
        if failed is not None:
            if phases is not None:
                phases.note(step, label, "skipped", f"{failed} failed first")
            return need.model_copy(update={"state": "not-reached", "candidate": None})
        have = self._versions_now().get(need.distribution)
        if have is not None and _satisfies(Requirement(need.requirement), have):
            if phases is not None:
                phases.note(step, label, "done", f"Already installed: {have}")
            return need.model_copy(update={"state": "present", "version": have, "candidate": None})
        if need.candidate is None:  # pragma: no cover - only needs with a candidate reach here
            return need
        try:
            with _step(phases, step, label), self._mutation() as mutation:
                done = self._install_candidate(need.candidate, need.install, mutation, phases=None)
        except HeinzelError as exc:
            return need.model_copy(update={"state": "failed", "candidate": None, "detail": str(exc)})
        version = next((p.version for p in done.plugins if _same(p.distribution, need.distribution)), need.version)
        state = "installed" if need.state == "install" else "updated"
        return need.model_copy(update={"state": state, "version": version, "candidate": None})

    def _add_confirmed(
        self, candidate: PluginCandidate, spec: str, *, bind: bool = True, operation_id: str | None = None
    ) -> PluginChange:
        """Install what `candidate` needs, then it, then set the connector bindings its playbooks recommend.

        One step per plugin it requires or recommends, its own steps, and `bind` (ADR 0145): a fresh `hz` (which
        loads what was just installed) writes the recommended bindings, keeping any the person set; with `bind`
        False it writes none and remembers that, so a repair doesn't either.

        Raises:
            HeinzelError: If a required plugin or the plugin itself fails to install.
        """
        name = candidate.distribution or spec
        plan = [(_need_step(n), _need_label(n)) for n in candidate.needs if n.candidate]
        phases = Phases(
            self._kernel.resolve(Progress),
            [
                *plan,
                ("install", f"Installing {name}"),
                ("verify", VERIFY_LABEL),
                ("record", RECORD_LABEL),
                ("bind", BIND_LABEL),
            ],
            operation="system.plugin.add",
        )
        needs = self._install_needs(candidate, phases)
        with self._mutation() as mutation:
            change = self._install_candidate(candidate, spec, mutation, phases=phases)
        # Its own repository's plugins came in the same run: they are installed now, at the version shown.
        needs = [n.model_copy(update={"state": "installed"}) if n.with_it else n for n in needs]
        installed = [change.distribution or name, *(n.distribution for n in needs if n.state in KEPT_NEEDS)]
        bindings, problem = self._bind(installed, phases, operation="add", decline=not bind, operation_id=operation_id)
        nexts = [*change.next, f"hz system plugin bind --plugin {change.distribution or name}"] if problem else None
        return change.model_copy(update={"needs": needs, "bindings": bindings, **({"next": nexts} if nexts else {})})

    def _bind(  # noqa: PLR0913 - what to bind and how, each by keyword
        self,
        plugins: Sequence[str],
        phases: Phases | None,
        *,
        operation: Literal["add", "repair"],
        decline: bool = False,
        once: bool = False,
        operation_id: str | None = None,
    ) -> tuple[list[PluginBinding], str | None]:
        """Run `hz system plugin bind` in a fresh `hz`, one step, logged as `plugin.<operation>.bind` (ADR 0138).

        Returns:
            The bindings it reports, and what went wrong if it couldn't run (the install stands: it is a next step).
        """
        args = ["system", "plugin", "bind", "--json", "--automatic"]
        for plugin in dict.fromkeys(plugins):
            args += ["--plugin", plugin]
        if decline:
            args.append("--decline")
        if once:
            args.append("--once")
        if operation_id:
            args += ["--operation-id", operation_id]
        with step(log, f"plugin.{operation}.bind", operation=operation, step="bind", plugins=list(plugins)) as running:
            if phases is not None:
                phases.note("bind", BIND_LABEL, "running")
            try:
                answer = json.loads(self._installation.hz(*args))
                bindings = [PluginBinding.model_validate(item) for item in answer.get("bindings", [])]
            except (HeinzelError, ValueError, TypeError, AttributeError) as exc:
                problem = str(exc).splitlines()[0] if str(exc) else type(exc).__name__
                running.outcome = "error"
                running.note(error=problem)
                if phases is not None:
                    phases.note("bind", BIND_LABEL, "warn", f"Not set: {problem}")
                return [], problem
            written = [b.capability for b in bindings if b.state == "written"]
            running.note(written=written, kept=[b.capability for b in bindings if b.state == "kept"])
            if decline or not bindings:
                running.skip("declined" if decline else "nothing recommended")
            if phases is not None:
                ended: Literal["skipped", "done"] = "skipped" if decline or not bindings else "done"
                phases.note("bind", BIND_LABEL, ended, _bind_detail(bindings, decline=decline))
        return bindings, None

    def repair(self, *, automatic: bool = False) -> PluginRepair:
        """Install every plugin an installed plugin requires that is missing or too old, from the same catalog.

        It reads what each installed plugin requires from its catalog entry (remembered per version, so a plugin is
        read once), and installs what is missing, dependencies first, one step each. It never signs in anywhere:
        System health still names the sign-in step of each plugin installed. `automatic` (the automatic updater) tries
        each missing plugin once per requiring plugin's version; asked by hand, it tries again.

        Raises:
            HeinzelError: If another plugin change is running.
        """
        with step(log, "plugin.repair.run", operation="repair", automatic=automatic) as running:
            repair = self._repair(automatic=automatic)
            failed = [n.distribution for n in repair.needs if n.state == "failed"]
            running.note(
                installed=[n.distribution for n in repair.needs if n.state in {"installed", "updated"}], failed=failed
            )
            if failed:
                running.outcome = "error"
            elif not repair.needs:
                running.skip("nothing missing")
        if automatic and repair.needs:
            self._notify(repair)
        return repair

    def _repair(self, *, automatic: bool) -> PluginRepair:
        memory = _NeedsMemory(self._kernel.settings.state_dir / NEEDS_FILE)
        results: list[PluginNeed] = []
        installed_any = False
        for plugin in self.installed():
            key = f"{canonicalize_name(plugin.distribution)}@{plugin.version or ''}@{plugin.revision or ''}"
            declared = memory.requires(key)
            if declared is None:
                if key in self._unreadable:
                    continue
                found = self._installed_requires(plugin)
                if found is None:
                    # Not a GitHub install, or unreadable/offline: asked again by the next process.
                    self._unreadable.add(key)
                    continue
                declared = list(found)
                memory.remember(key, declared)
            now = self._versions_now()
            missing = [d for d in declared if not _satisfies(Requirement(d), now.get(_need_name(d)) or "")]
            if not missing or (automatic and memory.tried(key)):
                continue
            if automatic:
                memory.try_once(key)
            requirer = PluginCandidate.model_validate(_bare_candidate(plugin))
            try:
                needs = self._needs(requirer, Metadata(name=plugin.distribution, requires=tuple(missing)))
                with self._receipts.installing(), self._exclusive():
                    phases = Phases(
                        self._kernel.resolve(Progress),
                        [(f"requires:{n.distribution}", _need_label(n)) for n in needs if n.required and n.candidate],
                        operation="system.plugin.repair",
                    )
                    done = self._install_needs(requirer.model_copy(update={"needs": needs}), phases, "repair")
            except HeinzelError as exc:
                results.extend(
                    PluginNeed(
                        distribution=_need_name(d),
                        requirement=d,
                        required=True,
                        needed_by=plugin.distribution,
                        state="failed",
                        install=short_name(Requirement(d).name),
                        detail=str(exc),
                    )
                    for d in missing
                )
                continue
            installed_any = installed_any or any(n.state in {"installed", "updated"} for n in done)
            results.extend(n for n in done if n.state != "present")
        bindings = self._repair_bindings(memory, automatic=automatic, installed_any=installed_any)
        message = _repair_message(results)
        if written := [b for b in bindings if b.state == "written"]:
            message += f" Set {', '.join(f'{b.capability} → {b.adapter}' for b in written)}."
        return PluginRepair(needs=results, restart_required=installed_any, bindings=bindings, message=message)

    def _repair_bindings(self, memory: "_NeedsMemory", *, automatic: bool, installed_any: bool) -> list[PluginBinding]:
        """Set the bindings of installed playbooks that recommend connectors and were never considered (ADR 0145).

        A plugin installed before installs set bindings, or added with `--no-bind` (remembered as considered), is
        asked about once per version: the automatic updater tries once, asked by hand it asks the fresh `hz` again,
        which still considers each playbook once and keeps every binding the person set.
        """
        recommending = sorted(
            {
                f"{canonicalize_name(record.origin.distribution)}@{record.origin.version}"
                for record, let in self._kernel.lets(PlaybookLet)
                if not record.origin.builtin and any(key.startswith("capabilities.") for key in let.defaults)
            }
        )
        if not installed_any and not recommending:
            return []
        key = "bind:" + ",".join(recommending)
        if automatic and not installed_any:
            if memory.tried(key):
                return []
            memory.try_once(key)
        return [b for b in self._bind([], None, operation="repair", once=True)[0] if b.state != "kept"]

    def _installed_requires(self, plugin: PluginInfo) -> tuple[str, ...] | None:
        """What the installed version of `plugin` requires, read from its own pyproject at the commit installed.

        Never the catalog's current entry: a newer release may require more than the version installed does.
        None when it can't be read (not installed from GitHub, no commit recorded, offline).
        """
        match = re.fullmatch(
            r"https://github\.com/([^/]+)/([^/]+)/tree/([0-9a-f]{7,64})(?:/(.+))?", plugin.source_url or ""
        )
        if match is None or not plugin.revision:
            return None
        owner, repository, _commit, directory = match.groups()
        base = f"repos/{quote(owner)}/{quote(repository)}"
        try:
            project = github_project_at(self.github_api, base, plugin.revision, directory)
        except (OSError, ValueError, KeyError, TypeError, LookupError, UnicodeDecodeError):
            return None
        return cast("dict[str, tuple[str, ...]]", project.get(NEEDS) or {}).get("requires", ())

    def _notify(self, repair: PluginRepair) -> None:
        """Tell the person what an automatic repair did: what was installed, and what wasn't, until it is there."""
        if not self._kernel.provides(Notifications):
            return
        notifications = self._kernel.resolve(Notifications)
        if done := [n for n in repair.needs if n.state in {"installed", "updated"}]:
            names = ", ".join(n.distribution for n in done)
            notifications.emit(
                NoticeKind.PLUGIN,
                f"Installed {names}, which {_names(sorted({n.needed_by for n in done}))} needs",
                "Nothing was signed in: System health names each sign-in step.",
                route="/doctor",
                command="hz system doctor",
                key=f"plugin-needs:installed:{names}",
            )
        if failed := sorted({n.distribution for n in repair.needs if n.state == "failed"}):
            detail = next(n.detail for n in repair.needs if n.state == "failed")
            notifications.emit(
                NoticeKind.PLUGIN,
                f"{_names(failed)} couldn't be installed",
                f"{detail} Try again with hz system plugin repair.",
                route="/doctor",
                command="hz system plugin repair",
                key=f"plugin-needs:failed:{','.join(failed)}",
                resolve_when=ResolveWhen(plugins_installed=tuple(failed)),
            )

    def _siblings(self, source: PluginSource, metadata: Metadata, warnings: list[str]) -> list[Sibling]:
        """The not yet installed sibling plugins a GitHub plugin needs, or none with a warning when unreadable.

        Raises:
            HeinzelError: If the sibling closure is larger than one install takes.
        """
        local = source.local_path
        if (source.github is None and local is None) or not metadata.dependencies:
            return []
        get = local_getter(local) if local is not None else self.github_api
        installed = {canonicalize_name(p.distribution) for p in self.installed()}
        try:
            with step(
                log, "plugin.add.closure", plugin=metadata.name, revision=metadata.revision, operation="add"
            ) as running:
                found = siblings_from_github(source, get, metadata, skip=installed)
                running.note(siblings=[item.name for item in found])
        except (OSError, ValueError, KeyError, TypeError) as exc:
            warnings.append(f"The plugins it needs couldn't be read ({exc}); uv resolves them while installing.")
            return []
        return found

    def add(
        self,
        spec: str,
        *,
        confirm: bool = False,
        operation_id: str | None = None,
        with_recommended: bool = True,
        bind: bool = True,
    ) -> PluginChange:
        """Show what `spec` installs; with `confirm`, install exactly that, record it and list the plugins after.

        The plugins it recommends come with it unless `with_recommended` is False; after the install, the connector
        bindings its playbooks recommend are set unless `bind` is False (ADR 0145). A binding you set is kept.

        Raises:
            HeinzelError: If the source is refused, unknown, or installing fails.
        """
        if operation_id is not None:
            if not confirm:
                msg = "A plugin operation receipt can only be used to confirm an add."
                raise HeinzelError(msg)
            receipt = self._receipts.get(operation_id)
            candidate = receipt.candidate
            if spec not in {candidate.spec, candidate.requirement}:
                msg = "This plugin operation receipt belongs to a different preview."
                raise HeinzelError(msg)
            if receipt.status == "completed" and receipt.result:
                return receipt.result
            if receipt.status == "running":
                msg = "This plugin operation is still running; check its receipt before continuing."
                raise HeinzelError(msg)
            _refuse_core_distribution(candidate.distribution)
            _require_git_distribution(candidate.source, candidate.distribution)
            _refuse_core_distribution(parse(candidate.requirement, origin="user").name)
            if receipt.status == "unknown":
                # A read-only receipt lookup may infer this from a dead owner. Persist it on this explicit write path
                # before refusing replay, so status reads remain truthful to their read-only operation metadata.
                receipt = self._receipts.claim(operation_id)
                if receipt.status == "completed" and receipt.result:
                    return receipt.result
                msg = "This plugin operation has an unknown result and must not be replayed."
                raise HeinzelError(msg)
            return self._confirm_receipt(operation_id, candidate, bind=bind)
        candidate = self.candidate(spec, with_recommended=with_recommended)
        if bind:
            candidate = candidate.model_copy(update={"also": f"{candidate.also} {BIND_NOTE}".strip()})
        if not confirm:
            handle = candidate.spec if candidate.first_party else candidate.requirement
            receipt = self._receipts.create(candidate)
            return PluginChange(
                action="add",
                done=False,
                distribution=candidate.distribution,
                candidate=candidate,
                plugins=self.installed(),
                restart_required=False,
                # A first-party plugin is added by the name asked for: its git requirement is refused as a spec.
                next=[f"hz system plugin add {shlex.quote(handle)} --confirm --operation-id {receipt.operation_id}"],
                operation_id=receipt.operation_id,
            )
        with self._receipts.installing(), self._exclusive():
            return self._add_confirmed(candidate, spec, bind=bind)

    def _plugin_versions_or_none(self) -> dict[str, str] | None:
        """The installed plugins' versions by canonical name; None if they can't be read (nothing is compared then)."""
        try:
            return {item.distribution: item.version or "" for item in self._host_list()}
        except HeinzelError:
            return None

    def _tell_dependencies(self, phases: Phases, distribution: str, before: dict[str, str] | None) -> None:
        """One step per plugin `distribution` needs, directly or through another, as its installed metadata says.

        Read without running anything; a dependency list that can't be read tells no steps rather than failing an add
        that is already installed and checked.
        """
        try:
            after = {item.distribution: item.version or "" for item in self._host_list()}
            graph = required_by(self._host_distributions())
        except (HeinzelError, OSError, ValueError, TypeError, KeyError):
            return
        needed: list[str] = []
        todo: list[str] = [canonicalize_name(distribution)]
        while todo:
            requirer = todo.pop()
            for dependency in sorted(dep for dep, requirers in graph.items() if requirer in requirers):
                if dependency in after and dependency not in needed and dependency != canonicalize_name(distribution):
                    needed.append(dependency)
                    todo.append(dependency)
        for dependency in needed:
            label = f"Plugin {dependency}, which {distribution} needs"
            version = after[dependency]
            if before is None:
                detail = f"Installed: {version}"
            elif dependency not in before:
                detail = f"Installed with it: {version}"
            elif before[dependency] != version:
                detail = f"Updated {before[dependency]} → {version}"
            else:
                detail = f"Already installed: {version}"
            phases.note(f"needs:{dependency}", label, "done", detail, version=version, numbered=False)

    def _run_candidate_install(
        self, candidate: PluginCandidate, spec: str, mutation: _PackageMutation | None
    ) -> str | None:
        """Install the candidate and the sibling plugins it needs in one package change, as one logged step.

        Returns:
            The tool generation to remember, when the change is managed.
        """
        siblings = _siblings_of(candidate)
        also = [item.requirement for item in siblings]
        with step(
            log,
            "plugin.add.install",
            operation="add",
            plugin=candidate.distribution,
            version=candidate.version,
            revision=candidate.revision,
            also=[item.distribution for item in siblings],
        ):
            return self._run_package_change(
                self.add_command(candidate.requirement, also),
                f"Failed to add plugin {spec!r}.",
                f"Adding plugin {candidate.distribution or spec}",
                self._git_environment(),
                context=(mutation, ()),
                adding=candidate.requirement,
                alongside=frozenset(canonicalize_name(item.distribution) for item in siblings),
            )

    def _record_add(self, candidate: PluginCandidate, distribution: str | None) -> None:
        """Record the added plugin, preceded by the sibling plugins installed with it."""
        for item in _siblings_of(candidate):
            self._record(
                "add",
                canonicalize_name(item.distribution),
                requirement=item.requirement,
                source=candidate.source,
                version=item.version,
                publisher=candidate.publisher,
                private_repository=candidate.private,
            )
        self._record(
            "add",
            distribution,
            requirement=candidate.requirement,
            source=candidate.source,
            version=candidate.version,
            publisher=candidate.publisher,
            private_repository=candidate.private,
        )

    def unpin(self, distribution: str, *, confirm: str | None = None) -> PluginUnpin:
        """Preview or confirm removal of exactly one installed plugin's index version pin.

        Raises:
            HeinzelError: If the selected package, pin, confirmation or maintenance authority cannot be verified.
            OSError: If the existing receipt transaction cannot be persisted safely.
        """
        pin = self._index_plugin_pin(distribution)
        digest = hashlib.sha256(
            f"plugin-unpin/v1\0{pin.distribution}\0{pin.version}\0{pin.generation}".encode()
        ).hexdigest()
        if confirm is None:
            return PluginUnpin(
                distribution=pin.distribution,
                version=pin.version,
                done=False,
                confirmation=digest,
                message=(
                    f"Remove the version pin for {pin.distribution} {pin.version}? The installed package stays "
                    "in place. Future ordinary updates may install a compatible newer index version."
                ),
                next=[f"hz system plugin unpin {shlex.quote(pin.distribution)} --confirm {digest}"],
            )
        if confirm != digest:
            msg = "The confirmed plugin pin or installation changed; preview the unpin again."
            raise HeinzelError(msg)
        with self._mutation() as mutation, self._receipts.installing(), self._exclusive():
            if mutation is None or mutation.initial != pin.generation:
                msg = "The confirmed installation generation changed; preview the unpin again."
                raise HeinzelError(msg)
            if not mutation.scope.checkpoint_matched:
                msg = "The startup checkpoint did not match at admission; preview the unpin again."
                raise HeinzelError(msg)
            mutation.generation = self._installation.unpin_index_plugin(pin)
            self._verify_candidate_generation(mutation)
            self._record("unpin", pin.distribution, requirement=pin.distribution, version=pin.version)
        return PluginUnpin(
            distribution=pin.distribution,
            version=pin.version,
            done=True,
            confirmation=None,
            message=(
                f"Removed the version pin for {pin.distribution}. Its installed version {pin.version} stays "
                "in place and future ordinary updates may upgrade it."
            ),
            next=[],
        )

    def _index_plugin_pin(self, distribution: str) -> IndexPluginPin:
        pin = self._installation.index_plugin_pin(distribution)
        matches = [
            item for item in self._host_list() if item.distribution == pin.distribution and item.version == pin.version
        ]
        if len(matches) != 1 or self._installation.startup_fingerprint() != pin.generation:
            msg = "The installed plugin identity could not be verified; no requirement was changed."
            raise HeinzelError(msg)
        return pin

    def operation(self, operation_id: str) -> PluginOperation:
        """Read the durable status of a preview receipt without repeating its mutation."""
        receipt = self._receipts.get(operation_id)
        if receipt.status == "previewed" and self._installation.is_tool and self._lifecycle is not None:
            receipt.lifecycle_busy = self._lifecycle.busy()
        return receipt

    def _confirm_receipt(self, operation_id: str, candidate: PluginCandidate, *, bind: bool = True) -> PluginChange:
        claimed = False
        try:
            with self._receipts.installing(), self._exclusive():
                receipt = self._receipts.claim(operation_id)
                if receipt.status != "running":
                    if receipt.status == "completed" and receipt.result:
                        return receipt.result
                    _raise_not_replayable(receipt.status)
                claimed = True
                result = self._add_confirmed(candidate, candidate.spec, bind=bind, operation_id=operation_id)
                completed = self._receipts.complete(operation_id, result)
                if completed.result is None:
                    _raise_missing_result()
                return cast("PluginChange", completed.result)
        except BaseException:
            if claimed:
                self._receipts.unknown(operation_id)
            raise

    def _install_candidate(
        self, candidate: PluginCandidate, spec: str, mutation: _PackageMutation | None, *, phases: Phases | None
    ) -> PluginChange:
        """Install the confirmed `candidate`, check and record it, telling each step (ADR 0056) as it happens.

        The steps are the install, the check that exactly it is installed, then each plugin it needs, as the installed
        metadata names them (installed with it, updated, or there already), and the record of the add. Without
        `phases` (a required plugin installed first, which is one step of the add that needs it) it tells none.

        Raises:
            HeinzelError: If installing or any check fails; the failed step says why.
        """
        name = candidate.distribution or spec
        before = self._host_list() if _requires_change(candidate) else []
        versions = self._plugin_versions_or_none()
        with _step(phases, "install", f"Installing {name}"):
            generation = self._run_candidate_install(candidate, spec, mutation)
        with _step(phases, "verify", VERIFY_LABEL):
            installed = self._verify_added(candidate, before)
            self._verify_candidate_generation(mutation)
            if phases is not None:
                self._tell_dependencies(phases, installed.distribution, versions)
        with _step(phases, "record", RECORD_LABEL):
            change = self._changed("add", installed.distribution, candidate)
            self._verify_candidate_generation(mutation)
            self._record_add(candidate, installed.distribution)
            self._remember_package_change(generation)
        return change

    def _versions_now(self) -> dict[str, str | None]:
        """The plugins installed now by canonical name, read from disk (what this process loaded if that fails)."""
        versions = self._plugin_versions_or_none()
        if versions is None:
            return {canonicalize_name(p.distribution): p.version for p in self.installed()}
        return {canonicalize_name(name): version or None for name, version in versions.items()}

    def develop(self, path: Path) -> PluginChange:
        """Install the plugin in a directory on this machine, as `add` would a released one.

        Raises:
            HeinzelError: If `path` is no directory with a pyproject.toml, or installing fails.
        """
        directory = path.expanduser().resolve()
        pyproject = directory / "pyproject.toml"
        if not pyproject.is_file():
            msg = f"{directory} has no pyproject.toml; scaffold a plugin there with `hz system plugin new {path}`."
            raise HeinzelError(msg)
        try:
            project = cast("dict[str, Any]", tomllib.loads(pyproject.read_text(encoding="utf-8"))["project"])
            name, version = canonicalize_name(str(project["name"])), project.get("version")
        except (tomllib.TOMLDecodeError, KeyError) as exc:
            msg = f"{pyproject} names no project ({exc}); is it a plugin's checkout?"
            raise HeinzelError(msg) from exc
        _refuse_core_distribution(name)
        with self._mutation() as mutation, self._receipts.installing(), self._exclusive():
            generation = self._run_package_change(
                self.add_command(f"{name} @ {directory.as_uri()}"),
                f"Failed to add plugin {path}.",
                f"Adding plugin {name}",
                context=(mutation, ()),
                adding=f"{name} @ {directory.as_uri()}",
            )
            self._verify_developed(directory, name, str(version) if version is not None else None)
            self._verify_candidate_generation(mutation)
            change = self._changed("develop", name, None)
            self._verify_candidate_generation(mutation)
            self._record("develop", name, requirement=str(directory), source="path", version=version and str(version))
            self._remember_package_change(generation)
            return change

    def add_command(self, spec: str, also: Sequence[str] = ()) -> list[str]:
        """The command that installs the plugin `spec`: a requirement, a git URL or a path, as given.

        `also` are the plugins it needs from the same repository, installed in the same run, dependencies first.
        """
        requirements = self._installation.requirements()
        if requirements is None:
            command = self._installation.pip_command("install", spec)
            return [*command[:-1], *also, spec]
        core, *plugins = requirements
        replaced = distributions_in_spec(spec) | {canonicalize_name(Requirement(item).name) for item in also}
        kept = [r for r in plugins if canonicalize_name(Requirement(r).name) not in replaced]
        # Changing --with already makes uv resolve and install the new plugin. --reinstall also implies --refresh,
        # needlessly revalidating every dependency against its index. Replacements still force a rebuild (develop
        # may name an unchanged directory whose contents have changed).
        return self._installation.tool_install_command(core, [*kept, *also, spec], reinstall=len(kept) != len(plugins))

    # Optional clients of hz itself.

    def extra_command(self, extra: CoreExtra) -> list[str] | None:
        """The pinned reinstall that adds `heinzel[extra]` and keeps every plugin; None when it is there already.

        The same uv tool command an update runs, from the requirement the receipt records: the core stays at its
        version and source, only the extra is added. Never a command a person types.

        Raises:
            HeinzelError: If hz isn't installed as a uv tool, so there is no receipt to extend.
        """
        requirement, plugins = self._extra_requirements(extra)
        if extra in requirement.extras:
            return None
        requirement.extras = {*requirement.extras, extra}
        return self._installation.tool_install_command(str(requirement), plugins, reinstall=False)

    def _extra_requirements(self, extra: CoreExtra) -> tuple[Requirement, list[str]]:
        requirements = self._installation.requirements()
        if requirements is None:
            msg = (
                f"hz runs from a development environment, not its installed tool, so it can't add the {extra} "
                f"client itself; add the heinzel[{extra}] extra to that environment."
            )
            raise HeinzelError(msg)
        core, *plugins = requirements
        return Requirement(core), plugins

    def add_extra(self, extra: CoreExtra) -> ExtraChange:
        """Install the optional `extra` client of hz itself, telling each step (ADR 0056); a restart loads it.

        Raises:
            HeinzelError: If hz isn't an installed tool, installing fails, or the receipt doesn't name it after.
        """
        label = f"Adding the {extra} client"
        phases = Phases(
            self._kernel.resolve(Progress),
            [("install", label), ("verify", "Checking that it is installed")],
            operation="system.plugin.add_extra",
        )
        requirement, _ = self._extra_requirements(extra)
        if extra in requirement.extras:
            # A receipt can describe an installation the running process has not loaded yet. Never claim that a
            # restart is unnecessary, and do not observe the receipt while another installer is changing it.
            with self._receipts.installing(), self._exclusive():
                requirement, _ = self._extra_requirements(extra)
                if extra in requirement.extras:
                    phases.note("install", label, "skipped", "It is installed already.")
                    phases.note("verify", "Checking that it is installed", "skipped")
                    return ExtraChange(extra=extra, done=False, restart_required=True)
        with self._mutation() as mutation, self._receipts.installing(), self._exclusive():
            # The first read only decides whether this is a no-op. Build from the protected receipt.
            command = self.extra_command(extra)
            if command is None:
                msg = f"Another installation added the {extra} client; check its status and try again."
                raise HeinzelError(msg)
            with phases.step("install", label):
                generation = self._run_package_change(
                    command,
                    f"Failed to add the {extra} client.",
                    label,
                    self._git_environment(),  # reinstalling fetches the git plugins again, private ones too
                    context=(mutation, ()),
                )
            with phases.step("verify", "Checking that it is installed"):
                if self.extra_command(extra) is not None:
                    msg = f"The installer finished, but hz's receipt doesn't name the {extra} client; nothing changed."
                    raise HeinzelError(msg)
                self._verify_candidate_generation(mutation)
            self._remember_package_change(generation)
        return ExtraChange(extra=extra, done=True, restart_required=True)

    # Removing, enabling, disabling.

    def remove_command(self, distribution: str) -> list[str]:
        """The command that uninstalls the plugin `distribution`.

        Raises:
            HeinzelError: If asked to remove Heinzelmännchen itself, or a plugin that isn't installed with
            Heinzelmännchen.
        """
        target = self._known(distribution)
        try:
            graph = required_by(self._host_distributions())
        except (OSError, ValueError, TypeError, KeyError) as exc:
            msg = "The installed plugins' requirements could not be read safely; nothing was changed."
            raise HeinzelError(msg) from exc
        if needed := sorted(dependents(target, graph)):
            names = ", ".join(needed)
            msg = (
                f"{distribution} can't be removed: {names} needs it, and uv would keep it for them. Remove "
                f"{names} first, then {distribution}. Nothing was changed."
            )
            raise HeinzelError(msg)
        requirements = self._installation.requirements()
        if requirements is None:
            return self._installation.pip_command("uninstall", distribution)
        core, *plugins = requirements
        kept = [r for r in plugins if canonicalize_name(Requirement(r).name) != target]
        if len(kept) == len(plugins):
            msg = f"No plugin distribution named {distribution!r} is installed with Heinzelmännchen."
            raise HeinzelError(msg)
        return self._installation.tool_install_command(core, kept)

    def remove(self, distribution: str) -> PluginChange:
        """Uninstall a plugin and return the plugins installed afterwards.

        Raises:
            HeinzelError: If it isn't an installed plugin, or uninstalling fails.
        """
        with self._mutation() as mutation, self._receipts.installing(), self._exclusive():
            version = next((p.version for p in self.installed() if _same(p.distribution, distribution)), None)
            generation = self._run_package_change(
                self.remove_command(distribution),
                f"Failed to remove plugin {distribution!r}.",
                f"Removing {distribution}",
                self._git_environment(),  # reinstalling fetches the other git plugins again, private ones too
                context=(mutation, (canonicalize_name(distribution),)),
            )
            if any(_same(item.distribution, distribution) for item in self._host_list(plugins_only=False)):
                msg = "The requested plugin is still installed; nothing was recorded as a successful removal."
                raise HeinzelError(msg)
            self._verify_candidate_generation(mutation)
            change = self._changed("remove", canonicalize_name(distribution), None)
            self._verify_candidate_generation(mutation)
            self._record("remove", canonicalize_name(distribution), version=version)
            self._remember_package_change(generation)
            return change

    def enable(self, distribution: str) -> PluginChange:
        """Switch a disabled plugin's modules on again in your user configuration.

        Raises:
            HeinzelError: If it isn't an installed plugin, or another file or variable keeps it disabled.
        """
        return self._switch(distribution, on=True)

    def disable(self, distribution: str) -> PluginChange:
        """Switch a plugin's modules off in your user configuration (`[hz] disabled_modules`), keeping it installed.

        Raises:
            HeinzelError: If it isn't an installed plugin, or its modules can't be told because it fails to load.
        """
        return self._switch(distribution, on=False)

    def _switch(self, distribution: str, *, on: bool) -> PluginChange:
        target = self._known(distribution)
        plugin = next(p for p in self.installed() if canonicalize_name(p.distribution) == target)
        tops = sorted({m for m in plugin.modules if "." not in m})
        if not tops:
            msg = f"{distribution} brings no modules Heinzelmännchen could load ({plugin.error or 'none found'})."
            raise HeinzelError(msg)
        action: Action = "enable" if on else "disable"
        with self._exclusive():
            current = set(self._user_disabled())
            if on and (elsewhere := set(tops) & (set(self._kernel.settings.disabled_modules) - current)):
                msg = (
                    f"{', '.join(sorted(elsewhere))} stay disabled by a project hz.toml, the site file or "
                    "HZ_DISABLED_MODULES, which `hz system config show` names; your user file doesn't disable them."
                )
                raise HeinzelError(msg)
            wanted = sorted(current - set(tops)) if on else sorted(current | set(tops))
            editor = self._kernel.resolve(ConfigEditor)
            key = f"{KERNEL_SECTION}.disabled_modules"
            if wanted != sorted(current):
                if wanted:
                    editor.write(key, wanted, "user")
                else:
                    editor.unset(key, "user")
            self._record(action, target, version=plugin.version)
        change = self._changed(action, target, None)
        if not on:
            change.next = [f"hz system plugin enable {target}"]
        return change

    # Searching and scaffolding.

    def new(  # noqa: PLR0913 - mirrors the independently selectable Copier options
        self,
        destination: Path,
        template: str = TEMPLATE,
        ref: str | None = None,
        data: Sequence[str] = (),
        *,
        defaults: bool = False,
        layout: str = "standalone",
        preset: str = "minimal",
    ) -> Path:
        """Scaffold a plugin repository from the Heinzelmännchen copier template.

        Copier asks for every answer missing from `data` (`key=value`), so with all answers given it runs unattended.
        The template is pinned to this Heinzelmännchen's release tag unless `ref` says otherwise.

        Raises:
            HeinzelError: If copier fails.
        """
        ref = ref or (f"v{__version__}" if __version__ != "0.0.0" else "HEAD")
        if layout == "collection" and preset == "governed":
            msg = "Collection plugins reuse repository governance; choose --preset contributions."
            raise HeinzelError(msg)
        command = [self._installation.uv, "tool", "run", "copier", "copy", "--vcs-ref", ref]
        if defaults:
            command.append("--defaults")
        for answer in (f"layout={layout}", f"preset={preset}"):
            command += ["--data", answer]
        for answer in data:
            command += ["--data", answer]
        command += [template, str(destination)]
        # Copier asks questions, so it gets the terminal instead of a spinner.
        interactive = subprocess.run(command, check=False, env=subprocess_environment())  # noqa: S603 - trusted parts, no shell; interactive: no timeout
        if interactive.returncode != 0:
            msg = f"Failed to scaffold a plugin into {destination}."
            raise HeinzelError(msg)
        return destination

    @staticmethod
    def sdk(destination: Path) -> list[Path]:
        """Export this installed core's versioned view SDK without requiring its source checkout.

        Raises:
            HeinzelError: If the destination already exists or cannot be written.
        """
        try:
            destination.mkdir(parents=True, exist_ok=False)
            source = files("heinzel.kernel").joinpath("assets/plugin-sdk/v1")
            written: list[Path] = []
            for asset in source.iterdir():
                target = destination / asset.name
                target.write_bytes(asset.read_bytes())
                written.append(target)
        except OSError as exc:
            msg = "Choose a new writable SDK directory; existing files are never overwritten"
            raise HeinzelError(msg) from exc
        return sorted(written)

    def search(self, text: str = "", *, refresh: bool = False) -> PluginSearch:
        """Discover projects from configured repository directories and repositories carrying the plugin topic.

        A complete answer counts for `SEARCH_TTL_SECONDS` (per words and configured catalogs); `refresh` asks again,
        a plugin change forgets it, and an answer with warnings (a catalog that couldn't be read) is never kept.
        """
        key = (text, tuple(self._settings.catalog_sources))
        kept = None if refresh else self._searches.get(key)
        if kept is not None and self._clock() < kept[0]:
            log_event(log, "plugin.search.cache", level=logging.DEBUG, outcome="hit", words=len(text.split()))
            return self._with_installed_flags(kept[1])
        log_event(
            log,
            "plugin.search.cache",
            level=logging.DEBUG,
            outcome="refresh" if refresh else "miss",
            words=len(text.split()),
        )
        found = self._search(text)
        if found.warnings:
            self._searches.pop(key, None)
        else:
            self._searches[key] = (self._clock() + SEARCH_TTL_SECONDS, found)
        return found

    def forget_searches(self) -> None:
        """Forget every kept Discover answer: a plugin was installed or removed, or a catalog changed."""
        self._searches.clear()

    def _with_installed_flags(self, found: PluginSearch) -> PluginSearch:
        """A kept answer with what is installed now (a change from outside this process shows at once)."""
        installed = {canonicalize_name(p.distribution) for p in self.installed()}
        return found.model_copy(
            update={
                "plugins": [
                    entry.model_copy(update={"installed": canonicalize_name(entry.name) in installed})
                    for entry in found.plugins
                ]
            }
        )

    def _search(self, text: str) -> PluginSearch:
        installed = {canonicalize_name(p.distribution) for p in self.installed()}
        words = text.casefold().split()
        warnings: list[str] = []
        self._catalog_warnings = []
        sources = [
            {
                "full_name": name,
                "html_url": f"https://github.com/{name}",
                "name": name.rsplit("/", 1)[-1],
                "default_branch": "main",
            }
            for name in self._settings.catalog_sources
        ]
        try:
            sources.extend(self._github_repositories(text))
        except RateLimitedError as error:
            warnings.append(f"Community search is paused. {error.message()}")
        except (OSError, ValueError, KeyError, TypeError):
            warnings.append("Topic search is unavailable; showing configured catalogs and cached metadata.")
        found: dict[tuple[str, str], AvailablePlugin] = {}
        seen: set[str] = set()
        for entry in self._published_plugins(installed):
            if all(word in f"{entry.name} {entry.description}".casefold() for word in words):
                found.setdefault((entry.name, entry.install_spec), entry)
        seen.update(self._published_repositories)
        for repository in sources:
            identity = str(repository.get("full_name", ""))
            if identity in seen or repository.get("archived"):
                continue
            seen.add(identity)
            for entry in self._community_plugins(repository, installed):
                if all(word in f"{entry.name} {entry.description}".casefold() for word in words):
                    found.setdefault((entry.name, entry.install_spec), entry)
        return PluginSearch(
            plugins=sorted(found.values(), key=lambda entry: (entry.community, -(entry.stars or 0), entry.name)),
            warnings=warnings + self._catalog_warnings,
        )

    def _published_plugins(self, installed: Collection[str]) -> list[AvailablePlugin]:
        """First-party plugins from the published static catalog: no GitHub request, and public sources only."""
        self._published_repositories = set()
        try:
            entries = self.feed()
        except (OSError, ValueError):
            return []  # GitHub answers instead
        plugins: list[AvailablePlugin] = []
        for entry in entries:
            value = entry.get("source")
            if not isinstance(value, dict):
                continue
            source = cast("dict[str, Any]", value)
            if source.get("visibility") != "public":
                continue
            repository, name = source.get("repository"), entry.get("name")
            directory = entry.get("directory")
            if (
                not isinstance(repository, str)
                or not isinstance(name, str)
                or not isinstance(directory, str)
                or not name.startswith(PREFIX)
                or not _PUBLISHED_REPOSITORY.fullmatch(repository)
                or not _PUBLISHED_DIRECTORY.fullmatch(directory)
                or (directory != "." and any(part in {".", "..", ""} for part in directory.split("/")))
            ):
                continue
            url = f"https://github.com/{repository}"
            path = "" if directory == "." else directory
            specification = f"{name} @ git+{url}" + (f"#subdirectory={path}" if path else "")
            try:
                parse(specification, origin="catalog")
            except HeinzelError:
                continue
            self._published_repositories.add(repository)
            plugins.append(
                AvailablePlugin(
                    name=name,
                    short_name=name.removeprefix(PREFIX),
                    description=str(entry.get("summary") or "")[:300],
                    source="first-party" if _is_first_party(url) else "github",
                    community=not _is_first_party(url),
                    install_spec=specification,
                    url=f"{url}/tree/main/{path}" if path else url,
                    repository_url=repository_url(f"git+{url}"),
                    private_repository=False,
                    stars=0,
                    installed=canonicalize_name(name) in installed,
                )
            )
        return plugins

    def _github_repositories(self, text: str) -> list[dict[str, Any]]:
        """Repositories with the topic heinzel-plugin that match `text`.

        Raises:
            OSError: If GitHub cannot be reached or answers with an error, e.g. when rate-limited.
            ValueError: If the answer is not JSON.
            KeyError: If the answer has no list of repositories.
            TypeError: If the answer has an unexpected shape.
        """
        repositories: list[dict[str, Any]] = []
        page = 1
        while True:
            query = urlencode(
                {"q": f"topic:{TOPIC} {text}".strip(), "sort": "stars", "per_page": PAGE_SIZE, "page": page}
            )
            items = self._catalog_json(f"{GITHUB_SEARCH}?{query}")["items"]
            if not isinstance(items, list):
                msg = "Expected a list of plugin repositories"
                raise TypeError(msg)
            values = cast("list[object]", items)
            repositories.extend(cast("list[dict[str, Any]]", [item for item in values if isinstance(item, dict)]))
            if len(values) < PAGE_SIZE:
                return repositories
            page += 1

    def _community_plugins(self, repository: dict[str, Any], installed: Collection[str]) -> list[AvailablePlugin]:
        """The plugins of one repository with the topic: one per entry of a monorepo, else the repository itself."""
        url = repository["html_url"]
        stars = repository.get("stargazers_count") or 0
        private = repository.get("private")
        visibility = private if isinstance(private, bool) else None
        entries = self._monorepo_plugins(repository)
        # A repository can be a plugin itself and hold more under plugins/ (the ACME reference company does).
        full_name = repository.get("full_name")
        text = self._file(f"{GITHUB_REPOS}/{full_name}/contents/pyproject.toml") if full_name else None
        project = _table(_toml(text), "project") if text else {}
        name = project.get("name")
        declared = _table(_table(project, "entry-points"), ENTRY_POINT_GROUP)
        if declared and isinstance(name, str) and name not in {entry[0] for entry in entries}:
            entries = [(name, "", str(project.get("description") or "")), *entries]
        if not entries:
            return []
        branch = repository.get("default_branch") or "HEAD"
        entries = [entry for entry in entries if _catalog_entry_is_plain(*entry)]
        return [
            AvailablePlugin(
                name=name,
                short_name=name.removeprefix("heinzel-"),
                description=summary,
                source="first-party" if _is_first_party(url) else "github",
                community=not _is_first_party(url),
                install_spec=f"{name} @ git+{url}" + (f"#subdirectory={path}" if path else ""),
                url=f"{url}/tree/{branch}/{path}" if path else url,
                repository_url=repository_url(f"git+{url}"),
                private_repository=visibility,
                stars=stars,
                installed=canonicalize_name(name) in installed,
            )
            for name, path, summary in entries
        ]

    def _monorepo_plugins(self, repository: dict[str, Any]) -> list[tuple[str, str, str]]:
        """(distribution, path, summary) of each plugin a repository declares; empty for a single-plugin repository.

        Projects declare their identity and entry points in `plugins/*/pyproject.toml`. A separate manifest
        cannot hide directories added later. Discovery reads metadata without executing source.
        """
        full_name = repository.get("full_name")
        if not full_name:
            return []
        api = f"{GITHUB_REPOS}/{full_name}/contents"
        if str(full_name) not in _CATALOG_CACHE:
            self._restore_catalog(str(full_name))
        listing = self._catalog_listing(str(full_name), api)
        if listing is None:
            return _CATALOG_CACHE.get(str(full_name), [])
        previous = {entry[1]: entry for entry in _CATALOG_CACHE.get(str(full_name), [])}
        found: list[tuple[str, str, str]] = []
        for item in sorted(_dicts(listing), key=lambda i: str(i.get("name"))):
            if item.get("type") == "dir":
                entry = self._catalog_project(str(full_name), api, f"plugins/{item.get('name')}", previous)
                if entry is not None:
                    found.append(entry)
        self._save_catalog(str(full_name), found)
        return found

    def _catalog_json(self, url: str) -> Any:  # noqa: ANN401 - GitHub's free-form metadata
        prefix = f"{GITHUB_API}/"
        if not url.startswith(prefix):
            msg = "Catalog metadata must come from the GitHub API"
            raise ValueError(msg)
        return self.github_api(url.removeprefix(prefix))

    def _catalog_listing(self, repository: str, api: str) -> object:
        try:
            listing: object = self._catalog_json(f"{api}/plugins")
        except LookupError:
            return []
        except (OSError, ValueError) as exc:
            if isinstance(exc, urllib.error.HTTPError) and exc.code == HTTPStatus.NOT_FOUND:
                return []
            self._catalog_warnings.append(
                f"Catalog {repository} is unavailable; retaining its last successful metadata."
            )
            return None
        if not isinstance(listing, list):
            self._catalog_warnings.append(
                f"Catalog {repository} returned invalid metadata; retaining its last entries."
            )
            return None
        return cast("list[object]", listing)

    def _catalog_project(
        self, repository: str, api: str, path: str, previous: dict[str, tuple[str, str, str]]
    ) -> tuple[str, str, str] | None:
        text = self._file(f"{api}/{path}/pyproject.toml", missing_is_empty=True)
        if text is None:
            self._catalog_warnings.append(
                f"Catalog {repository}: metadata for {path} is unavailable; retaining its last entry."
            )
            return previous.get(path)
        data = _toml(text)
        project = _table(data, "project")
        dist = project.get("name")
        # `[tool.heinzel.catalog] listed = false`: a maintainers' plugin, installed by its spec, never offered.
        listed = _table(_table(_table(data, "tool"), "heinzel"), "catalog").get("listed") is not False
        if (
            listed
            and isinstance(dist, str)
            and NAME.fullmatch(dist)
            and dist.startswith("heinzel-")
            and _table(_table(project, "entry-points"), ENTRY_POINT_GROUP)
        ):
            return dist, path, str(project.get("description") or "")
        return None

    def _file(self, url: str, *, missing_is_empty: bool = False) -> str | None:
        """The text of a file from GitHub's contents API; None if it is not there or not readable."""
        try:
            answer: object = self._catalog_json(url)
            if isinstance(answer, dict):
                fields = cast("dict[str, object]", answer)
                if fields.get("encoding") == "base64":
                    return base64.b64decode(str(fields["content"])).decode()
        except KeyError:
            return None
        except (LookupError, OSError, ValueError) as exc:
            if missing_is_empty and (
                isinstance(exc, LookupError)
                or (isinstance(exc, urllib.error.HTTPError) and exc.code == HTTPStatus.NOT_FOUND)
            ):
                return ""
            return None
        return None

    def _catalog_path(self, repository: str) -> Path:
        return (
            self._kernel.settings.cache_dir
            / "plugin-catalog"
            / (hashlib.sha256(repository.encode()).hexdigest() + ".json")
        )

    def _restore_catalog(self, repository: str) -> None:
        try:
            with self._catalog_path(repository).open("rb") as handle:
                raw = handle.read(MAX_CATALOG_BYTES + 1)
            if len(raw) > MAX_CATALOG_BYTES:
                return
            value: object = json.loads(raw)
            if not isinstance(value, list):
                return
            entries = cast("list[object]", value)
            parsed: list[tuple[str, str, str]] = []
            for entry in entries:
                if not isinstance(entry, list):
                    return
                row = cast("list[object]", entry)
                if len(row) != CATALOG_ROW_FIELDS or not all(isinstance(item, str) for item in row):
                    return
                parsed.append(cast("tuple[str, str, str]", tuple(row)))
            _CATALOG_CACHE[repository] = parsed
        except (OSError, ValueError, TypeError):
            return

    def _save_catalog(self, repository: str, entries: list[tuple[str, str, str]]) -> None:
        _CATALOG_CACHE[repository] = entries
        temporary: Path | None = None
        try:
            path = self._catalog_path(repository)
            path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as handle:
                temporary = Path(handle.name)
                handle.write(json.dumps(entries))
            temporary.replace(path)
        except OSError:
            return  # Discovery remains useful when an optional cache cannot be saved.
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)

    # Helpers.

    @staticmethod
    def _check(spec: str, source: PluginSource, metadata: Metadata, requirement: str) -> None:
        """Refuse metadata that would install something other than what is shown.

        Raises:
            HeinzelError: If the plugin's own name differs from the one asked for, the requirement carries extras
                or markers.
        """
        if source.name and metadata.name and canonicalize_name(source.name) != metadata.name:
            msg = f"{spec!r} asks for {source.name}, but the repository's pyproject.toml names {metadata.name}."
            raise HeinzelError(msg)
        # An unnamed git URL (a host whose metadata can't be read) is no PEP 508 requirement; uv names it on install.
        parsed = Requirement(requirement) if source.kind == "pypi" or " @ " in requirement else None
        if parsed is not None and (parsed.extras or parsed.marker is not None):
            msg = f"Add {parsed.name} without extras or environment markers; a plugin brings what it needs."
            raise HeinzelError(msg)

    def _known(self, distribution: str) -> str:
        """The canonical name of an installed plugin.

        Raises:
            HeinzelError: If it names Heinzelmännchen itself or no installed plugin.
        """
        target = canonicalize_name(distribution)
        if target == CORE_DISTRIBUTION:
            msg = "Refusing to remove Heinzelmännchen itself. Use `uv tool uninstall heinzel`."
            raise HeinzelError(msg)
        plugins_installed = {canonicalize_name(p.distribution) for p in self.installed()}
        if target not in plugins_installed:
            known = ", ".join(sorted(plugins_installed)) or "none"
            msg = f"{distribution!r} is not an installed plugin. Installed plugins: {known}."
            raise HeinzelError(msg)
        return target

    def _installed_version(self, distribution: str | None) -> str | None:
        if distribution is None:
            return None
        return next((p.version for p in self.installed() if _same(p.distribution, distribution)), None)

    def _plugin_distributions(self) -> Mapping[str, Distribution]:
        if self.distributions is not None:
            return self.distributions
        found: dict[str, Distribution] = {}
        for entry_point in entry_points(group=ENTRY_POINT_GROUP):
            if entry_point.dist is not None and canonicalize_name(entry_point.dist.name) != CORE_DISTRIBUTION:
                found[canonicalize_name(entry_point.dist.name)] = entry_point.dist
        return found

    def _errors_by_distribution(self) -> dict[str, str]:
        """Load errors of plugins (the kernel keys them by entry point name) by distribution."""
        errors: dict[str, str] = {}
        by_entry_point = {
            ep.name: canonicalize_name(ep.dist.name) for ep in entry_points(group=ENTRY_POINT_GROUP) if ep.dist
        }
        for name, problem in self._kernel.errors.items():
            errors[by_entry_point.get(name, canonicalize_name(name))] = problem
        return errors

    def _user_disabled(self) -> list[str]:
        """`[hz] disabled_modules` as your user file sets it, the one file `enable` and `disable` write."""
        for file, content in self._kernel.config.layers:
            if file.scope == "user":
                table = cast("dict[str, Any]", content.get(KERNEL_SECTION) or {})
                value = table.get("disabled_modules", table.get("disabled-modules", []))
                return [str(v) for v in cast("list[object]", value)] if isinstance(value, list) else []
        return []

    def _git_environment(self) -> dict[str, str]:
        return git_credentials(subprocess_environment())

    @contextlib.contextmanager
    def _exclusive(self) -> Generator[None]:
        """One change at a time: two uv reinstalls of the same environment would race.

        Raises:
            HeinzelError: If another change is running.
        """
        if not self._changing.acquire(blocking=False):
            msg = "Another plugin change is running; try again when it has finished."
            raise HeinzelError(msg)
        try:
            yield
        finally:
            self._changing.release()

    def _record(  # noqa: PLR0913 - one field each, by keyword
        self,
        action: Action | Literal["unpin"],
        distribution: str | None,
        *,
        requirement: str | None = None,
        source: Source | None = None,
        version: str | None = None,
        publisher: str | None = None,
        private_repository: bool | None = None,
    ) -> None:
        event = PluginEvent(
            at=datetime.now(UTC),
            action=action,
            distribution=distribution,
            requirement=requirement,
            source=source,
            version=version,
            publisher=publisher,
            private_repository=private_repository,
        )
        path = self._history_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as history:
            history.write(event.model_dump_json() + "\n")

    def _history_path(self) -> Path:
        return self._kernel.settings.data_dir / HISTORY

    @contextlib.contextmanager
    def _mutation(self) -> Generator[_PackageMutation | None]:
        """Hold the trusted lifecycle and original tool authority through the complete change.

        Yields:
            The scoped tool mutation, or None for a non-tool development environment.

        Raises:
            HeinzelError: If lifecycle authority or the resulting generation is unavailable.
            OSError: If the continuity record cannot be written.
        """
        try:
            with self._mutation_scope() as mutation:
                yield mutation
        finally:
            self.forget_searches()

    @contextlib.contextmanager
    def _mutation_scope(self) -> Generator[_PackageMutation | None]:
        if not self._installation.is_tool:
            yield None
            return
        if self._lifecycle is None:
            msg = "The daemon lifecycle boundary is unavailable; the plugin was not changed."
            raise HeinzelError(msg)
        with self._lifecycle.mutation(
            self._installation.startup_state_matches, self._installation.rollback_identity
        ) as scope:
            plan = scope.capture()
            try:
                with self._installation.tool_transaction():
                    mutation = _PackageMutation(scope, self._installation.startup_fingerprint())
                    yield mutation
                    self._complete_mutation(mutation)
                    scope.request(plan)
            except (HeinzelError, OSError):
                with contextlib.suppress(HeinzelError, OSError):
                    scope.abort_unchanged()
                raise

    def _complete_mutation(self, mutation: _PackageMutation) -> None:
        if mutation.generation is None:
            msg = "The plugin installation was not verified; explicit recovery is required."
            raise HeinzelError(msg)
        if mutation.scope.checkpoint_matched:
            self._installation.record_startup_state(expected=mutation.generation)
        mutation.scope.verified_complete(mutation.generation)

    def _run_package_change(  # noqa: PLR0913 - what runs, how it is reported, and what it must keep
        self,
        command: list[str],
        failure: str,
        activity: str,
        environment: Mapping[str, str] | None = None,
        *,
        context: tuple[_PackageMutation | None, tuple[str, ...]] = (None, ()),
        adding: str | None = None,
        alongside: frozenset[str] = frozenset(),
    ) -> str | None:
        """Capture the changed tool before independently checking its installed identity and runtime.

        Raises:
            HeinzelError: If installation or the host inspection fails.
        """
        # A genuine SDK tool is not necessarily the standard app. Only its verified installer may seed continuity.
        mutation, forbidden = context
        managed = self._installation.is_tool and self._installation.startup_state_matches()
        holds = self._holds(command, adding, alongside)
        if mutation is None:
            if not holds:
                self._installation.run(command, failure, activity, environment)
                return self._installation.startup_fingerprint() if managed else None
            policy = self._installation.capture_tool_constraint_policy()
            self._installation.run(command, failure, activity, environment, additional_constraints=holds)
            generation = self._installation.remove_transient_tool_constraint(
                expected=self._installation.startup_fingerprint(), original=policy, added=holds
            )
            return generation if managed else None
        policy = self._installation.capture_tool_constraint_policy()
        version = self._installation.installed_core_version()
        guard = f"heinzel=={version}"
        python = command.index("--python")
        selected = [
            command[python + 2],
            *(command[index + 1] for index, part in enumerate(command) if part == "--with"),
        ]
        changing = (distributions_in_spec(adding) if adding else set(forbidden)) | alongside
        sources = self._installation.unchanged_wheel_sources(selected, changing)
        transient = (guard, *holds, *sources)
        constraints = (*self._installation.tool_constraints(), *transient)
        self._installation.validate_install_constraints(selected, constraints)
        if self._installation.startup_fingerprint() != mutation.initial:
            msg = "The plugin installation changed before mutation; inspect and retry."
            raise HeinzelError(msg)
        self._installation.run(command, failure, activity, environment, additional_constraints=transient)
        generation = self._installation.startup_fingerprint()
        self._installation.verify_installed_requirements(
            selected, expected_version=version, forbidden=forbidden, constraints=constraints
        )
        if self._installation.startup_fingerprint() != generation:
            msg = "The plugin installation changed during verification; explicit recovery is required."
            raise HeinzelError(msg)
        mutation.generation = self._installation.remove_transient_tool_constraint(
            expected=generation, original=policy, added=transient
        )
        return None

    def _holds(
        self, command: list[str], adding: str | None, alongside: frozenset[str] = frozenset()
    ) -> tuple[str, ...]:
        """Keep the other index plugins at their installed versions while one plugin changes.

        The receipt names them without a version, so a reinstall would upgrade each to the newest release as a side
        effect. These are transient: `hz system update` still moves them. Whatever `adding` names is what the person
        asked to change, so it stays free.
        """
        if not self._installation.is_tool or command[1:3] != ["tool", "install"]:
            return ()
        changing: set[str] = set(alongside)
        if adding:
            changing |= distributions_in_spec(adding)
        names: list[str] = []
        for index, part in enumerate(command):
            if part == "--with":
                requirement = Requirement(command[index + 1])
                name = canonicalize_name(requirement.name)
                if not requirement.url and not requirement.specifier and name not in changing:
                    names.append(name)
        versions = self._installation.installed_versions(names) if names else {}
        return tuple(f"{name}=={versions[name]}" for name in names if name in versions)

    def _remember_package_change(self, generation: str | None) -> None:
        """Bind only a successfully checked and recorded package change to its original observation.

        Raises:
            HeinzelError: If the checked installation generation changed.
            OSError: If the private continuity record cannot be persisted.
        """
        if generation is not None:
            self._installation.record_startup_state(expected=generation)

    def _verify_candidate_generation(self, mutation: _PackageMutation | None) -> None:
        if mutation is not None and (
            mutation.generation is None or self._installation.startup_fingerprint() != mutation.generation
        ):
            msg = "The plugin installation changed during verification; explicit recovery is required."
            raise HeinzelError(msg)

    def _verify_added(self, candidate: PluginCandidate, before: list[PluginInfo]) -> PluginInfo:
        """Verify the requested distribution before recording or reporting a successful add.

        Raises:
            HeinzelError: If the requested plugin is absent after the installer returned success.
        """
        after = self._host_list()
        previous = {(item.distribution, item.version, item.revision, item.source_url) for item in before}
        requires_change = _requires_change(candidate)
        matches = [
            item
            for item in after
            if _matches_candidate(item, candidate)
            and (
                not requires_change or (item.distribution, item.version, item.revision, item.source_url) not in previous
            )
        ]
        if len(matches) != 1:
            msg = (
                "The requested plugin identity is not present after installation; "
                "nothing was recorded as a successful add."
            )
            raise HeinzelError(msg)
        return matches[0]

    def _host_distributions(self) -> list[Distribution]:
        """Read selected-prefix metadata without running its Python or providers."""
        roots = [str(path) for path in self._installation.prefix.glob("lib/python*/site-packages")]
        return list(distributions(path=roots))

    def _host_list(self, *, plugins_only: bool = True) -> list[PluginInfo]:
        """Read only facts needed for post-install identity checks before any new target execution.

        Raises:
            HeinzelError: If installed plugin metadata cannot be inspected.
        """
        try:
            result: list[PluginInfo] = []
            for distribution in self._host_distributions():
                if plugins_only and not any(entry.group == ENTRY_POINT_GROUP for entry in distribution.entry_points):
                    continue
                name = canonicalize_name(distribution.name)
                kind, url, revision = _source_of(distribution)
                result.append(
                    PluginInfo(
                        distribution=name,
                        version=distribution.version,
                        modules=[],
                        name=short_name(name),
                        source_kind=kind,
                        source_url=url,
                        source_path=_source_path(distribution),
                        revision=revision,
                    )
                )
        except (OSError, ValueError, TypeError, KeyError) as exc:
            msg = "The installed plugin metadata could not be inspected safely; no successful change was recorded."
            raise HeinzelError(msg) from exc
        return result

    def _verify_developed(self, directory: Path, name: str, version: str | None) -> None:
        """Require the requested local source and declared plugin identity before executing the changed target.

        Raises:
            HeinzelError: If local installation did not leave exactly that source and identity.
        """
        try:
            matches = [
                distribution
                for distribution in self._host_distributions()
                if _same(distribution.name, name)
                and (version is None or Version(distribution.version) == Version(version))
                and any(entry.group == ENTRY_POINT_GROUP for entry in distribution.entry_points)
            ]
            document: object = json.loads(matches[0].read_text("direct_url.json") or "{}") if len(matches) == 1 else {}
            provenance = cast("dict[str, Any]", document) if isinstance(document, dict) else {}
            if provenance.get("url") == directory.as_uri() and isinstance(provenance.get("dir_info"), dict):
                return
        except (OSError, ValueError, TypeError, KeyError) as exc:
            msg = "The installed local plugin source could not be inspected; no successful change was recorded."
            raise HeinzelError(msg) from exc
        msg = "The requested local plugin source is not present after installation; no successful change was recorded."
        raise HeinzelError(msg)

    def _changed(self, action: Action, distribution: str | None, candidate: PluginCandidate | None) -> PluginChange:
        """A carried-out change, with the plugins as a fresh `hz` sees them; this process still has the old ones.

        The fresh `hz` also removes skill exports whose skill went or changed (ADR 0061); it never adds one, and a
        failure there is a next step, not a failed change.

        Raises:
            HeinzelError: If fresh discovery fails.
        """
        change = PluginChange(
            action=action,
            done=True,
            distribution=distribution,
            candidate=candidate,
            plugins=self._fresh_list(),
            restart_required=True,
            next=[],
        )
        if action in {"add", "develop"} and distribution is not None:
            # Runtime discovery precedes history persistence, so project this operation's verified source visibility.
            for plugin in change.plugins:
                if _same(plugin.distribution, distribution):
                    plugin.private_repository = candidate.private if candidate is not None else None
        try:
            self._installation.hz("system", "skill", "export", "--sync", "--json")
        except HeinzelError:
            change.next.append("hz system skill export --sync")
        return change

    def _fresh_list(self) -> list[PluginInfo]:
        return [
            PluginInfo.model_validate(item)
            for item in json.loads(self._installation.hz("system", "plugin", "list", "--json"))
        ]


def _names(items: Sequence[str]) -> str:
    return items[0] if len(items) == 1 else f"{', '.join(items[:-1])} and {items[-1]}"


def _siblings_of(candidate: PluginCandidate) -> list[PluginNeed]:
    """The plugins of the candidate's own repository installed in the same run, pinned to its commit (`with_it`)."""
    return [need for need in candidate.needs if need.with_it]


def _raise_not_replayable(status: str) -> None:
    msg = f"This plugin operation is {status}; it will not be replayed."
    raise HeinzelError(msg)


def _refuse_core_distribution(distribution: str | None) -> None:
    """Keep core changes on the explicit update path, before plugin mutation or receipt claim.

    Raises:
        HeinzelError: If the proposed distribution is the core.
    """
    if distribution is not None and canonicalize_name(distribution) == CORE_DISTRIBUTION:
        msg = "Heinzelmännchen itself is updated with `hz system update`, not as a plugin."
        raise HeinzelError(msg)


def _require_git_distribution(source: str, distribution: str | None) -> None:
    """Require an explicit distribution when metadata cannot establish a repository's identity.

    Raises:
        HeinzelError: If a git repository has no known distribution name.
    """
    if source == "git" and distribution is None:
        msg = (
            "The repository's distribution name could not be verified. Supply its actual package name as a named "
            "requirement, for example `heinzel-example @ git+https://example.com/repository`."
        )
        raise HeinzelError(msg)


def _raise_missing_result() -> None:
    msg = "The plugin operation finished without a stored result."
    raise HeinzelError(msg)


def _dicts(value: object) -> list[dict[str, object]]:
    """The objects in a free-form JSON or TOML list; anything else yields none."""
    if not isinstance(value, list):
        return []
    return [cast("dict[str, object]", item) for item in cast("list[object]", value) if isinstance(item, dict)]


def _toml(text: str | None) -> dict[str, object]:
    """A TOML document as a table; empty if it is absent or invalid."""
    if text is None:
        return {}
    try:
        return tomllib.loads(text)
    except tomllib.TOMLDecodeError:
        return {}


def _table(document: dict[str, object], key: str) -> dict[str, object]:
    """The table under `key`; empty if there is none."""
    value = document.get(key)
    return cast("dict[str, object]", value) if isinstance(value, dict) else {}


def _catalog_entry_is_plain(name: str, path: str, _summary: str) -> bool:
    """A catalog entry whose name is a plain distribution name and whose directory is a plain relative path.

    A name or directory with spaces, `@`, `;` or quotes could end up inside an install spec as more spec.
    """
    return (
        bool(NAME.fullmatch(name))
        and name.startswith(PREFIX)
        and (not path or (bool(SAFE_PART.match(path)) and ".." not in path.split("/")))
    )


def _read_local(source: PluginSource) -> Metadata:
    """A local repository's metadata, or a refusal: it is never installed unread or unpinned.

    Raises:
        HeinzelError: If git can't run or the repository's pyproject can't be read.
    """
    try:
        return from_local(source)
    except (OSError, ValueError, KeyError, TypeError, UnicodeDecodeError) as exc:
        msg = f"Can't read {source.local_path} with git ({exc}); a local plugin is installed only at a commit it shows."
        raise HeinzelError(msg) from exc


def _known_revision(candidate: PluginCandidate) -> str | None:
    """A resolved revision or an explicitly requested commit, never a guessed branch/tag identity."""
    if candidate.revision or candidate.source != "git":
        return candidate.revision
    ref = parse(candidate.requirement, origin="user").ref
    return ref.lower() if ref and re.fullmatch(r"[a-fA-F0-9]{7,40}", ref) else None


def _requires_change(candidate: PluginCandidate) -> bool:
    """Unresolved names or Git refs need a fresh change as well as a matching recorded origin."""
    return candidate.distribution is None or (candidate.source == "git" and _known_revision(candidate) is None)


def _matches_git_origin(plugin: PluginInfo, candidate: PluginCandidate) -> bool:
    """A known repository and subdirectory must match actual PEP 610 provenance after installation."""
    if candidate.source != "git":
        return True
    source = parse(candidate.requirement, origin="user")
    revision = _known_revision(candidate)
    expected = installed_repository_url(source.url, plugin.revision, source.subdirectory)
    local = source.local_path
    if local is not None and plugin.source_path != str(local):
        return False
    return (
        plugin.source_kind == "git"
        and plugin.revision is not None
        and plugin.source_url == expected
        and (revision is None or plugin.revision.startswith(revision))
    )


def _matches_candidate(plugin: PluginInfo, candidate: PluginCandidate) -> bool:
    """Check the full known installed identity; a matching existing identity remains idempotent."""
    try:
        requested = Requirement(candidate.requirement) if candidate.source == "pypi" else None
        return (
            (candidate.distribution is None or _same(plugin.distribution, candidate.distribution))
            and (candidate.version is None or Version(plugin.version) == Version(candidate.version))
            and (requested is None or (plugin.source_kind == "pypi" and Version(plugin.version) in requested.specifier))
            and _matches_git_origin(plugin, candidate)
        )
    except (InvalidVersion, InvalidRequirement):
        return False


def _same(a: str, b: str) -> bool:
    return canonicalize_name(a) == canonicalize_name(b)


SourceKind = Literal["pypi", "git", "path"]


def _is_first_party(url: str | None) -> bool:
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


def _source_path(dist: Distribution | None) -> str | None:
    """The directory of the local git repository a distribution was installed from (`file://` in `direct_url.json`)."""
    if dist is None:
        return None
    try:
        data = json.loads(dist.read_text("direct_url.json") or "null")
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or "vcs_info" not in data:
        return None
    parts = urlsplit(str(cast("dict[str, Any]", data).get("url") or ""))
    return unquote(parts.path) if parts.scheme == "file" else None


def _source_of(
    dist: Distribution | None, homepage: str | None = None
) -> tuple[SourceKind | None, str | None, str | None]:
    """Where a distribution was installed from, per its `direct_url.json` (PEP 610), and where a browser shows it.

    No `direct_url.json` means an index (PyPI): its repository from the Project-URL metadata (`homepage`), else its
    PyPI page. Returns the kind, the browser URL (https, no credentials) and the git commit.
    """
    if dist is None:
        return None, None, None
    try:
        text = dist.read_text("direct_url.json")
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


MAX_NEED_DEPTH = 8
"""How deep plugins may require plugins that require plugins: a bound, not a design target."""
NEEDS_FILE = "plugin-needs.json"
"""In the state folder: what each installed plugin version requires, and which the automatic repair already tried."""


@contextlib.contextmanager
def _step(phases: Phases | None, id_: str, label: str) -> Generator[None]:
    """`phases.step`, or nothing when the steps aren't told (a required plugin's own add, inside its one step)."""
    if phases is None:
        yield
        return
    with phases.step(id_, label):
        yield


def _satisfies(requirement: Requirement, version: str) -> bool:
    """Whether an installed `version` (empty: not installed) meets `requirement`; an unreadable one meets no range."""
    if not version:
        return False
    if not requirement.specifier:
        return True
    try:
        return requirement.specifier.contains(Version(version), prereleases=True)
    except InvalidVersion:
        return False


def _offered(
    recommends: Sequence[str], requirer: str, seen: set[str], installed: Mapping[str, str | None]
) -> list[PluginNeed]:
    """The recommended plugins not installed or required already: offered with their command, never installed."""
    offered: list[PluginNeed] = []
    for declared in recommends:
        name = _need_name(declared)
        if name in seen or name in installed:
            continue
        seen.add(name)
        offered.append(
            PluginNeed(
                distribution=name,
                requirement=declared,
                required=False,
                needed_by=requirer,
                state="offered",
                install=short_name(name),
                detail=f"add it with: hz system plugin add {short_name(name)} --confirm",
            )
        )
    return offered


def _need_name(declared: str) -> str:
    return canonicalize_name(Requirement(declared).name)


def _owner(url: str) -> str | None:
    """The GitHub owner of a repository URL, lower-cased; None for anything else."""
    parts = urlsplit(url)
    if (parts.hostname or "").lower() != "github.com":
        return None
    owner = parts.path.strip("/").split("/", 1)[0]
    return owner.lower() or None


def _require_trusted_need(requirer: PluginCandidate, found: PluginCandidate, needed_by: str) -> None:
    """A required plugin is installed only from a first-party catalog or the requirer's own GitHub owner.

    Raises:
        HeinzelError: If the catalog entry comes from anyone else.
    """
    if found.first_party or (_owner(found.url) is not None and _owner(found.url) == _owner(requirer.url)):
        return
    msg = (
        f"{needed_by} needs {found.distribution or found.spec}, but the catalog's {found.url or 'entry'} is neither "
        "first-party nor from the same publisher; install it yourself if you trust it. Nothing was installed."
    )
    raise HeinzelError(msg)


def _need_label(need: PluginNeed) -> str:
    verb = "Installing" if need.state == "install" else "Updating"
    return f"{verb} {need.distribution}, which {need.needed_by} {'needs' if need.required else 'recommends'}"


def _need_step(need: PluginNeed) -> str:
    return f"{'requires' if need.required else 'recommends'}:{need.distribution}"


def _bind_detail(bindings: Sequence[PluginBinding], *, decline: bool) -> str:
    """The bind step's detail: `Tracker → atlassian, …; kept code-host (yours)`."""
    if decline:
        return "Not asked to: no binding set"
    if not bindings:
        return "No playbook recommends a connector"
    parts: list[str] = []
    if written := [f"{b.capability} → {b.adapter}" for b in bindings if b.state == "written"]:
        parts.append(", ".join(written))
    if kept := [b.capability for b in bindings if b.state == "kept"]:
        parts.append(f"kept {', '.join(kept)} (yours)")
    if conflicts := [b.capability for b in bindings if b.state == "conflict"]:
        parts.append(f"choose {', '.join(conflicts)}")
    return "; ".join(parts) or "Nothing to set"


def _also(candidate: PluginCandidate, needs: Sequence[PluginNeed]) -> str:
    """The sentence shown before an add starts: which plugins come with it, and which it offers."""
    name = candidate.distribution or candidate.spec
    parts: list[str] = []
    if coming := [n.distribution for n in needs if n.required and n.state in {"install", "update"}]:
        them = "it" if len(coming) == 1 else "them"
        parts.append(f"{name} also needs {_names(coming)}; installing {them} too.")
    if recommended := [n.distribution for n in needs if not n.required and n.state == "install"]:
        parts.append(
            f"It recommends {_names(recommended)}; installing {'it' if len(recommended) == 1 else 'them'} too."
        )
    if offered := [n for n in needs if n.state == "offered"]:
        adds = "; ".join(f"hz system plugin add {n.install}" for n in offered)
        parts.append(f"It recommends {_names([n.distribution for n in offered])}, not installed: {adds}.")
    return " ".join(parts)


def _repair_message(results: Sequence[PluginNeed]) -> str:
    done = [n for n in results if n.state in {"installed", "updated"}]
    failed = [n for n in results if n.state == "failed"]
    parts: list[str] = []
    if done:
        by = _names(sorted({n.needed_by for n in done}))
        parts.append(
            f"Installed {_names([n.distribution for n in done])}, which {by} needs; sign in where System health says."
        )
    if failed:
        parts.append(f"Couldn't install {_names([n.distribution for n in failed])}: {failed[0].detail}")
    return " ".join(parts) or "Every installed plugin has the plugins it requires."


def _bare_candidate(plugin: PluginInfo) -> dict[str, object]:
    """An installed plugin as the requirer of a repair: enough to check where what it needs may come from."""
    return {
        "spec": short_name(plugin.distribution),
        "requirement": plugin.distribution,
        "distribution": plugin.distribution,
        "version": plugin.version,
        "summary": "",
        "source": "git" if plugin.source_kind == "git" else "unknown",
        "url": plugin.source_url or "",
        "publisher": None,
        "first_party": False,
        "private": None,
        "revision": plugin.revision,
        "installed_version": plugin.version,
        "warnings": [],
    }


class _NeedsMemory:
    """What each installed plugin version requires, read once from its catalog, and the automatic repairs tried."""

    def __init__(self, path: Path) -> None:
        self._path = path
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            data = {}
        table = cast("dict[str, object]", data) if isinstance(data, dict) else {}
        requires, tried = table.get("requires"), table.get("tried")
        self._requires: dict[str, list[str]] = {
            str(k): [str(v) for v in cast("list[object]", vs)]
            for k, vs in (cast("dict[str, object]", requires) if isinstance(requires, dict) else {}).items()
            if isinstance(vs, list)
        }
        self._tried: set[str] = {str(k) for k in cast("list[object]", tried)} if isinstance(tried, list) else set()

    def requires(self, key: str) -> list[str] | None:
        return self._requires.get(key)

    def remember(self, key: str, declared: list[str]) -> None:
        self._requires[key] = declared
        self._save()

    def tried(self, key: str) -> bool:
        return key in self._tried

    def try_once(self, key: str) -> None:
        self._tried.add(key)
        self._save()

    def _save(self) -> None:
        with contextlib.suppress(OSError):
            self._path.parent.mkdir(parents=True, exist_ok=True)
            temporary = self._path.with_suffix(".tmp")
            temporary.write_text(
                json.dumps({"requires": self._requires, "tried": sorted(self._tried)}, indent=2), encoding="utf-8"
            )
            temporary.replace(self._path)


def _as_floor(requirement: str) -> str:
    """An exact index pin (`name==1.2`) as a floor (`name>=1.2`), so a restored plugin follows releases again.

    Everything else stays as recorded: a git spec at its commit, a range, a path.
    """
    try:
        parsed = Requirement(requirement)
    except InvalidRequirement:
        return requirement
    specifiers = list(parsed.specifier)
    if parsed.url is not None or parsed.marker is not None or len(specifiers) != 1:
        return requirement
    only = specifiers[0]
    if only.operator != "==" or only.version.endswith(".*"):
        return requirement
    extras = f"[{','.join(sorted(parsed.extras))}]" if parsed.extras else ""
    return f"{parsed.name}{extras}>={only.version}"

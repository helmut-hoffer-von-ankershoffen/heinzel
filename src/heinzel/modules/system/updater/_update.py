"""`hz system update`: move the installation to the latest release or the newest commit, or say how to move it.

uv keeps a git requirement at the ref it was installed from: `uv tool upgrade` leaves `heinzel @ git+…@v0.2.0` at
v0.2.0 for good. So an installation pinned to a release tag is reinstalled from the tag of the highest release, with
every plugin as the receipt has it (ADR 0006). A branch, a commit or a local source could mean anything, so nothing is
guessed there: the result says what it is pinned to and which command moves it. An installation that follows a git
repository's default branch or the package index is upgraded by uv, which moves both; one pinned to `main`, the
default branch, is reinstalled from the same spec, which fetches its newest commit. No result suggests a release that
is older than the installed version.

Plugins are updated in the same `uv tool install` run as hz, so one resolver step keeps their dependencies consistent
with the new core. Each plugin is installed from the spec the receipt recorded (a PyPI requirement, or a git spec with
its `#subdirectory=`); a plugin from the core's own repository follows the core's ref, and a git branch or an index is
asked again, so `@main` moves to the newest commit. A plugin that blocks the install never blocks hz: it is kept at the
version it has if that still resolves, and otherwise taken out of the installation with the command that brings it back.
"""

__lazy_modules__ = [
    "heinzel.modules.system._handover",
    "heinzel.modules.system._listed_releases",
    "heinzel.modules.system._models",
    "heinzel.modules.system._service",
    "heinzel.modules.system.updater._announced",
    "heinzel.modules.system.updater._download",
    "heinzel.modules.system.updater._plugin_releases",
    "heinzel.modules.system.updater._recovery_staging",
    "heinzel.modules.system.updater._there",
    "heinzel.modules.system.updater._trial",
    "heinzel.modules.system.updater._unreadable",
    "heinzel.modules.system.updater._update_heads",
    "heinzel.modules.system.updater._update_rules",
    "heinzel.modules.system.updater._update_skip",
    "heinzel.modules.system.updater._update_steps",
]

from collections.abc import Callable, Mapping, Sequence
from dataclasses import replace
from pathlib import Path

from packaging.requirements import Requirement
from packaging.utils import canonicalize_name

from heinzel import HeinzelError, __version__
from heinzel.kernel import (
    CorePin,
    DaemonHandoverPlan,
    DaemonMutationScope,
    HeadRefresh,
    ToolConstraintPolicy,
)
from heinzel.kernel._desktop_app import label
from heinzel.kernel._install_source import missing_kept_copies
from heinzel.kernel._logging import log_event, step
from heinzel.modules.system._handover import PendingHandoverError, RestoredHandoverError
from heinzel.modules.system._listed_releases import RELEASE_WHEELS
from heinzel.modules.system._models import (
    AnnouncedUpdate,
    KeptPlugin,
    KeptReport,
    PluginPlan,
    UpdatePlan,
    UpdateResult,
)
from heinzel.modules.system._service import RELEASE_TIMEOUT
from heinzel.modules.system._trial_start import TrialStart
from heinzel.modules.system.updater._announced import (
    Announcement,
    ToolSnapshot,
    allows_core,
    environment_versions,
    installed_commit,
    installed_identity,
    plugin_commit,
)
from heinzel.modules.system.updater._download import DownloadFailedError, not_downloaded
from heinzel.modules.system.updater._plugin_releases import COMMIT, PinnedPlugins
from heinzel.modules.system.updater._recovery_staging import supervised_recovery
from heinzel.modules.system.updater._there import index_releases, require_there
from heinzel.modules.system.updater._trial import Tried, put_back_message, tried_start
from heinzel.modules.system.updater._unreadable import KEEP_COMMAND, refusal, transient, unreadable
from heinzel.modules.system.updater._update_channels import UpdateChannels
from heinzel.modules.system.updater._update_heads import recorded_flavor
from heinzel.modules.system.updater._update_rules import (
    AGREED,
    Agreed,
    Before,
    Selection,
    UpdateChannel,
    added_options,
    is_newer,
    log,
    plan_token,
    plugin_plan,
    refused_by_hand,
    require_untouched,
    with_heads,
)
from heinzel.modules.system.updater._update_skip import SKIP
from heinzel.modules.system.updater._update_steps import Steps, own_rows
from heinzel.services.install._passed import Named
from heinzel.services.install._stale_pins import replacing_pins
from heinzel.services.install._startup_adoption import AdoptionDeferredError, CoreRelease
from heinzel.services.install._trusted_profile import bound_release


def wheel_requirement(pin: CorePin, version: str, digest: str) -> str:
    """Hz `version` as Dev and Beta install it: its own wheel at the official URL, bound by `digest` (ADR 0114).

    uv neither checks nor records that digest: the update reads the wheel and proves the installed core against it
    (`bound_release`), as `hz system update` there does.
    """
    return f"{pin.name} @ {RELEASE_WHEELS}{version}/heinzel-{version}-py3-none-any.whl#sha256={digest}"


class UpdateService(UpdateChannels):
    """Updates the uv tool environment Heinzelmännchen runs in, keeping its plugins."""

    _undownloaded: DownloadFailedError | None = None
    """Why uv could not download the announced versions, when it had not touched the tool folder."""

    def apply_announced(
        self,
        announced: Announcement,
        *,
        current: str = __version__,
        folder: Path | None = None,
        trial: Callable[[str], TrialStart | bool],
    ) -> AnnouncedUpdate:
        """Install exactly the announced versions, prove the new hz starts, or put everything back (ADR 0116).

        Every distribution in the tool folder is held at the version it has, by exact transient constraints, except
        hz at the announced version (or the running one) and each announced plugin at its own: uv installs exactly
        these or nothing. Only the announced packages are asked again (`--refresh-package`); a dependency the new
        versions need that isn't installed yet resolves only among uploads as old as the minimum ages
        (`--exclude-newer`). hz from a release tag is installed from the commit the tag named when it was announced,
        and the receipt names the tag again afterwards; so is a plugin pinned to a GitHub commit whose release tag was
        announced, and its receipt names that commit (ADR 0137). Other plugins from git, a folder or a URL can't be
        held this way, so their installation is updated by hand. Nothing installed runs to verify it: its metadata
        must name exactly these versions and commits. Then `trial` starts the new hz on throwaway folders. Any
        failure after the copy puts the tool folder back from it (`ToolSnapshot`), so its continuity record matches
        again and the daemon mutation completes with no handover pending.

        `folder` is where the copy is taken; without it, the state folder of the installation (`state`).

        Raises:
            HeinzelError: If the installation can't be updated this way, before anything was installed, or if there
                is no folder to copy into.
            OSError: If the copy can't be taken; nothing was installed.
            DownloadFailedError: If no server was reached; nothing was installed and the tool is as it was.

        It holds the installation's update lock (`_across_processes`), so it never runs beside a `hz system update`.
        """
        with self._across_processes("automatic"):
            answer = self._apply_announced(announced, current=current, folder=folder, trial=trial)
            if answer.updated:
                self._follow_plugins()
        if self._undownloaded is not None:  # raised only here: inside, it would leave the mutation pending
            raise self._undownloaded
        return answer

    def _without_released(self, announced: Announcement, current: str) -> Announcement | AnnouncedUpdate:
        """`announced` without the plugins released from a skip just now; the result when nothing else is left."""
        if not (released := set(self.release_skipped())):
            return announced
        left = replace(
            announced,
            plugins={n: v for n, v in announced.plugins.items() if n not in released},
            plugin_commits={n: c for n, c in announced.plugin_commits.items() if n not in released},
        )
        if left.core is not None or left.plugins:
            return left
        message = f"{', '.join(sorted(released))} updates from its repository again."
        return AnnouncedUpdate(updated=False, after=current, restored=False, refused=False, message=message)

    def release_readable(self) -> list[str]:
        """`release_skipped` under the update lock, for the web server's look for news."""
        if all(held.keep for held in self.kept_plugins().active(self._installation.plugin_pins()).values()):
            return []
        with self._across_processes("automatic"):
            return self.release_skipped()

    def recover_announced(self, folder: Path) -> bool:
        """Recover an interrupted automatic update under the same lock used for all updates; then follow the plugins."""
        recovered = False
        if next(folder.glob("before-update*"), None) is not None:
            with self._across_processes("automatic"):
                recovered = self._settle_left(folder)
        self._follow_plugins(settled=True)
        return recovered

    def _record_added(
        self,
        scope: DaemonMutationScope | None,
        policy: ToolConstraintPolicy,
        transient: tuple[str, ...],
        options: dict[str, object],
    ) -> None:
        """Note what this update adds to the receipt while uv runs, so a killed one can be released."""
        if scope is not None:
            scope.record_added(self._installation.added_constraint_entries(policy, transient), options)

    def _apply_announced(
        self, announced: Announcement, *, current: str, folder: Path | None, trial: Callable[[str], TrialStart | bool]
    ) -> AnnouncedUpdate:
        """`apply_announced`, under the update lock.

        Raises:
            HeinzelError: As `apply_announced` says.
            OSError: If the copy can't be taken; nothing was installed.
        """
        # Reset here, not in the caller: a checker would take the cause of its later `raise ... from` for None.
        self._undownloaded, self._unsettled, folder = None, None, folder or self._state_folder()
        self._settle_left(folder)
        chosen = self._chosen(announced, current)
        if isinstance(chosen, AnnouncedUpdate):
            return chosen
        announced, selection = chosen
        target = announced.core or current
        pin, core_requirement, plugin_pins, names = selection.pin, selection.core, selection.plugins, selection.names
        prefix = self._installation.prefix.resolve(strict=True)
        with (
            bound_release(core_requirement, self._read_wheel_or_later),
            supervised_recovery(
                self._installation, folder, getattr(self._web, "recovery_ready", None), data=self._data
            ),
            self._interpreter_for(announced.core),
            self._mutation() as scope,
        ):
            plan = scope.capture() if scope is not None else None
            # The announced plugins replace an exact pin an earlier change left in the receipt (n3qo4).
            with self._installation.tool_transaction(), replacing_pins(self._installation, announced.plugins):
                expected, guards, policy = self._prepare_announced(
                    (pin, plugin_pins, names), announced.plugins, current, target, scope
                )
                specs = selection.specs
                original_receipt = self._installation.receipt()
                untouched = {name: installed_identity(prefix, name) for name in selection.by_hand}
                moving = (["heinzel"] if announced.core else []) + list(announced.plugins)
                snapshot = None
                try:
                    # A standard-app wheel the receipt names bare stays the verified wheel it is (ADR 0116).
                    sources = self._installation.unchanged_wheel_sources([core_requirement, *specs], moving)
                    transient = (*guards, *sources)
                    constraints = (*self._installation.tool_constraints(), *transient)
                    self._installation.validate_install_constraints([core_requirement, *specs], constraints)
                    self._record_added(scope, policy, transient, added_options(announced))
                    before = self._fingerprints(include_content=True)
                    snapshot = ToolSnapshot.take(
                        prefix, folder, content=before.content if before.matched else None, expected=target
                    )
                    self._require_generation(current, before.generation)
                except (HeinzelError, OSError):
                    if snapshot is not None:
                        snapshot.discard()
                    if scope is not None:
                        self._abort_or_leave_pending(scope)
                    raise
                try:
                    generation = self._install_announced(
                        [core_requirement, *specs], (guards, sources, constraints), expected, announced
                    )
                    require_untouched(prefix, untouched)
                    generation = self._installation.remove_transient_tool_constraint(
                        expected=generation, original=policy, added=transient, options=added_options(announced)
                    )
                    if pin.kind == "release" and announced.digest is None:
                        generation = self._installation.name_core_by_tag(
                            expected=generation, commit=core_requirement.rsplit("@", 1)[1], tag=f"v{target}"
                        )
                    if selection.held_at_commit:  # they follow their branch or tag again, as before
                        generation = self._installation.restore_receipt_requirements(
                            expected=generation, original=original_receipt, names=selection.held_at_commit
                        )
                except Exception as exc:  # noqa: BLE001 - whatever failed, what it left is never what runs next
                    return self._put_back(snapshot, (scope, plan), before, current, self._why(exc, before, announced))
                if (tried := tried_start(trial, target)).trial.outcome != "started":
                    return self._put_back(snapshot, (scope, plan), before, current, None, tried=tried)
                result = UpdateResult(
                    before=current,
                    after=target,
                    latest=announced.core,
                    pinned_to=None,
                    updated=True,
                    message="",
                    next=[],
                )
                self._installed_for_good(prefix)
                if scope is not None and plan is not None:
                    self._finish_mutation(scope, plan, generation, result, before_handover=snapshot.discard)
                else:
                    snapshot.discard()
        heads = self._refresh_heads(target, core_changed=target != current)
        return AnnouncedUpdate(
            updated=True,
            after=target,
            restored=False,
            refused=False,
            message=with_heads(f"Installed hz {target}.", heads),
            trial=tried.trial,
            heads=heads,
        )

    def _read_wheel_or_later(self, version: str, digest: str) -> CoreRelease:
        """The release's own wheel, read before anything changes.

        Raises:
            DownloadFailedError: If the release server couldn't be reached.
        """
        try:
            return self._read_release_wheel(version, digest)
        except AdoptionDeferredError as exc:
            raise DownloadFailedError from exc

    def _chosen(self, announced: Announcement, current: str) -> "tuple[Announcement, Selection] | AnnouncedUpdate":
        """The news to install and what goes into uv for it, or why nothing is installed."""
        rest = self._without_released(announced, current)
        if not isinstance(rest, AnnouncedUpdate):
            rest = self._without_held(rest, self._installation.plugin_pins(), current)
        if isinstance(rest, AnnouncedUpdate):
            return rest
        selection = self._announced_selection(rest.core or current, rest)
        if not isinstance(selection, AnnouncedUpdate):
            require_there(self._installation, rest, selection.core)
        return selection if isinstance(selection, AnnouncedUpdate) else (rest, selection)

    def _without_held(
        self, announced: Announcement, pins: Sequence[CorePin], current: str
    ) -> Announcement | AnnouncedUpdate:
        """The news without what stays as installed; an answer instead when none is left or plugins stop it."""
        held = self.held_names(pins)
        rest = replace(
            announced,
            plugins={n: v for n, v in announced.plugins.items() if n not in held},
            plugin_commits={n: c for n, c in announced.plugin_commits.items() if n not in held},
        )
        if rest != announced and rest.core is None and not rest.plugins:
            message = "Nothing to install: the announced plugins stay as installed."
            return AnnouncedUpdate(updated=False, after=current, restored=False, refused=False, message=message)
        if waits := self._waiting_on(pins, rest.core or current):
            message, blocked = waits
            return AnnouncedUpdate(
                updated=False, after=current, restored=False, refused=False, blocked=blocked, message=message
            )
        return rest

    def _announced_selection(self, target: str, announced: Announcement) -> "Selection | AnnouncedUpdate":
        """What goes into uv, before anything changes: the exact core, and every plugin as it must stay or move.

        Plugins from git, a folder or a URL are updated by hand: they go in as installed (one from git at its commit)
        and must be unchanged afterwards. An answer instead: a release tag has no commit or such a plugin refuses.

        Raises:
            HeinzelError: If hz isn't a uv tool from a release or a person chose its wheel, a plugin from git has no
                commit, or an announced plugin isn't one from PyPI.
        """
        pin = self._installation.core_pin()
        if pin is None or not self._installation.requirements():
            msg = "Heinzelmännchen wasn't installed with `uv tool install`; it can't update itself."
            raise HeinzelError(msg)
        prefix = self._installation.prefix.resolve(strict=True)
        own_wheel = self._own_wheel(pin, "stable" if announced.digest is None else "dev")
        indexed = pin.kind in ("index", "default") and pin.git is None
        if announced.digest is not None:
            if announced.core is None or not (own_wheel or pin.kind in ("release", "index", "default")):
                return refused_by_hand(target, "This installation is pinned on purpose")
            core_requirement = wheel_requirement(pin, announced.core, announced.digest)
            self._note_own(core_requirement)  # only a wheel hz moves to: a plugin's update keeps the one there is
        elif pin.kind == "release" and pin.git:
            commit = announced.commit if announced.core is not None else installed_commit(prefix)
            if commit is None:
                return refused_by_hand(target, f"The release tag of hz {target} names no commit to hold it to")
            core_requirement = pin.at(commit)
        elif own_wheel and announced.core:  # back on Stable: to the package index
            core_requirement = f"{pin.name}>={announced.core}"
        elif indexed or (pin.is_release_wheel and announced.core is None):
            core_requirement = pin.requirement  # plugins only: hz stays the release wheel it is
        else:
            msg = "Only installations from release tags or the package index update themselves."
            raise HeinzelError(msg)
        plugin_pins = self._installation.plugin_pins()
        plugins = self._announced_plugins(prefix, plugin_pins, target, announced)
        if isinstance(plugins, AnnouncedUpdate):
            return plugins
        names, specs, by_hand, held_at_commit = plugins
        return Selection(pin, core_requirement, plugin_pins, names, specs, by_hand, held_at_commit)

    @staticmethod
    def _announced_plugins(
        prefix: Path, plugin_pins: list[CorePin], target: str, announced: Announcement
    ) -> tuple[list[str], list[str], list[str], list[str]] | AnnouncedUpdate:
        """Each plugin's name and requirement for uv, those updated by hand, and those held at their git commit.

        An announced plugin pinned to a commit of a GitHub repository goes in at the commit its release tag named
        when it was announced (ADR 0137); the receipt names that commit afterwards, so it stays pinned.

        Raises:
            HeinzelError: If a plugin from git has no commit to hold it to, or an announced plugin is neither an
                installed one from PyPI nor one pinned to a git commit with a recorded tag commit.
        """
        names: list[str] = [str(canonicalize_name(Requirement(plugin.requirement).name)) for plugin in plugin_pins]
        indexed = {name for name, plugin in zip(names, plugin_pins, strict=True) if plugin.kind == "index"}
        tagged = {
            name
            for name, plugin in zip(names, plugin_pins, strict=True)
            if plugin.kind == "commit" and plugin.git is not None and name in announced.plugin_commits
        }
        if missing := sorted((set(announced.plugins) - indexed - tagged) | (set(announced.plugin_commits) - tagged)):
            msg = (
                "Announced plugins aren't installed from PyPI or pinned to a tagged GitHub commit: "
                f"{', '.join(missing)}."
            )
            raise HeinzelError(msg)
        if unsafe := sorted(name for name, commit in announced.plugin_commits.items() if not COMMIT.fullmatch(commit)):
            msg = f"Announced plugin commits aren't full 40-hex commits, so nothing was installed: {', '.join(unsafe)}."
            raise HeinzelError(msg)
        specs: list[str] = []
        held_at_commit: list[str] = []
        for name, plugin in zip(names, plugin_pins, strict=True):
            if plugin.kind == "index":
                specs.append(plugin.requirement)
                continue
            if name in tagged and name in announced.plugins:
                specs.append(plugin.at(announced.plugin_commits[name]))
                continue
            if not allows_core(prefix, name, target):
                return refused_by_hand(
                    target, f"{name}, a plugin updated by hand, doesn't allow hz {target}. Update it first"
                )
            if plugin.git is None:
                specs.append(plugin.requirement)
                continue
            commit = plugin_commit(prefix, name)
            if commit is None:
                msg = f"{name} came from git but doesn't say from which commit; update it by hand."
                raise HeinzelError(msg)
            specs.append(plugin.at(commit))
            held_at_commit.append(name)
        return names, specs, sorted(set(names) - indexed - (tagged & set(announced.plugins))), held_at_commit

    def _prepare_announced(
        self,
        selection: tuple[CorePin, list[CorePin], list[str]],
        plugins: Mapping[str, str],
        current: str,
        target: str,
        scope: DaemonMutationScope | None,
    ) -> tuple[dict[str, str], tuple[str, ...], ToolConstraintPolicy]:
        """What to hold, as exact constraints, and the receipt's own policy to keep; read from disk, never run.

        Every distribution in the tool folder is held at its version, apart from hz and the announced plugins.

        Raises:
            HeinzelError: If the selection, the running version or the installed versions can't be verified.
        """
        pin, plugin_pins, names = selection
        self._verify_selection(pin, plugin_pins, scope)
        try:
            self._require_running_version(current)
            installed = self._installation.installed_versions(names)
            expected = {"heinzel": target}
            expected.update({name: installed[name] for name in names if name in installed})
            expected.update(plugins)
            held = environment_versions(self._installation.prefix.resolve(strict=True))
            held.update(expected)
            policy = self._installation.capture_tool_constraint_policy()
        except HeinzelError:
            if scope is not None:
                self._abort_or_leave_pending(scope)
            raise
        return expected, tuple(f"{name}=={version}" for name, version in held.items()), policy

    def _why(self, exc: Exception, before: "Before", announced: Announcement) -> str:
        """Why the install failed, noting one where uv couldn't download it and changed nothing."""
        away = not_downloaded(exc, index_releases(announced))
        if away is not None and self._is_still(before):  # compared now: the put-back renews the folder's identity
            self._undownloaded = away
        return f"{exc}"

    def _put_back(  # noqa: PLR0913 - the copy, the mutation, what it was and why
        self,
        snapshot: ToolSnapshot,
        lifecycle: tuple[DaemonMutationScope | None, DaemonHandoverPlan | None],
        before: "Before",
        current: str,
        why: str | None,
        *,
        tried: Tried | None = None,
    ) -> AnnouncedUpdate:
        """Put the tool folder back from `snapshot`; its continuity matches again and the mutation completes.

        Raises:
            HeinzelError: If it can't be put back, or isn't as it was afterwards; explicit recovery is required.
            RestoredHandoverError: If the rollback succeeded but the daemon handover is uncertain.
        """
        scope, plan = lifecycle
        refused = tried is not None and tried.trial.broken
        generation = self._restore_copy(snapshot, before, current)
        if scope is not None and plan is not None:
            # The folder is as it was, byte for byte, but not inode for inode: the mutation completes with the
            # original generation, its record stays valid, and the daemon is handed over to the same code.
            scope.verified_complete(generation)
            try:
                scope.request(plan)
            except PendingHandoverError as exc:
                # The manager failure must not hide a failed startup trial or its refusal.
                raise RestoredHandoverError(exc, why, refused=refused, tried=tried and tried[:2]) from exc
        if tried is not None and tried.ends is not None:  # asked to end during the trial, this process now may
            raise tried.ends
        message, trial = put_back_message(current, why, tried and tried[:2]), tried and tried.trial
        return AnnouncedUpdate(
            updated=False, after=current, restored=True, refused=refused, message=message, trial=trial
        )

    def update(  # noqa: PLR0913 - what a person can ask for, each a keyword
        self,
        source: str | None = None,
        current: str = __version__,
        channel: UpdateChannel = "stable",
        *,
        agreed: UpdatePlan | None = None,
        shown: UpdatePlan | None = None,
        desktop: bool = False,
        restart: bool = False,
        from_app: bool = False,
        daemon: bool = True,
        skip: Sequence[str] = (),
        named: Named | None = None,
    ) -> UpdateResult:
        """Update to the latest release, or reinstall from `source`; `current` is the version running now.

        After a change, every installed long-running head is moved onto the installed code through its own owned
        restart path and asked which version its live process loaded (`heads`): the daemon's handover tick and the
        persistent web server. The update is complete only when each is verified; the message says which aren't.
        A daemon that runs older code than is installed is restarted too, even when nothing changed. With `daemon`
        false none of them is restarted: the result says which one still runs older code.

        `channel` is what the installation follows: `beta` or `dev` (the wheel of the newest release that passed its
        tests, verified by digest, or of `named`, asked for by its number), stable, also `release` (GitHub's Latest,
        exactly; from `main` once it is as new, never as a downgrade), or `main` (its newest commit).

        A plugin from git in `skip`, or kept by choice (`keep`), goes in from its installed files; its repository is not
        read. Any other one whose repository can't be read stops the update before any change, with how to skip it.

        With `agreed` (the plan a person saw and agreed to) each plugin goes in as that plan says (`moves_to`): one
        pinned to an exact index version follows the index from that version up, and one pinned to a commit of a
        GitHub repository that tags its releases goes to the commit of its newest release tag, as automatic updates
        install it (ADR 0137). Nothing is asked again for them, and never with `source`, which installs exactly
        what it names. The agreement belongs to this call alone. `shown` is the plan the progress rows are announced
        from; without `agreed` it still holds hz itself. With `desktop` the new hz's own `hz app install` brings an
        installed desktop app along; a failure there never undoes the update. With `restart` an open app is quit and
        reopened by it, unless `from_app` says the app itself runs this update: then it installs when the app is quit.

        Raises:
            HeinzelError: If Heinzelmännchen wasn't installed with `uv tool install`, another update runs in this
                process, the latest release can't be asked for, or the install fails, naming the plugins that
                block it; Heinzelmännchen still works.
        """
        if not self._updating.acquire(blocking=False):
            msg = "An update is already running here; wait for it to finish, then look at the result."
            raise HeinzelError(msg)
        moves = replace(Agreed.of(agreed, shown) if source is None else Agreed(), named=named)
        held = AGREED.set(moves)
        self._restart_daemon = daemon
        chosen = SKIP.set(frozenset(str(canonicalize_name(name)) for name in skip))
        try:
            with self._across_processes("manual"):
                return self._update_with_steps(
                    source, current, channel, shown=shown, desktop=(desktop, restart, from_app), daemon=daemon
                )
        finally:
            self._restart_daemon = True
            SKIP.reset(chosen)
            AGREED.reset(held)
            self._updating.release()

    def _update_with_steps(  # noqa: PLR0913 - the answers of one call
        self,
        source: str | None,
        current: str,
        channel: UpdateChannel,
        *,
        shown: UpdatePlan | None,
        desktop: tuple[bool, bool, bool],
        daemon: bool,
    ) -> UpdateResult:
        self._recover_web_launcher()
        self.prepare(SKIP.get())  # under the update lock, like all of this: it may change the tool folder
        started = self._clock()
        self._handover = self._unsettled = None
        self._without_copy = False
        pins = self._installation.plugin_pins()
        names = [self.plugin_name(pin) for pin in pins]
        app = self._desktop_state()
        ran = self._daemon_version()
        steps = self._steps = Steps(
            self._progress,
            own_rows(names, shown),
            len(names),
            desktop=None if app is None else label(app.variant),
            daemon=ran is not None,
        )
        try:
            steps.start("check")
            try:
                result = self._by_hand(steps, source, current, channel)
            except HeinzelError as exc:
                steps.fail(str(exc).splitlines()[0])
                raise
            steps.installed(result)
            self._follow_plugins()
            heads: list[HeadRefresh] = []
            steps.start("daemon")
            heads += self._service_heads(result, ran, daemon=daemon)
            steps.services(heads)
            if app is not None:
                steps.start("desktop")
                head = self._app_head(result, app, desktop)
                heads.append(head)
                steps.desktop(head)
            seconds = round(self._clock() - started, 1)
            message = self._with_way_back(with_heads(result.message, heads) if result.updated else result.message)
            return result.model_copy(update={"heads": heads, "message": message, "seconds": seconds})
        finally:
            self._steps = None

    def _recover_web_launcher(self) -> None:
        """Finish a web launcher change a sleep or shutdown interrupted; its fences would hold this update.

        Raises:
            HeinzelError: If it can't be finished; the message names the command that finishes it. Nothing was
                installed.
        """
        recover = getattr(self._web, "recover", None)
        if recover is None:
            return
        if recover() is not None:
            log_event(log, "update.web_launcher.recovered", outcome="ok")

    def plan(
        self,
        current: str = __version__,
        channel: UpdateChannel = "stable",
        skip: Sequence[str] = (),
        named: Named | None = None,
    ) -> UpdatePlan:
        """What a confirmed update would change: hz (to `named` if given), each plugin, and whether the app comes along.

        Only asks (the release source, PyPI, GitHub tags), and anew: a person wants to know now. What can't be asked
        says so, and moves nothing. Its `token` names exactly this plan, so an update can tell whether it still holds.
        """
        pins = self._installation.plugin_pins()
        with step(log, "update.plan", operation="system.update") as outcome:
            latest = self._looked_by_hand(current, channel) if named is None else named.release.version
            found, newer = self._asked_plugins(pins)
            try:
                installed = self._installation.installed_versions([self.plugin_name(pin) for pin in pins])
            except HeinzelError:
                installed = {}
            plans = [plugin_plan(pin, installed, found, newer) for pin in pins]
            plans = self._with_unreadable(plans, pins, skip, latest or current)
            outcome.note(
                moved=sorted(p.distribution for p in plans if p.moves_to),
                ahead=sorted(found.ahead),
                unasked=sorted(found.unasked),
            )
            if latest is None or found.unasked:
                outcome.skip("a release source couldn't be asked")
        core, left_out = self._core_said(current, latest, channel, named)
        return UpdatePlan(
            current=current,
            latest=latest,
            target=latest if latest is not None and channel != "main" and is_newer(latest, current) else None,
            core=core,
            left_out=left_out,
            plugins=plans,
            desktop=self._app_comes_along(latest or current),
            desktop_running=self._app_comes_along(latest or current) and self._running(),
            desktop_variant=self._variant(self._found(), recorded_flavor(self._receipt())),
            daemon=self._daemon_version() is not None,
            token=plan_token(latest, plans),
        )

    def _with_unreadable(
        self, plans: list[PluginPlan], pins: Sequence[CorePin], once: Sequence[str], target: str
    ) -> list[PluginPlan]:
        """Each plugin that is skipped, kept or can't be read says so, and whether `target` still allows it.

        Nothing is changed, and a kept plugin's repository is not asked.
        """
        held = self.kept_plugins().active(list(pins))
        skipped = self.require_known(once) if once else frozenset[str]()
        found = unreadable(list(pins), self._probe, skipped)
        result: list[PluginPlan] = []
        for line in plans:
            name = line.distribution
            if name not in skipped and name not in found and name not in held:
                result.append(line)
                continue
            version = line.installed or "its version"
            stays = True
            kept = name in held and held[name].keep
            source = held[name].pin if name in held else None
            if kept:
                detail = f"Kept at {version} by your choice; its repository is not needed."
            elif name in skipped:
                detail = f"Skipped this time: it stays at {version}."
            elif name in found:
                detail = f"Can't read its repository: {found[name]}. Skip it to keep {version} and update the rest."
            elif source is None or source.git is None or (self._probe is not None and self._probe(source.git)):
                detail = f"Skipped before: it stays at {version} until its repository can be read again."
            else:
                detail = f"Skipped before: this update takes it from its repository again, now at {version}."
                stays = False
            if stays and not allows_core(self._installation.prefix.resolve(strict=True), name, target):
                detail += (
                    f" hz {target} doesn't allow {version}, so hz goes no further than this plugin allows: let it "
                    f"update again, or remove it yourself (`hz system plugin remove {name}`)."
                )
            result.append(
                PluginPlan(
                    distribution=name,
                    installed=line.installed,
                    action="unreadable" if name in found else "kept",
                    detail=detail,
                    remembered=kept or None,
                )
            )
        return result

    def keep(self, plugin: str | None = None, *, undo: bool = False) -> KeptReport:
        """Keep a plugin from git as installed, or let it update again; without a name, list the kept ones.

        Both happen at once: keeping installs it from its own files, so nothing needs its repository from here on,
        adding and removing other plugins included.

        Raises:
            HeinzelError: If there is no state folder, `plugin` names no installed plugin from git, or it can't be let
                go because its repository can't be read.
            OSError: If the choice can't be saved.
        """
        message = ""
        if plugin is not None:
            name = str(canonicalize_name(plugin))
            with self._across_processes("manual"):
                if undo:
                    message = (
                        f"{name} updates again with the next update."
                        if self.let_go(name)
                        else f"{name} wasn't kept; nothing changed."
                    )
                else:
                    self.hold(name, keep=True)
                    message = (
                        f"{name} stays at its installed version in every update until `{KEEP_COMMAND} {name} --undo`."
                    )
        elif self.cut_short():
            with self._across_processes("manual"):
                self.recover_change()
            message = "An earlier keep or skip that was cut short has been put back."
        held = self.kept_plugins().active(self._installation.plugin_pins())
        installed = self._installation.installed_versions(list(held)) if held else {}
        kept = [
            KeptPlugin(distribution=name, version=installed.get(name), once=not held[name].keep)
            for name in sorted(held)
        ]
        return KeptReport(kept=kept, message=message)

    def blocker(self, core: str | None, current: str) -> str | None:
        """Why an automatic update to `core` waits for the person's choice about a plugin; None when it doesn't."""
        waits = self._waiting_on(self._installation.plugin_pins(), core or current)
        return waits[0] if waits is not None and waits[1] else None

    def _waiting_on(self, pins: Sequence[CorePin], target: str) -> tuple[str, bool] | None:
        """Why plugins stop an automatic update to `target`, and whether only the person can change that.

        Held plugins are installed from their own files, so only the others' repositories are asked.
        """
        if gone := missing_kept_copies(pins):
            return gone, True
        if found := unreadable(list(pins), self._probe):
            return refusal(found), not all(transient(reason) for reason in found.values())
        prefix = self._installation.prefix.resolve(strict=True)
        if blocked := sorted(n for n in self.held_names(pins) if not allows_core(prefix, n, target)):
            return self.held_back(blocked, target), True
        return None

    def _asked_plugins(self, pins: Sequence[CorePin]) -> tuple[PinnedPlugins, Mapping[str, str]]:
        """The releases of pinned plugins and of those that follow the index; a source that fails moves nothing."""
        try:
            found = self._pinned_plugins(RELEASE_TIMEOUT) if self._pinned_plugins is not None else PinnedPlugins()
        # Isolation boundary: whatever PyPI or GitHub raises, every plugin stays and the plan says why.
        except Exception as exc:  # noqa: BLE001
            reason = f"its releases couldn't be asked ({exc})"
            found = PinnedPlugins(unasked={self.plugin_name(pin): reason for pin in pins})
        try:
            newer = self._newer_plugins(RELEASE_TIMEOUT) if self._newer_plugins is not None else {}
        # Isolation boundary: the plan then names no target for the followers; the update asks again anyway.
        except Exception:  # noqa: BLE001
            newer = {}
        return found, newer

"""The update service's install: one `uv tool install` of hz and its plugins, converged and verified."""

__lazy_modules__ = [
    "heinzel.modules.system._models",
    "heinzel.modules.system.plugin._sources",
    "heinzel.modules.system.updater._announced",
    "heinzel.modules.system.updater._there",
    "heinzel.modules.system.updater._update_agreed",
    "heinzel.modules.system.updater._update_report",
    "heinzel.modules.system.updater._update_rules",
]

import importlib.metadata
import re
import tempfile
from collections.abc import Callable, Collection, Generator, Mapping
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import urlsplit

from packaging.requirements import Requirement
from packaging.utils import canonicalize_name
from packaging.version import Version

from heinzel import HeinzelError
from heinzel.kernel import (
    CorePin,
    DaemonMutationScope,
    subprocess_environment,
)
from heinzel.modules.system._models import UpdateResult
from heinzel.modules.system.plugin._sources import dependents, git_credentials, required_by
from heinzel.modules.system.updater._announced import (
    Announcement,
    ToolSnapshot,
    environment_versions,
    installed_commit,
    plugin_commit,
    sync_tree,
)
from heinzel.modules.system.updater._there import cut_offs
from heinzel.modules.system.updater._update_agreed import Held, attempt_constraints, guards, within
from heinzel.modules.system.updater._update_back import UNCHANGED, Lifecycle, UpdateWayBack
from heinzel.modules.system.updater._update_report import NEEDS
from heinzel.modules.system.updater._update_rules import (
    AGREED,
    DISAGREED,
    Installed,
    Mode,
    blocking_plugins,
    index_preferred_release,
    install_message,
    is_conflict,
    uv_reason,
    verify_core_selection,
    with_summary,
)
from heinzel.services.install._trusted_profile import bound_release, release_wheel


class UpdateInstall(UpdateWayBack):
    """Installs hz and its plugins in one resolver step and verifies the result."""

    _lookup_failure: str | None = None
    """Why the last release lookup found nothing, when a person can act on it (GitHub's rate limit); else None."""

    _read_release_wheel = staticmethod(release_wheel)
    """Reads a release's own wheel and holds it to its digest, before anything is installed (`bound_release`)."""

    @contextmanager
    def _changing(self) -> Generator[None]:
        """One small change of the tool folder: complete, or put back from a copy.

        The copy is where automatic updates keep theirs, so a process that dies here is recovered like an interrupted
        automatic update: by the next change, and by the web server's start.

        Yields:
            Nothing; the change happens inside.

        Raises:
            HeinzelError: If the copy can't be taken or put back.
            OSError: If it can't be read or written.
        """
        current = self._installation.installed_core_version()
        prefix = self._installation.prefix.resolve(strict=True)
        with self._mutation() as scope:
            self._note_change()  # first: a kill from here on leaves a mutation that only this note can explain
            if scope is not None:
                try:
                    scope.capture()
                except (HeinzelError, OSError):
                    self._forget_change()  # a refusal changed nothing, so it leaves nothing behind
                    raise
            with self._installation.tool_transaction():
                try:
                    before = self._fingerprints(include_content=True)
                    snapshot = ToolSnapshot.take(
                        prefix,
                        self._state_folder() / "auto-update",
                        content=before.content if before.matched else None,
                        plugin_change=True,
                    )
                except (HeinzelError, OSError):
                    if scope is not None:
                        self._abort_or_leave_pending(scope)
                    raise
                try:
                    yield
                    generation = self._installation.startup_fingerprint()
                    if before.matched:
                        self._installation.record_startup_state(expected=generation)
                    sync_tree(prefix)
                except BaseException:
                    restored = self._restore_copy(snapshot, before, current)
                    if scope is not None:
                        scope.verified_complete(restored)
                        scope.finish_without_handover()
                    self._forget_change()
                    raise
                if scope is not None:
                    scope.verified_complete(generation)
                snapshot.discard()
                if scope is not None:
                    scope.finish_without_handover()
                self._forget_change()

    def git_environment(self) -> dict[str, str]:
        """The person's gh login for git, when gh is there."""
        return git_credentials(subprocess_environment())

    def _install_announced(
        self,
        requirements: list[str],
        policy: tuple[tuple[str, ...], tuple[str, ...], tuple[str, ...]],
        expected: dict[str, str],
        announced: Announcement,
    ) -> str:
        """Run uv with every version held, then read the new metadata; the generation installed.

        Raises:
            HeinzelError: If uv fails, or the metadata names other versions or another commit than announced.
        """
        guards, sources, constraints = policy
        command = self._installation.tool_install_command(requirements[0], requirements[1:], reinstall=False)
        moving = (["heinzel"] if announced.core else []) + list(announced.plugins)
        for name in moving:  # only what was announced is asked again and reinstalled; the rest stays as it is
            command += ["--refresh-package", name, "--reinstall-package", name]
        command += cut_offs(announced)
        # uv records both in the receipt (`[tool.options]`); `added_options` names them so they are taken out again.
        self._installation.run(
            command,
            "uv couldn't install exactly the announced versions",
            f"Installing hz {expected['heinzel']}",
            git_credentials(subprocess_environment()),
            additional_constraints=(*guards, *sources),
        )
        generation = self._installation.startup_fingerprint()
        self._installation.verify_installed_requirements(
            requirements, expected_version=expected["heinzel"], constraints=constraints
        )
        held = dict(constraint.split("==", 1) for constraint in guards)
        found = environment_versions(self._installation.prefix.resolve(strict=True))
        if differ := [
            f"{name} {found.get(name, 'nothing')} instead of {version}"
            for name, version in held.items()
            if found.get(name) != version
        ]:
            msg = f"uv installed {', '.join(differ)}"
            raise HeinzelError(msg)
        installed = installed_commit(self._installation.prefix.resolve(strict=True))
        commit = requirements[0].rsplit("@", 1)[1] if " @ git+" in requirements[0] else None
        if commit is not None and installed != commit:
            msg = f"hz came from commit {(installed or 'none')[:12]}, not {commit[:12]}"
            raise HeinzelError(msg)
        for name, wanted in announced.plugin_commits.items():  # a tagged plugin: exactly the commit announced
            if (came := plugin_commit(self._installation.prefix.resolve(strict=True), name)) != wanted:
                msg = f"{name} came from commit {(came or 'none')[:12]}, not {wanted[:12]}"
                raise HeinzelError(msg)
        return generation

    def _install(  # noqa: PLR0913 - preserve one validated target for update and recovery
        self,
        core: str,
        pin: CorePin,
        plugins: list[CorePin],
        *,
        current: str,
        latest: str | None,
        target: str | None,
        channel: str | None = None,
        automatic: bool = True,
        generation: str | None = None,
        exact_core: str | None = None,
    ) -> UpdateResult:
        self.require_readable(plugins)
        with (
            bound_release(core, self._read_release_wheel),
            self._interpreter_for(self._target_release(pin, current, latest, target)),
            self.replacing_pins(plugins),
            self._mutation() as scope,
        ):
            plan = scope.capture() if scope is not None else None
            with self._installation.tool_transaction():
                self._verify_selection(pin, plugins, scope)
                if automatic:
                    self._verify_automatic_generation(current, generation, scope)
                expected = exact_core or self._target_release(pin, current, latest, target)
                with self._way_back((scope, plan), current, expected) as retire:
                    result, candidate = self._install_scoped(
                        core,
                        pin,
                        plugins,
                        current=current,
                        latest=latest,
                        target=target,
                        channel=channel,
                        scope=scope,
                        explicit_source=not automatic,
                        exact_core=exact_core,
                    )
                    self._settle_own_wheel()
                    if scope is not None and plan is not None:
                        result = self._finish_mutation(scope, plan, candidate, result, before_handover=retire)
                    return result

    def _install_scoped(  # noqa: PLR0913 - what is installed, from where, with which plugins, and what for
        self,
        core: str,
        pin: CorePin,
        plugins: list[CorePin],
        *,
        current: str,
        latest: str | None,
        target: str | None,
        channel: str | None = None,
        scope: DaemonMutationScope | None = None,
        explicit_source: bool = False,
        exact_core: str | None = None,
    ) -> tuple[UpdateResult, str | None]:
        """Install `core` with every plugin in one run; a plugin that blocks it is kept or taken out, never blocking.

        With an agreed plan, hz (at `exact_core`) and every plugin the plan asked are held to its versions for this
        run only (`_update_agreed`); anything else installed is put back and refused. With the pins kept only hz is,
        and at the version it has when a plugin forbids the other.

        Raises:
            HeinzelError: If hz can't be installed even without its plugins, or doesn't start after it.
        """
        self._start_step("install")
        before = self._plugin_versions()
        activity = f"Updating Heinzelmännchen{f' to {target}' if target else ''}"
        environment = git_credentials(subprocess_environment())
        original = self._original_generation()
        exact: Mapping[str, str] = AGREED.get().exact(exact_core) if not explicit_source else {}
        with (
            self._install_constraints(
                core,
                current,
                self._constraint_candidates(core, plugins, before),
                enabled=not explicit_source,
                scope=scope,
                exact=exact,
            ) as (constraints, captured_constraints, exact),
            self._held(exact, scope, self._stays(exact, current) if target is None else None) as held,
        ):
            preferred = index_preferred_release(pin, current, latest, captured_constraints) if target is None else None
            modes, reasons, failure, minimum = self._converge(
                core,
                plugins,
                before,
                activity,
                environment=environment,
                may_drop=True,
                constraints=constraints,
                preferred=preferred,
                held=held,
            )
            self._settle(
                held,
                modes,
                (core, plugins, before),
                lambda: self._still_working(pin, plugins, current, environment, original),
            )
        if modes is None:
            constraint_hint = (
                " Inspect existing constraints; to change them intentionally, choose an explicit uv command."
                if explicit_source and constraints is not None
                else ""
            )
            if scope is not None:
                msg = f"Could not update hz {current}: {failure}\n{self._left_as(scope)}{constraint_hint}".rstrip()
                raise HeinzelError(msg)
            failure_message = self._failure(
                pin, plugins, current, target, failure, environment=environment, original=original
            )
            msg = f"{failure_message}{constraint_hint}"
            raise HeinzelError(msg)
        candidate = self._held_still(self._installation.startup_fingerprint) if scope is not None else None
        selected = self._selected_requirements(core, plugins, modes, before)
        metadata = self._verified(
            selected,
            expected_version=target.removeprefix("v")
            if target and re.fullmatch(r"v[0-9]+\.[0-9]+\.[0-9]+[a-zA-Z0-9.+-]*", target)
            else None,
            forbidden=tuple(name for name, mode in modes.items() if mode == "drop"),
            constraints=captured_constraints,
        )
        verify_core_selection(metadata["heinzel"], current, minimum, explicit_source=explicit_source)
        try:
            after = self._version()
        except HeinzelError as exc:
            installed = f"uv installed {target}" if target else "uv upgraded hz"
            recovery = (
                self._left_as(scope)
                if scope is not None
                else self._still_working(pin, plugins, current, environment, original)
            )
            msg = f"{installed}, but hz doesn't start.\n{recovery}".rstrip()
            raise HeinzelError(msg) from exc
        if Version(after) != Version(metadata["heinzel"]):
            msg = "The running hz version does not match its inspected metadata."
            raise HeinzelError(msg)
        now = self._installation.core_pin()
        message = install_message(
            current,
            after,
            latest,
            target=target,
            channel=channel,
            explicit_source=explicit_source,
            index_lookup_failed=pin.kind == "index" and channel is None and not explicit_source and latest is None,
            lookup_failure=self._lookup_failure,
        )
        after_plugins = self._plugin_versions(strict=True)
        self._verify_plugin_versions(metadata, after_plugins)
        held_names = self.held_names(plugins)
        updates = self._plugin_updates(plugins, modes, reasons, before, after_plugins, held_names)
        updates = self._said_incompatible(updates, latest)
        message = with_summary(message, updates)
        if candidate is not None and self._held_still(self._installation.startup_fingerprint) != candidate:
            candidate = None
        return UpdateResult(
            before=current,
            after=after,
            latest=latest,
            pinned_to=now.ref if now else None,
            updated=after != current or target is not None or any(u.status == "upgraded" for u in updates),
            message=message,
            next=[],
            plugins=updates,
        ), candidate

    @staticmethod
    def _stays(exact: Mapping[str, str], current: str) -> dict[str, str]:
        """What holds hz instead of `exact` when a plugin forbids that one: its own version, with the pins kept."""
        return {"heinzel": current} if AGREED.get().pins_kept and exact.get("heinzel", current) != current else {}

    def _with_plugins(
        self, result: UpdateResult, pin: CorePin, plugins: list[CorePin], generation: str | None
    ) -> UpdateResult:
        """`result` of an update that leaves hz as it is, with the plugins asked again.

        The ones that follow a branch or an index may have a newer version. hz stays where it is, so a plugin that
        can't move is kept, never dropped.
        """
        # A core that follows a branch would move with the reinstall, which is `--source`'s job, not this one's.
        if pin.kind not in ("release", "commit", "local", "url") or not (
            AGREED.get().moves or any(p.kind in ("index", "default", "ref") for p in plugins)
        ):
            return result
        self.require_readable(plugins)  # only now is anything reinstalled
        with self._mutation() as scope:
            plan = scope.capture() if scope is not None else None
            return self._refresh_plugins(result, pin, plugins, (scope, plan), generation)

    def _refresh_plugins(
        self,
        result: UpdateResult,
        pin: CorePin,
        plugins: list[CorePin],
        lifecycle: Lifecycle,
        generation: str | None,
    ) -> UpdateResult:
        scope, plan = lifecycle
        self._start_step("install")
        environment = git_credentials(subprocess_environment())
        with self._installation.tool_transaction():
            self._verify_selection(pin, plugins, scope)
            self._verify_automatic_generation(result.before, generation, scope)
            with self._way_back(lifecycle, result.before) as retire:
                before = self._plugin_versions()
                original = self._original_generation()
                candidates = self._constraint_candidates(pin.requirement, plugins, before)
                with (
                    self._install_constraints(
                        pin.requirement,
                        result.before,
                        candidates,
                        enabled=False,
                        scope=scope,
                        exact=AGREED.get().exact(None),
                    ) as (constraints, captured_constraints, exact),
                    self._held(exact, scope) as held,
                ):
                    modes, reasons, failure, _ = self._converge(
                        pin.requirement,
                        plugins,
                        before,
                        "Updating the plugins",
                        environment=environment,
                        may_drop=False,
                        constraints=constraints,
                        held=held,
                    )
                    self._settle(
                        held,
                        modes,
                        (pin.requirement, plugins, before),
                        lambda: self._still_working(pin, plugins, result.before, environment, original),
                    )
                if modes is None:
                    if scope is not None:
                        recovery = self._left_as(scope)
                        if not recovery:  # uv had begun: the old version goes back
                            msg = f"Could not update the plugins: {failure}"
                            raise HeinzelError(msg)
                        if recovery != UNCHANGED:
                            msg = "The plugin update was uncertain; explicit recovery is required."
                            raise HeinzelError(msg)
                    else:
                        recovery = self._still_working(pin, plugins, result.before, environment, original)
                    names = blocking_plugins([p.requirement for p in plugins], failure) or [
                        self.plugin_name(p) for p in plugins
                    ]
                    reason = f"Not updated: {uv_reason(failure)}"
                    updates = [
                        self._unchanged(p, before, reason if self.plugin_name(p) in names else None) for p in plugins
                    ]
                    return result.model_copy(
                        update={"plugins": updates, "message": f"{with_summary(result.message, updates)}\n{recovery}"}
                    )
                candidate = self._held_still(self._installation.startup_fingerprint) if scope is not None else None
                selected = self._selected_requirements(pin.requirement, plugins, modes, before)
                metadata = self._verified(selected, expected_version=pin.version, constraints=captured_constraints)
                if Version(metadata["heinzel"]) < Version(result.before):
                    msg = (
                        "The resolved automatic update is older than the installed core; "
                        "no changed code was started and explicit recovery is required."
                    )
                    raise HeinzelError(msg)
                if Version(self._version()) != Version(metadata["heinzel"]):
                    msg = "The running hz version does not match its inspected metadata."
                    raise HeinzelError(msg)
                after = self._plugin_versions(strict=True)
                self._verify_plugin_versions(metadata, after)
                updates = self._plugin_updates(plugins, modes, reasons, before, after, self.held_names(plugins))
                refreshed = result.model_copy(
                    update={
                        "plugins": updates,
                        "message": with_summary(result.message, updates),
                        "updated": result.updated or any(u.status == "upgraded" for u in updates),
                    }
                )
                if scope is not None and plan is not None:
                    if self._held_still(self._installation.startup_fingerprint) != candidate:
                        candidate = None
                    if not refreshed.updated and self._abort_or_leave_pending(scope):
                        return refreshed  # nothing changed, so the daemon is not handed over
                    refreshed = self._finish_mutation(scope, plan, candidate, refreshed, before_handover=retire)
                return refreshed

    def _selected_requirements(
        self, core: str, plugins: list[CorePin], modes: dict[str, Mode], before: dict[str, Installed]
    ) -> list[str]:
        return [
            self._installation.core_requirement(core),
            *(
                self._spec(plugin, modes[self.plugin_name(plugin)], core, before.get(self.plugin_name(plugin)))
                for plugin in plugins
                if modes[self.plugin_name(plugin)] != "drop"
            ),
        ]

    @contextmanager
    def _install_constraints(  # noqa: PLR0913 - what is installed, the policy, and what an agreement holds
        self,
        core: str,
        current: str,
        candidates: list[str],
        *,
        enabled: bool,
        scope: DaemonMutationScope | None,
        exact: Mapping[str, str] | None = None,
    ) -> Generator[tuple[Path | None, tuple[str, ...], Mapping[str, str]]]:
        """Preserve prior constraints and add an automatic index floor where needed.

        `exact` is what an agreed plan holds for this run (`_update_agreed`). An exact hz replaces the floor; without
        one a floor is needed, and nothing is held: its guards couldn't be taken out of the receipt behind the floor.

        Yields:
            A private constraints file when needed, the exact captured policy, and what is held exactly.

        Raises:
            HeinzelError: If existing constraints or the selected source cannot be preserved safely.
            OSError: If the private constraints file cannot be written or removed.
        """
        requirement = Requirement(self._installation.core_requirement(core))
        pinned = any(
            item.operator in {"==", "==="} and not item.version.endswith(".*") for item in requirement.specifier
        )
        held = dict(exact or {})
        try:
            constraints = self._installation.tool_constraints()
            constraints = self._constraint_wheel_hashes(requirement, candidates, constraints)
            if AGREED.get().pins_kept and "heinzel" in held:
                held = within(constraints, held, current)
            if enabled and requirement.url is None and not pinned and "heinzel" not in held:
                constraints.append(f"heinzel>={Version(current)}")
                held = {}
            captured = tuple(constraints)
            # Candidates include new and keep alternatives for each plugin, not one simultaneous selection.
            for candidate in candidates:
                self._installation.validate_install_constraints([candidate], captured)
            if held:
                self._installation.validate_install_constraints(
                    [candidates[0]], (*captured, *guards(held, dict.fromkeys(held, "new")))
                )
            if not constraints:
                yield None, captured, held
                return
            with tempfile.TemporaryDirectory(prefix="heinzel-update-") as directory:
                path = Path(directory) / "constraints.txt"
                path.write_text("\n".join(constraints) + "\n", encoding="utf-8")
                yield path, captured, held
        except (HeinzelError, OSError):
            if scope is not None:
                self._abort_or_leave_pending(scope)
            raise

    @contextmanager
    def _held(
        self, exact: Mapping[str, str], scope: DaemonMutationScope | None, instead: Mapping[str, str] | None = None
    ) -> Generator[Held]:
        """What an agreed install holds exactly, with the receipt's policy; `instead` for when that has no solution.

        Yields:
            The holding.

        Raises:
            HeinzelError: If the policy can't be captured; nothing was installed.
        """
        receipt = self._installation.receipt()
        if not exact:
            yield Held({}, receipt)
            return
        policy = self._installation.capture_tool_constraint_policy()
        if scope is not None:  # every guard an attempt may add: hz, and each plugin at its new version
            added = tuple(dict.fromkeys(line for held in (exact, instead or {}) for line in _guards(held)))
            scope.record_added(self._installation.added_constraint_entries(policy, added), {})
        yield Held(exact, receipt, policy, instead=instead)

    def _settle(
        self,
        held: Held,
        modes: dict[str, Mode] | None,
        selection: tuple[str, list[CorePin], dict[str, Installed]],
        fallback: Callable[[], str],
    ) -> None:
        """Verify agreed versions and take temporary guards and fallback requirements out of the receipt.

        Raises:
            HeinzelError: If the metadata names another version than the plan, or the receipt can't be verified.
            OSError: If the receipt can't be written.
        """
        if modes is None:
            return
        core, plugins, before = selection
        selected = self._selected_requirements(core, plugins, modes, before)
        differ = held.settle_guards(self._installation, modes, selected)
        if not differ:
            held.restore_index_requirements(self._installation, plugins, modes, before)
            return
        recovery = "" if self._copy is not None else fallback()  # the copy goes back, and says so itself
        msg = f"{DISAGREED} uv installed {', '.join(differ)}, not the planned versions.\n{recovery}".rstrip()
        raise HeinzelError(msg)

    def _constraint_wheel_hashes(self, core: Requirement, candidates: list[str], constraints: list[str]) -> list[str]:
        """Retain hash identities when uv's receipt-derived local constraints would erase them.

        Hashes strengthen only an existing source constraint. uv serializes these
        transient hash fragments back to the same original path entries, so no
        receipt constraint is added, replaced or silently removed.
        """
        parsed = [Requirement(item) for item in constraints]
        selected = {canonicalize_name(Requirement(item).name) for item in candidates if Requirement(item).url is None}
        local = {
            canonicalize_name(item.name)
            for item in parsed
            if item.url is not None and urlsplit(item.url).scheme == "file" and urlsplit(item.url).path.endswith(".whl")
        }
        preserved = self._installation.unchanged_wheel_sources(sorted(str(name) for name in selected & local), ())
        sources = {canonicalize_name(Requirement(item).name): Requirement(item) for item in preserved}
        source = urlsplit(core.url or "")
        if (
            source.scheme == "file"
            and not source.netloc
            and not source.query
            and re.fullmatch(r"sha256=[a-f0-9]{64}", source.fragment)
        ):
            sources[canonicalize_name(core.name)] = core
        result: list[str] = []
        for item in parsed:
            hashed = sources.get(canonicalize_name(item.name))
            if item.url is not None and hashed is not None:
                self._installation.validate_install_constraints([str(hashed)], (str(item),))
                item.url = hashed.url
            result.append(str(item))
        return result

    def _constraint_candidates(self, core: str, plugins: list[CorePin], before: dict[str, Installed]) -> list[str]:
        return [
            self._installation.core_requirement(core),
            *(
                self._spec(plugin, mode, core, before.get(self.plugin_name(plugin)))
                for plugin in plugins
                for mode in ("new", "keep")
            ),
        ]

    def _converge(  # noqa: PLR0913 - same credentials are used for the operation and recovery
        self,
        core: str,
        plugins: list[CorePin],
        before: dict[str, Installed],
        activity: str,
        *,
        environment: Mapping[str, str],
        may_drop: bool,
        constraints: Path | None = None,
        preferred: str | None = None,
        held: Held,
    ) -> tuple[dict[str, Mode] | None, dict[str, str], str, str | None]:
        """Install `core` and every plugin; each plugin that blocks it is stepped down until the install works.

        A plugin goes in from its spec asked again (`new`); one uv names in a failed install is tried at the version it
        has (`keep`), and with `may_drop` left out (`drop`) if that doesn't resolve either. If uv names no one, every
        plugin is tried as it is. Returns the mode of each plugin, why those stepped down did, and the last failure
        (the modes are None if nothing worked), and the preferred minimum if the resolver used it. Each attempt holds
        what `held` names exactly for hz and for each plugin it installs at its new version (`_update_agreed`). Before
        any plugin is taken out, `held` gives way: with the pins kept hz stays, and each plugin goes in new again.
        """
        names = [self.plugin_name(plugin) for plugin in plugins]
        untouchable = self.held_names(plugins)  # skipped or kept: never stepped down, never taken out
        modes: dict[str, Mode] = {name: "keep" if name in untouchable else "new" for name in names}
        reasons: dict[str, str] = {}
        output, blocking = "", list[str]()
        graph = self._requirers()
        with tempfile.TemporaryDirectory(prefix="heinzel-agreed-") as scratch:
            for _ in range(
                3 * len(plugins) + 3 + int(preferred is not None)
            ):  # new, keep, new again when hz stays, drop
                specs = [
                    self._spec(p, modes[n], core, before.get(n))
                    for p, n in zip(plugins, names, strict=True)
                    if modes[n] != "drop"
                ]
                limits = attempt_constraints(constraints, guards(held.exact, modes), Path(scratch))
                command = self._converge_command(core, specs, limits, preferred)
                try:
                    result = self._attempt(command, activity, environment)
                except HeinzelError as exc:
                    return None, reasons, str(exc), None
                if result.returncode == 0:
                    return modes, reasons, "", preferred
                output = result.stderr.strip() or result.stdout.strip()
                if not is_conflict(output):  # a network, credential or timeout failure is not the plugins' fault
                    return None, reasons, output, None
                blocking = [n for n in blocking_plugins(specs, output) if n in modes and modes[n] != "drop"]
                suspects = [n for n in blocking or _next_down(modes, may_drop=may_drop) if n not in untouchable]
                if preferred is not None or held.spares(suspects, modes, untouchable):
                    # Neither a preference for the newest release nor, with the pins kept, Latest costs a plugin.
                    preferred, reasons = None, {}
                    continue
                if not suspects:
                    break
                for name in suspects:
                    if modes[name] == "keep" and not may_drop:
                        return None, reasons, output, None
                    modes[name] = "keep" if modes[name] == "new" else "drop"
                    reasons[name] = uv_reason(output)
                _drop_dependents(modes, reasons, graph)
                if any(modes[n] == "drop" for n in untouchable):
                    break
        return None, reasons, self._with_held_back(untouchable, blocking, modes, output), None

    def _with_held_back(
        self, untouchable: Collection[str], blocking: list[str], modes: Mapping[str, Mode], output: str
    ) -> str:
        """`output` of a failed install, after why a skipped or kept plugin in its way stops it."""
        held = sorted(name for name in untouchable if name in blocking or modes[name] == "drop")
        return f"{self.held_back(held, None)}\n{output}" if held else output

    def _converge_command(
        self, core: str, specs: list[str], constraints: Path | None, preferred: str | None
    ) -> list[str]:
        command = self._installation.tool_install_command(core, specs, refresh=True)
        if preferred is not None:
            command.extend(["--upgrade-package", f"heinzel>={preferred}"])
        if constraints is not None:
            command.extend(["--constraints", str(constraints)])
        return command

    def _requirers(self) -> dict[str, set[str]]:
        """Which installed distributions require each one, read from the tool folder's metadata; never run."""
        paths = [str(path) for path in self._installation.prefix.glob("lib/python*/site-packages")]
        return required_by(importlib.metadata.distributions(path=paths)) if paths else {}


def _guards(exact: Mapping[str, str]) -> tuple[str, ...]:
    """Every guard an attempt may add for `exact`: hz, and each plugin at its new version."""
    return guards(exact, dict.fromkeys(exact, "new"))


def _next_down(modes: Mapping[str, Mode], *, may_drop: bool) -> list[str]:
    """Whom to step down when uv names no one: every plugin at its new version, else every one at the version it has."""
    newest = [name for name, mode in modes.items() if mode == "new"]
    return newest or ([name for name, mode in modes.items() if mode == "keep"] if may_drop else [])


def _drop_dependents(modes: dict[str, Mode], reasons: dict[str, str], graph: dict[str, set[str]]) -> None:
    """Take out with each dropped plugin every plugin that needs it: uv would put it back as their dependency.

    Leaving a dependent in would install the dropped plugin again, and the update would then refuse its own result.
    """
    for name in [name for name, mode in modes.items() if mode == "drop"]:
        for dependent in sorted(dependents(name, graph) & modes.keys()):
            if modes[dependent] != "drop":
                modes[dependent] = "drop"
                reasons[dependent] = f"{NEEDS}{name}, which was taken out: {reasons[name]}"

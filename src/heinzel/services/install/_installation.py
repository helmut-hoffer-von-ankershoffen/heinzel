"""How Heinzelmännchen is installed, and the uv commands that change the installation.

Heinzelmännchen is meant to be installed with `uv tool install`. uv records the tool's requirements — Heinzelmännchen
plus every
`--with <plugin>` — in `uv-receipt.toml`, and `uv tool upgrade` keeps them, whereas packages put into the tool
environment any other way are dropped on the next upgrade (ADR 0006). So adding a plugin means reinstalling the tool
with one more `--with`, and updating Heinzelmännchen means reinstalling it with the same `--with`s. Outside a uv tool
environment (a development checkout) packages are installed with `uv pip install` instead.
"""

import json
import os
import shlex
import subprocess
import sys
import tempfile
import tomllib
from collections.abc import Callable, Collection, Generator, Mapping, Sequence
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import field as _field
from pathlib import Path
from types import ModuleType as _ModuleType
from typing import TYPE_CHECKING, Any, cast

if TYPE_CHECKING:
    from heinzel.services.install._offline_remover import VerifiedUV

from packaging.requirements import InvalidRequirement, Requirement
from packaging.utils import canonicalize_name
from packaging.version import Version

from heinzel.services import _resident
from heinzel.services.core._environment import subprocess_environment
from heinzel.services.core._progress import Progress
from heinzel.services.install import (
    _installation_continuity,
    _installed_metadata,
    _receipt_pins,
    _startup_adoption,
    _tool_commands,
    _tool_links,
    _tool_python,
)
from heinzel.services.install import _receipt_policy as _policy
from heinzel.services.install._receipt_overrides import OVERRIDE_ERROR, without_verified_overrides
from heinzel.services.install._receipt_policy import ToolConstraintPolicy as _ToolConstraintPolicy
from heinzel.services.install._uv_locate import find_uv, missing_uv_message, with_search_path
from heinzel.spec._errors import HeinzelError

ToolConstraintPolicy = _ToolConstraintPolicy
published = _policy.published
validate_receipt_policy = _policy.validate_receipt_policy
field = _field  # Historical module export.
_TOOL_COMMAND_NAMES = (InvalidRequirement, missing_uv_message, shlex, tempfile, _tool_python)
"""Historical attributes only the moved tool commands read now; a patch set here is forwarded to them."""
_refuse_unresolved_links = _tool_links.refuse_unresolved_links
_validate_receipt_policy = _policy.validate_receipt_policy

# Receipt and pin parsing lives in services (K2a); these names stay this module's historical exports and patch
# points (`_CompatibilityModule` below forwards a patch to the leaf that reads it).
CORE_DISTRIBUTION = _receipt_pins.CORE_DISTRIBUTION
EDGE_WHEEL_PREFIX = _receipt_pins.EDGE_WHEEL_PREFIX
CorePin = _receipt_pins.CorePin
IndexPluginPin = _receipt_pins.IndexPluginPin
PinKind = _receipt_pins.PinKind
_COMMIT = _receipt_pins.COMMIT
_CONSTRAINT_ERROR = _receipt_pins.CONSTRAINT_ERROR
_RECEIPT_ERROR = _receipt_pins.RECEIPT_ERROR
_RELEASE_PARTS = _receipt_pins.RELEASE_PARTS
_RETAG_ERROR = _receipt_pins.RETAG_ERROR
_UNPIN_ERROR = _receipt_pins.UNPIN_ERROR
_constraint_mismatch = _receipt_pins.constraint_mismatch
_constraint_policy = _receipt_pins.constraint_policy
_constraints_from_receipt = _receipt_pins.constraints_from_receipt
_core_by_tag = _receipt_pins.core_by_tag
_core_requirement = _receipt_pins.core_requirement
_is_release_tag = _receipt_pins.is_release_tag
_released_view = _receipt_pins.released_view
_remove_transient_constraint = _receipt_pins.remove_transient_constraint
_requirements_from = _receipt_pins.requirements_from
_transient_entry = _receipt_pins.transient_entry
_transient_wheel_entry = _receipt_pins.transient_wheel_entry
_unpinned_index_requirement = _receipt_pins.unpinned_index_requirement
_without_added_options = _receipt_pins.without_added_options
pin_from_receipt = _receipt_pins.pin_from_receipt
requirement_from_receipt = _receipt_pins.requirement_from_receipt

# The uv tool commands live in `_tool_commands` (K2b); these names stay historical exports and patch points too.
RECEIPT_FILENAME = _tool_commands.RECEIPT_FILENAME
_MAX_RECEIPT_BYTES = _tool_commands.MAX_RECEIPT_BYTES
Runner = _tool_commands.Runner
COMMAND_TIMEOUT = _tool_commands.COMMAND_TIMEOUT
HZ_TIMEOUT = _tool_commands.HZ_TIMEOUT
_read_tool_receipt = _tool_commands.read_tool_receipt
_read_tool_receipt_bytes = _tool_commands.read_tool_receipt_bytes


def _exact_pin_of(entry: object, names: Collection[str]) -> bool:
    """Whether a receipt constraint entry is exactly `name==version` for one of `names`, and nothing else."""
    if not isinstance(entry, dict) or set(entry) != {"name", "specifier"}:
        return False
    name, specifier = entry.get("name"), entry.get("specifier")
    if not isinstance(name, str) or not isinstance(specifier, str):
        return False
    exact = specifier.startswith("==") and not specifier.startswith("===")
    return exact and "," not in specifier and "*" not in specifier and canonicalize_name(name) in names


def _run(command: Sequence[str], environment: Mapping[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    """Run a command; a timeout becomes exit code 124 (as with timeout(1)), so callers handle it like any failure."""
    env = with_search_path(subprocess_environment() | dict(environment or {}))
    try:
        return subprocess.run(  # noqa: S603 - trusted parts, no shell
            command, capture_output=True, text=True, check=False, timeout=COMMAND_TIMEOUT, env=env
        )
    except subprocess.TimeoutExpired:
        return subprocess.CompletedProcess(command, 124, "", f"{command[0]} timed out after {COMMAND_TIMEOUT}s")


def _run_exact(command: Sequence[str], environment: Mapping[str, str]) -> subprocess.CompletedProcess[str]:
    """Run an offline removal with exactly its selected environment, never merging ambient resolver policy."""
    try:
        return subprocess.run(  # noqa: S603 - verified private executable and a fixed offline command
            command, capture_output=True, text=True, check=False, timeout=COMMAND_TIMEOUT, env=dict(environment)
        )
    except subprocess.TimeoutExpired:
        return subprocess.CompletedProcess(command, 124, "", "Offline removal timed out; inspect its local outcome.")


class Installation(_tool_commands.ToolCommands):
    """The environment Heinzelmännchen runs in, and the commands that install into it. Injected by type."""

    def __init__(
        self,
        progress: Progress,
        prefix: Path | None = None,
        runner: Runner = _run,
        uv: str | None = None,
    ) -> None:
        """Create the installation; `progress` is injected, the rest is for tests.

        Args:
            progress: Shows that a command is running.
            prefix: Environment Heinzelmännchen runs in; defaults to `sys.prefix`.
            runner: Runs a command and returns the completed process.
            uv: Path to the uv executable; defaults to the one on `PATH` or in uv's standard install directories.
        """
        self._progress = progress
        running = Path(sys.prefix)
        # The running interpreter may have been reached through a home-directory alias.
        self.prefix = prefix or running.parent.resolve() / running.name
        self._runner = runner
        self._exact_runner: Runner = _run_exact
        self._uv = uv or find_uv()
        self._tool_scope: ContextVar[
            tuple[
                dict[str, str],
                tuple[tuple[int, int], ...],
                dict[str, tuple[int, int, str]],
                tuple[str, str, tuple[int, ...]],
            ]
            | None
        ] = ContextVar("installation_tool_scope", default=None)
        self._target_python: ContextVar[tuple[str, str, tuple[int, ...]] | None] = ContextVar(
            "installation_target_python", default=None
        )
        self._released: ContextVar[Mapping[str, object] | None] = ContextVar(
            "installation_released_constraints", default=None
        )

    @property
    def is_tool(self) -> bool:
        """Whether Heinzelmännchen runs from a `uv tool` environment."""
        return (self.prefix / RECEIPT_FILENAME).is_file()

    def requirements(self) -> list[str] | None:
        """Requirements of the uv tool environment, Heinzelmännchen first; None outside of one."""
        entries = self._receipt()
        return None if entries is None else [requirement_from_receipt(entry) for entry in entries]

    def _continuity_authority(self) -> tuple[dict[str, str], tuple[tuple[int, int], ...]]:
        target = self._tool_target()
        return target, self._target_directories(target)

    def startup_fingerprint(self) -> str:
        """Inspect the owned tool without executing installed code.

        Raises:
            HeinzelError: If the installation cannot be inspected safely.
        """
        return _installation_continuity.fingerprint(self.prefix, self._continuity_authority)

    def content_fingerprint(self) -> str:
        """The startup fingerprint without the tool folder's own identity, which a change of interpreter renews.

        Raises:
            HeinzelError: If the installation cannot be inspected safely.
        """
        return _installation_continuity.content_fingerprint(self.prefix, self._continuity_authority)

    def remove_tool_overrides(self, *, expected: str, overrides: Mapping[str, Path]) -> str:
        """Remove exactly the independently verified transient wheel overrides, without recording continuity.

        Raises:
            HeinzelError: If the receipt, overrides, or expected installation cannot be verified.
            OSError: If the receipt cannot be safely replaced and synchronized.
        """

        def transform() -> bytes:
            try:
                receipt = _read_tool_receipt_bytes(self.prefix)
            except ValueError as exc:
                raise HeinzelError(OVERRIDE_ERROR) from exc
            return without_verified_overrides(receipt, overrides)

        return _installation_continuity.replace_receipt(
            self.prefix, self._continuity_authority, expected, transform, fresh=True
        )

    def capture_tool_constraint_policy(self) -> ToolConstraintPolicy:
        """Capture validated receipt constraints before a trusted tool mutation, without those it is `releasing`.

        Raises:
            HeinzelError: If the installation or policy changes during inspection.
        """
        before = self.startup_fingerprint()
        try:
            data = _read_tool_receipt(self.prefix)
            released = {"constraints": (self._released.get() or {}).get("constraints")}
            result = _constraint_policy(_released_view(data, released))
        except (OSError, ValueError, TypeError, KeyError, tomllib.TOMLDecodeError) as exc:
            msg = f"{_CONSTRAINT_ERROR} (cannot capture existing constraint policy)"
            raise HeinzelError(msg) from exc
        if self.startup_fingerprint() != before:
            msg = f"{_CONSTRAINT_ERROR} (installation changed while capturing constraint policy)"
            raise HeinzelError(msg)
        return result

    def receipt(self) -> bytes:
        """The uv receipt as it is now, read without following a symlink.

        Raises:
            HeinzelError: If it can't be read safely.
        """
        try:
            return _read_tool_receipt_bytes(self.prefix)
        except ValueError as exc:
            raise HeinzelError(_RECEIPT_ERROR) from exc

    def restore_receipt_requirements(self, *, expected: str, original: bytes, names: Sequence[str]) -> str:
        """Put the receipt's requirements for `names` back as `original` had them, changing nothing else.

        Automatic updates hold a plugin from git at its installed commit while they install (ADR 0116); the receipt
        then follows the branch or tag it followed before.

        Raises:
            HeinzelError: If anything but those requirements would change.
            OSError: If the private receipt replacement cannot be synchronized.
        """

        def transform() -> bytes:
            try:
                receipt = _read_tool_receipt_bytes(self.prefix)
            except ValueError as exc:
                raise HeinzelError(_RECEIPT_ERROR) from exc
            return _requirements_from(receipt, original, names)

        return _installation_continuity.replace_receipt(self.prefix, self._continuity_authority, expected, transform)

    def receipt_entry(self, distribution: str) -> dict[str, Any] | None:
        """The plugin's requirement as the receipt has it; None if it names no such plugin."""
        wanted = canonicalize_name(distribution)
        entries = (self._receipt() or [])[1:]
        return next((dict(e) for e in entries if canonicalize_name(str(e["name"])) == wanted), None)

    def reinstall_package(self, requirement: str, environment: Mapping[str, str] | None = None) -> None:
        """Install one package of the tool again from `requirement`, without its dependencies; the rest stays.

        uv writes the package's install records itself. The receipt isn't touched (`replace_receipt_requirement`).

        Raises:
            HeinzelError: If uv fails.
        """
        name = canonicalize_name(Requirement(requirement).name)
        self._private_environment_lock()
        command = [self.uv, "pip", "install", "--no-deps", "--reinstall-package", name]
        command += ["--python", str(self.prefix / "bin" / "python"), requirement]
        self.run(command, f"uv couldn't reinstall {name}", f"Reinstalling {name}", environment)

    def _private_environment_lock(self) -> None:
        """Make the lock `uv pip` takes in the environment before it does, readable and writable by its owner only.

        uv would create it writable by everyone, which verification of the installation refuses; one it finds it
        leaves as it is, so this holds even when the install is interrupted.

        Raises:
            HeinzelError: If it can't be made.
        """
        try:
            descriptor = os.open(self.prefix / ".lock", os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW, 0o600)
            try:
                os.fchmod(descriptor, 0o600)
            finally:
                os.close(descriptor)
        except OSError as exc:
            msg = f"hz's installation folder can't be locked; nothing was changed ({exc})."
            raise HeinzelError(msg) from exc

    def replace_receipt_requirement(self, *, expected: str, entry: Mapping[str, object]) -> str:
        """Name another source for one plugin in the receipt, changing nothing else; the generation afterwards.

        Raises:
            HeinzelError: If the receipt or the expected installation cannot be verified.
            OSError: If the private receipt replacement cannot be synchronized.
        """

        def transform() -> bytes:
            try:
                receipt = _read_tool_receipt_bytes(self.prefix)
            except ValueError as exc:
                raise HeinzelError(_RECEIPT_ERROR) from exc
            return _receipt_pins.requirement_replaced(receipt, entry)

        return _installation_continuity.replace_receipt(self.prefix, self._continuity_authority, expected, transform)

    def index_plugin_pin(self, distribution: str) -> IndexPluginPin:
        """Observe one removable exact index pin in a verified tool without executing installed code.

        Raises:
            HeinzelError: If the receipt, current package identity or installation continuity is unavailable.
            OSError: If the selected tool's metadata cannot be read.
        """
        try:
            name = canonicalize_name(distribution, validate=True)
        except ValueError as exc:
            raise HeinzelError(_UNPIN_ERROR) from exc
        if name == CORE_DISTRIBUTION or not self.is_tool or not self.startup_state_matches():
            msg = "Unpin requires a verified installed Heinzel tool and a separate plugin."
            raise HeinzelError(msg)
        generation = self.startup_fingerprint()
        version, _ = _unpinned_index_requirement(self.receipt(), name)
        requirements = self.requirements()
        if requirements is None:
            raise HeinzelError(_UNPIN_ERROR)
        constraints = (*self.tool_constraints(), *self.preserved_tool_wheel_constraints(requirements))
        installed = self.verify_installed_requirements(requirements, constraints=constraints)
        actual = installed.get(name)
        if actual is None or Version(actual) != Version(version):
            raise HeinzelError(_UNPIN_ERROR)
        if self.startup_fingerprint() != generation or not self.startup_state_matches():
            msg = "The installation changed while observing the plugin pin; preview it again."
            raise HeinzelError(msg)
        return IndexPluginPin(name, actual, generation)

    def unpin_index_plugin(self, observed: IndexPluginPin) -> str:
        """Remove exactly the observed index pin through the existing receipt transaction, without reinstalling.

        Raises:
            HeinzelError: If the confirmed installed generation or receipt policy changed.
            OSError: If receipt replacement cannot be made durable; retain existing recovery evidence.
        """
        if self.index_plugin_pin(observed.distribution) != observed:
            msg = "The confirmed plugin pin changed; preview it again."
            raise HeinzelError(msg)
        return _installation_continuity.replace_receipt(
            self.prefix,
            self._continuity_authority,
            observed.generation,
            lambda: _unpinned_index_requirement(self.receipt(), observed.distribution)[1],
        )

    def name_core_by_tag(self, *, expected: str, commit: str, tag: str) -> str:
        """Name the core in the receipt by its release `tag` again after it was installed from that tag's `commit`.

        An automatic update installs the exact commit a tag named when it was announced (ADR 0116); the receipt goes
        on following release tags, so the next update moves on from `tag`.

        Raises:
            HeinzelError: If the receipt's core isn't from git at `commit`, or anything else would change.
            OSError: If the private receipt replacement cannot be synchronized.
        """

        def transform() -> bytes:
            try:
                receipt = _read_tool_receipt_bytes(self.prefix)
            except ValueError as exc:
                raise HeinzelError(_RETAG_ERROR) from exc
            return _core_by_tag(receipt, commit, tag)

        return _installation_continuity.replace_receipt(self.prefix, self._continuity_authority, expected, transform)

    def remove_transient_tool_constraint(
        self,
        *,
        expected: str,
        original: ToolConstraintPolicy,
        added: str | tuple[str, ...],
        options: Mapping[str, object] | None = None,
    ) -> str:
        """Remove version and verified wheel-source guards from the independently verified post-mutation generation.

        uv also records the resolver options a run was given (`[tool.options]`, such as `exclude-newer`); `options`
        names exactly those this mutation added, and they go too. Anything else in the receipt stays as it is.

        Raises:
            HeinzelError: If the receipt, policy or installation generation cannot be verified.
            OSError: If the private receipt replacement cannot be synchronized.
        """

        def transform() -> bytes:
            try:
                receipt = _read_tool_receipt_bytes(self.prefix)
            except ValueError as exc:
                msg = f"{_CONSTRAINT_ERROR} (cannot read post-mutation receipt)"
                raise HeinzelError(msg) from exc
            if options:
                receipt = _without_added_options(receipt, options)
            return _remove_transient_constraint(receipt, original, (added,) if isinstance(added, str) else added)

        return _installation_continuity.replace_receipt(self.prefix, self._continuity_authority, expected, transform)

    @staticmethod
    def added_constraint_entries(original: ToolConstraintPolicy, added: Sequence[str]) -> tuple[str, ...]:
        """The receipt entries the guards `added` will become, without those the receipt already had.

        A change records them before uv runs, so a later install can release exactly them if it is killed.

        Raises:
            HeinzelError: If a guard is not a supported exact-version or wheel requirement.
        """
        return tuple(entry for entry in map(_receipt_pins.transient_entry, added) if entry not in original.entries)

    @contextmanager
    def releasing(self, left: Mapping[str, object] | None) -> Generator[None]:
        """Install without what a stopped change added (`released_view`); the receipt changes only when uv succeeds.

        Yields:
            While `tool_constraints` leaves those entries out.
        """
        token = self._released.set(left)
        try:
            yield
        finally:
            self._released.reset(token)

    @contextmanager
    def replacing_pins(self, names: Collection[str]) -> Generator[None]:
        """Install without the receipt's exact version constraints of `names`: what a person asked to change.

        An earlier change can leave `name==old` in the receipt's constraints; adding the same plugin at a newer release
        then can't resolve. For this install the old pin is left out (`releasing`), so uv records the receipt without
        it once it succeeds; a failure restores the whole old policy (`recovering`). Other constraints stay as they
        are, and a range such as `name<2` is no exact pin and stays too.

        Yields:
            While `tool_constraints` and `capture_tool_constraint_policy` leave those pins out.

        Raises:
            HeinzelError: If the receipt's constraints can't be read.
        """
        wanted = {canonicalize_name(name) for name in names}
        if not wanted or not self.is_tool:
            yield
            return
        try:
            entries = _read_tool_receipt(self.prefix.resolve(strict=True))["tool"].get("constraints", [])
        except (OSError, ValueError, TypeError, KeyError, tomllib.TOMLDecodeError) as exc:
            msg = f"{_CONSTRAINT_ERROR} (cannot read the existing constraints)"
            raise HeinzelError(msg) from exc
        pins = [
            json.dumps(entry, sort_keys=True, separators=(",", ":"))
            for entry in entries
            if _exact_pin_of(entry, wanted)
        ]
        left: dict[str, object] = dict(self._released.get() or {})
        if pins:
            earlier = left.get("constraints")
            left["constraints"] = [*(cast("list[object]", earlier) if isinstance(earlier, list) else []), *pins]
        with self.releasing(left or None):
            yield

    @contextmanager
    def recovering(self) -> Generator[None]:
        """Read the whole constraint policy for a recovery: no constraint released, only options and overrides.

        Yields:
            While `tool_constraints` has every constraint; options would make it refuse the receipt.
        """
        left = self._released.get() or {}
        with self.releasing({key: left.get(key) for key in ("options", "overrides")}):
            yield

    def installed_versions(self, names: Sequence[str]) -> dict[str, str]:
        """The installed version of each named distribution, read without starting its interpreter.

        Raises:
            HeinzelError: If the metadata cannot be safely inspected.
        """
        return _installed_metadata.inspect_versions(self.prefix, names)

    def installed_core_version(self) -> str:
        """Inspect the currently installed core version without starting its interpreter.

        Raises:
            HeinzelError: If the selected core or its local metadata cannot be verified.
        """
        self._current_tool_target()
        before = self.startup_fingerprint()
        version = _installed_metadata.inspect_core_version(self.prefix)
        if self.startup_fingerprint() != before:
            msg = "The installed tool changed during version inspection; no code was started."
            raise HeinzelError(msg)
        return version

    def rollback_identity(self) -> str:
        """Capture exact owned inode identities and content for a proven-unchanged rollback.

        Raises:
            HeinzelError: If the installation cannot be inspected safely.
        """
        return _installation_continuity.fingerprint(self.prefix, self._continuity_authority, strict_identity=True)

    def verify_installed_requirements(
        self,
        requirements: list[str],
        *,
        expected_version: str | None = None,
        forbidden: tuple[str, ...] = (),
        constraints: tuple[str, ...] = (),
    ) -> dict[str, str]:
        """Inspect selected metadata under a stable local generation without starting the installed tool.

        Raises:
            HeinzelError: If the selected sources, versions or local generation cannot be established.
        """
        self._current_tool_target()
        before = self.startup_fingerprint()
        result = _installed_metadata.inspect_requirements(
            self.prefix, requirements, expected_version, forbidden=forbidden, constraints=constraints
        )
        if self.startup_fingerprint() != before:
            msg = "The installed tool changed during metadata inspection; no installed code was started."
            raise HeinzelError(msg)
        return result

    def unchanged_wheel_sources(self, requirements: Sequence[str], moving: Collection[str]) -> tuple[str, ...]:
        """The hash-bound wheel sources of every requirement that isn't moving, as transient constraints.

        One rule for each path that keeps installed packages while others move (the announced and the manual update,
        a plugin change): a standard-app wheel the receipt names as a bare index requirement is held to the verified
        wheel it was installed from, so uv keeps it and its metadata matches the selected source afterwards.

        Raises:
            HeinzelError: If metadata or the checkpoint changes during capture.
        """
        excluded = {canonicalize_name(name) for name in moving}
        unchanged = [item for item in requirements if canonicalize_name(Requirement(item).name) not in excluded]
        return self.preserved_tool_wheel_constraints(unchanged) if unchanged else ()

    def preserved_tool_wheel_constraints(self, requirements: list[str]) -> tuple[str, ...]:
        """Keep unchanged verified wheel provenance while a plugin mutation retains installed packages.

        A bare registry receipt may name a standard-app wheel installed through a verified transient override.
        Its existing hash-bound source is authoritative only while the complete startup checkpoint still matches.

        Raises:
            HeinzelError: If metadata or the checkpoint changes during capture.
        """
        if not self.startup_state_matches():
            return ()
        before = self.startup_fingerprint()
        result = _installed_metadata.preserved_wheel_constraints(self.prefix, requirements)
        if self.startup_fingerprint() != before or not self.startup_state_matches():
            msg = "The verified tool changed while preserving its wheel sources; no package change was started."
            raise HeinzelError(msg)
        return result

    def validate_install_constraints(self, requirements: list[str], constraints: tuple[str, ...]) -> None:
        """Validate captured requirement and constraint combinations without reading or executing the tool.

        Raises:
            HeinzelError: If selected requirements and constraints conflict or cannot be safely combined.
        """
        _installed_metadata.validate_constraint_policy(requirements, constraints)

    def record_startup_state(self, *, expected: str) -> None:
        """Record the exact fingerprint independently verified after an authorized installation change.

        Capture `expected` after the change and before independent source, version and runtime checks; those checks
        must all concern that same observed generation.

        Raises:
            HeinzelError: If inspection or confirmation after the write fails.
            OSError: If the private record cannot be written or synchronized.
        """
        _installation_continuity.record(self.prefix, self._continuity_authority, expected=expected)

    def prove_startup_state(
        self, trust: _startup_adoption.StartupTrust, *, expected: str, gate: Callable[[], str | None]
    ) -> dict[str, object]:
        """Prove the tool of fingerprint `expected` from its own metadata, without starting or writing anything.

        The proof of ADR 0108's adoption: only a caller that then records exactly `expected`, with a receipt, may
        use it. `gate` names a lifecycle gate that exists. See `_startup_adoption.proven` for what it refuses.

        Raises:
            HeinzelError: If the proof does not hold, can't be attempted now, or the tool can't be inspected.
            OSError: If a file can't be read.
            ValueError: If metadata can't be read safely.
        """
        return _startup_adoption.proven(
            self.prefix,
            self._continuity_authority,
            lambda: _read_tool_receipt(self.prefix),
            trust,
            expected=expected,
            gate=gate,
        )

    def startup_state_matches(self) -> bool:
        """Check existing continuity evidence, without creating or refreshing it."""
        return _installation_continuity.matches(self.prefix, self._continuity_authority)

    def clear_stale_startup_pending(self) -> bool:
        """Remove a continuity pending marker an unfinished change left, once the tool matches its record again.

        A put-back that restored the verified generation, or a change that failed before it changed anything, leaves
        the marker although nothing is uncertain any more; it would hold every later update and web restart. True if
        one was removed; a marker whose installation doesn't match the record stays.

        Raises:
            HeinzelError: If the marker is unsafe.
            OSError: If it can't be removed durably.
        """
        return _installation_continuity.clear_stale_pending(self.prefix, self._continuity_authority)

    def repaired_startup_state_matches(self) -> bool:
        """`startup_state_matches`, after removing a stale pending marker (`clear_stale_startup_pending`)."""
        try:
            self.clear_stale_startup_pending()
        except (OSError, HeinzelError):
            return False
        return self.startup_state_matches()

    def for_interrupted_update(self) -> "Installation":
        """Resolve parent aliases for snapshot recovery while retaining the tool directory itself."""
        prefix = self.prefix.parent.resolve() / self.prefix.name
        if prefix == self.prefix:
            return self
        return Installation(self._progress, prefix=prefix, runner=self._runner, uv=self._uv)

    def verify_tool_destination(self, store: Path, binary: Path) -> None:
        """Verify requested uv store and executable directory against this tool's receipt.

        Raises:
            HeinzelError: If the tool or requested destinations cannot be verified.
        """
        msg = "The requested uv store or executable directory does not match the verified tool."
        try:
            target = self._tool_target()
            if store.resolve(strict=True) != Path(target["UV_TOOL_DIR"]) or binary.resolve(strict=True) != Path(
                target["UV_TOOL_BIN_DIR"]
            ):
                raise HeinzelError(msg)
        except OSError as exc:
            raise HeinzelError(msg) from exc

    def tool_destination(self) -> tuple[Path, Path]:
        """Return the verified running tool's store and script directory, without querying uv.

        Raises:
            HeinzelError: If the running tool's receipt or physical authority cannot be verified.
            OSError: If a target cannot be inspected.
        """
        from heinzel.services.install._tool_uninstall import physical_directory  # noqa: PLC0415 - removal-only validation

        target = self._current_tool_target()
        store, binary = Path(target["UV_TOOL_DIR"]), Path(target["UV_TOOL_BIN_DIR"])
        for path in (self.prefix, store, binary):
            physical_directory(path)
        return store, binary

    def tool_entrypoints(self) -> tuple[Path, ...]:
        """Return only the currently verified receipt-owned script links.

        Raises:
            HeinzelError: If the installation or any named script cannot be verified.
        """
        target = self._current_tool_target()
        links = self._owned_tool_links(target)
        return tuple(Path(target["UV_TOOL_BIN_DIR"]) / name for name in links)

    def uninstall_offline(self, *, expected: str, executable: "VerifiedUV") -> None:
        """Remove only this continuity-verified tool through offline uv under the caller's quiescence fence.

        No refused or uncertain removal triggers a network restore. The caller retains its durable mutation gate.

        Raises:
            HeinzelError: If continuity, target, uv or the observed removal cannot be verified.
            OSError: If a selected path cannot be inspected.
        """
        from heinzel.services.install._tool_uninstall import physical_directory  # noqa: PLC0415 - removal only

        with self.tool_transaction():
            target = self._current_tool_target()
            prefix = self.prefix
            for path in (prefix, Path(target["UV_TOOL_DIR"]), Path(target["UV_TOOL_BIN_DIR"])):
                physical_directory(path)
            links = self._owned_tool_links(target)
            executable.verify()
            if not self.startup_state_matches() or self.startup_fingerprint() != expected:
                msg = "The Heinzel installation changed; nothing was uninstalled. Inspect its local installation."
                raise HeinzelError(msg)
            executable.verify()
            environment = {"PATH": "/usr/bin:/bin", "LANG": "C", "UV_NO_CACHE": "1", **target}
            command = [
                str(executable.path),
                "--offline",
                "--no-config",
                "--no-python-downloads",
                "tool",
                "uninstall",
                "heinzel",
            ]
            try:
                result = self._exact_runner(command, environment)
            except (OSError, subprocess.SubprocessError) as exc:
                msg = "Offline removal did not finish. Heinzel services remain stopped; inspect the local uv tool."
                raise HeinzelError(msg) from exc
            if (
                result.returncode
                or os.path.lexists(prefix)
                or any(os.path.lexists(Path(target["UV_TOOL_BIN_DIR"]) / name) for name in links)
            ):
                msg = (
                    "Offline removal could not be verified. Heinzel services remain stopped; inspect the local uv tool."
                )
                raise HeinzelError(msg)
            from heinzel.services.install._offline_remover import fsync_directory  # noqa: PLC0415 - durable removal result

            fsync_directory(Path(target["UV_TOOL_DIR"]))
            fsync_directory(Path(target["UV_TOOL_BIN_DIR"]))

    def tool_constraints(self) -> list[str]:
        """Read existing uv tool constraints as normalized requirements for a subsequent install.

        Raises:
            HeinzelError: If the receipt constraints cannot be preserved without guessing.
        """
        try:
            data = _read_tool_receipt(self.prefix.resolve(strict=True))
            result = _constraints_from_receipt(_released_view(data, self._released.get() or {}))
        except (OSError, ValueError, KeyError, TypeError, tomllib.TOMLDecodeError) as exc:
            msg = (
                "The tool's existing constraints cannot be safely preserved; the update was not started. "
                "Inspect the uv receipt and update the tool manually with its original resolver policy."
            )
            raise HeinzelError(msg) from exc
        else:
            return result

    def core_pin(self) -> CorePin | None:
        """Where the uv tool environment installs Heinzelmännchen from and what it is pinned to; None outside of one."""
        entries = self._receipt()
        return pin_from_receipt(entries[0]) if entries else None

    def plugin_pins(self) -> list[CorePin]:
        """What each plugin in the uv tool environment installs from, as the receipt has it; empty outside of one."""
        return [pin_from_receipt(entry) for entry in (self._receipt() or [])[1:]]

    def _receipt(self) -> list[dict[str, Any]] | None:
        if not self.is_tool:
            return None
        data = _read_tool_receipt(self.prefix.resolve(strict=True))
        return list(data["tool"]["requirements"])

    @staticmethod
    def core_requirement(source: str) -> str:
        """Normalize and validate the selected core source as a distribution requirement.

        Raises:
            HeinzelError: If the source does not identify the core distribution.
        """
        return _core_requirement(source)


_LEAVES = (_receipt_pins, _tool_commands)


def _shared(namespace: Mapping[str, object]) -> dict[str, list[tuple[_ModuleType, str]]]:
    found: dict[str, list[tuple[_ModuleType, str]]] = {}
    for name, value in namespace.items():
        for leaf in _LEAVES:
            for target in dict.fromkeys((name, name.removeprefix("_"))):
                if not name.startswith("__") and target in vars(leaf) and vars(leaf)[target] is value:
                    found.setdefault(name, []).append((leaf, target))
    return found


_PATCH_POINTS = _shared(dict(vars(sys.modules[__name__])))
"""Historical names this module shares with a leaf it was split into, and the leaf's name for each: a patch set here
reaches the code that reads it."""


class _CompatibilityModule(_ModuleType):
    """Keep historical patch points of the moved installer code synchronized, including deletion and restoration."""

    def __setattr__(self, name: str, value: object) -> None:
        for leaf, target in _PATCH_POINTS.get(name, ()):
            setattr(leaf, target, value)
        super().__setattr__(name, value)

    def __delattr__(self, name: str) -> None:
        super().__delattr__(name)
        for leaf, target in _PATCH_POINTS.get(name, ()):
            delattr(leaf, target)


sys.modules[__name__].__class__ = _CompatibilityModule

# The kernel path stays the home of Installation and its historical names (K2b): pickles, resident generations and
# patches all go through it.
_resident.publish(globals(), "heinzel.kernel.install._installation")

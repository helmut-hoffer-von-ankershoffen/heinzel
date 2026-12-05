"""Read-only assessment of the legacy 0.9.54 interrupted-update checkpoint gap."""

__lazy_modules__ = [
    "heinzel.modules.system.daemon._handover_files",
]

import fcntl
import hashlib
import json
import os
import re
import stat
from collections.abc import Callable, Generator
from contextlib import ExitStack, contextmanager
from pathlib import Path
from typing import TYPE_CHECKING, Never

from packaging.requirements import Requirement
from packaging.utils import canonicalize_name
from packaging.version import Version
from pydantic import JsonValue

from heinzel import HeinzelError
from heinzel.kernel import Installation, installation_mutation_paths
from heinzel.modules.system.daemon._abandoned_mutation import MUTATION, Evidence, host_boot, owner_ended, parse_marker
from heinzel.modules.system.daemon._handover_files import handover_absolute_path, safely_absent, verified_handover_file
from heinzel.modules.system.daemon._recovery_files import RecoveryFile, recovery_file

if TYPE_CHECKING:
    from heinzel.modules.system.daemon._service import DaemonService

_VERSION = "0.9.54"
_CHECKPOINT = re.compile(rb"[a-f0-9]{64}\n")
_PACKAGE = re.compile(r"heinzel(?:-[a-z0-9]+(?:-[a-z0-9]+)*)?")


def _refuse() -> Never:
    msg = "The legacy interrupted update cannot be verified."
    raise HeinzelError(msg)


def _host_evidence() -> Evidence:
    return Evidence(*host_boot())


def _optional_record(path: Path) -> RecoveryFile | None:
    return None if safely_absent(path) else recovery_file(path)


@contextmanager
def _observed_locks(paths: tuple[Path, ...]) -> Generator[None]:
    """Hold existing cooperating writers without creating files during an assessment."""
    absent: list[Path] = []
    with ExitStack() as stack:
        for path in paths:
            if safely_absent(path):
                absent.append(path)
                continue
            handle = stack.enter_context(verified_handover_file(path))
            info = os.fstat(handle.fileno())
            if (
                not stat.S_ISREG(info.st_mode)
                or info.st_uid != os.getuid()
                or info.st_mode & 0o022
                or info.st_nlink != 1
            ):
                _refuse()
            try:
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                _refuse()
        yield
        if any(not safely_absent(path) for path in absent):
            _refuse()


def _selected_packages(installation: Installation) -> list[JsonValue]:
    requirements = installation.requirements() or []
    pins = [installation.core_pin(), *installation.plugin_pins()]
    selections = [Requirement(item) for item in requirements]
    names = [canonicalize_name(item.name) for item in selections]
    if (
        not names
        or names[0] != "heinzel"
        or len(pins) != len(names)
        or len(set(names)) != len(names)
        or any(_PACKAGE.fullmatch(name) is None for name in names)
    ):
        _refuse()
    versions = installation.installed_versions(names)
    if versions.get("heinzel") != _VERSION or set(versions) != set(names):
        _refuse()
    result: list[JsonValue] = []
    for name, selected, pin in zip(names, selections, pins, strict=True):
        version = versions[name]
        if pin is None or Requirement(pin.requirement) != selected:
            _refuse()
        if selected.specifier and not selected.specifier.contains(Version(version)):
            _refuse()
        # Requirements may contain private or credential-bearing URLs. Report only the exact local version and kind.
        result.append({"name": name, "version": version, "source_kind": pin.kind})
    return result


class InterruptedUpdateRecovery:
    """Assess the exact selected installation and pending owner without trusting its checkpoint or executing it."""

    def __init__(self, service: "DaemonService", observe: Callable[[], Evidence] = _host_evidence) -> None:
        """Bind the existing daemon authority and a read-only host observation."""
        self.service = service
        self.observe = observe

    @staticmethod
    def _other_gates(installation: Installation, marker: RecoveryFile) -> RecoveryFile | None:
        daemon = marker.path.parent
        state = daemon.parent
        paths = (
            *installation_mutation_paths(installation.prefix, state),
            daemon / "handover-pending.json",
            state / "auto-update/before-update.partial",
            state / "auto-update/after-update",
        )
        if any(not safely_absent(path) for path in paths if path != marker.path):
            _refuse()
        previous = _optional_record(daemon / "handover-request.json")
        if previous is not None and previous.modified_ns >= marker.modified_ns:
            _refuse()
        return previous

    def _facts(self, installation: Installation, daemon: Path) -> dict[str, JsonValue]:
        marker = recovery_file(daemon / MUTATION)
        owner = parse_marker(marker.content)
        if owner is None:
            _refuse()
        evidence = self.observe()
        reason = owner_ended(owner, marker, evidence)
        if reason is None:
            _refuse()
        previous = self._other_gates(installation, marker)
        checkpoint = recovery_file(installation.prefix / ".heinzel-startup-state")
        generation = installation.startup_fingerprint()
        if _CHECKPOINT.fullmatch(checkpoint.content) is None or installation.startup_state_matches():
            _refuse()
        store, binary = installation.tool_destination()
        profile = self.service.recovery_profile
        data = handover_absolute_path(Path(profile["HZ_DATA_DIR"]))
        receipt_path = data / "standard-app.json"
        receipt = _optional_record(receipt_path)
        packages = _selected_packages(installation)
        if any(recovery_file(record.path) != record for record in (marker, checkpoint)):
            _refuse()
        if self._other_gates(installation, marker) != previous or _optional_record(receipt_path) != receipt:
            _refuse()
        if installation.startup_fingerprint() != generation or owner_ended(owner, marker, self.observe()) != reason:
            _refuse()
        return {
            "boot": evidence.current_boot,
            "checkpoint": checkpoint.facts(),
            "generation": generation,
            "marker": marker.facts(),
            "owner_exit": reason,
            "owner_pid": owner.pid,
            "packages": packages,
            "prefix": str(installation.prefix),
            "profile": dict(profile),
            "standard_receipt": receipt.facts() if receipt is not None else None,
            "previous_handover": previous.facts() if previous is not None else None,
            "tool_bin": str(binary),
            "tool_store": str(store),
        }

    def plan(self) -> dict[str, JsonValue]:
        """Read an exact dead-owner incident, unresolved checkpoint and selected package versions.

        Raises:
            HeinzelError: If the selected installation, marker or competing writer cannot be verified.
            OSError: If the recovery evidence cannot be read.
        """
        installation = self.service.recovery_installation
        if (
            installation is None
            or self.service.recovery_platform != "darwin"
            or self.service.recovery_uid() != os.getuid()
        ):
            _refuse()
        daemon = handover_absolute_path(self.service.state_dir)
        web = daemon.parent / "web"
        paths = (
            web / "auto-update-apply.lock",
            web / "auto-update.lock",
            daemon / "lifecycle.lock",
            daemon / "tick.lock",
        )
        with _observed_locks(paths), installation.tool_transaction():
            facts = self._facts(installation, daemon)
        digest = hashlib.sha256(json.dumps(facts, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
        return {"status": "assessment-only", "digest": digest, "facts": facts}

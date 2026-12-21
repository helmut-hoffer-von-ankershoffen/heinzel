"""Identify the Standard install that fenced an exact target and the process group that may still write it."""

__lazy_modules__ = [
    "heinzel.modules.system.daemon._abandoned_mutation",
    "heinzel.modules.system.daemon._recovery_files",
]

import json
import os
import re
from collections.abc import Callable
from pathlib import Path
from uuid import UUID

from heinzel import HeinzelError
from heinzel.kernel import Installation, installation_mutation_paths
from heinzel.modules.system.daemon._abandoned_mutation import Evidence, MutationOwner, owner_ended
from heinzel.modules.system.daemon._recovery_files import RecoveryFile, path_absent, recovery_file

STANDARD = "standard-install-pending.json"


def standard_record(  # noqa: PLR0913, PLR0917 - bind the exact target and its writer in one durable record
    directory: Path, prefix: Path, binary: Path, token: str, group: int, boot: str
) -> dict[str, str | int]:
    """Bind the writer to the directories uv keeps when it replaces the tool prefix."""
    data: dict[str, str | int] = {"token": token, "process_group": group, "boot": boot}
    for key, path in (("daemon", directory), ("store", prefix.parent), ("bin", binary)):
        info = path.stat()
        data[key] = str(path)
        data[f"{key}_identity"] = f"{info.st_dev}:{info.st_ino}"
    return data


def _group_exists(group: int) -> bool:
    try:
        os.killpg(group, 0)
    except ProcessLookupError:
        return False
    except OSError:
        pass
    return True


def interrupted_standard(
    directory: Path,
    installation: Installation,
    binary: Path,
    evidence: Evidence,
    handover_settled: Callable[[], bool],
) -> RecoveryFile | None:
    """Pick only an exact Standard marker whose whole writer group (including uv) can no longer run.

    A completed handover's request beside it is history (`handover_settled`); one the daemon still owes blocks.
    """
    path = directory / STANDARD
    try:
        marker = recovery_file(path)
        data = json.loads(marker.content)
        token, group, boot = data["token"], data["process_group"], data["boot"]
        if not (
            isinstance(token, str)
            and re.fullmatch(r"[a-f0-9]{64}", token)
            and type(group) is int
            and 0 < group < 2**31
            and isinstance(boot, str)
            and str(UUID(boot)) == boot
            and evidence.current_boot is not None
        ):
            return None
        if not standard_unchanged(marker, installation.prefix, binary):
            return None
        # A group can outlive its leader. Only an absent group, or an earlier boot, proves uv also ended.
        observed = Evidence(evidence.current_boot, evidence.boot_started_ns, _group_exists, lambda _: None)
        if not owner_ended(MutationOwner(token, group, boot), marker, observed):
            return None
        state = directory.parent
        gates = (
            *installation_mutation_paths(installation.prefix, state),
            directory / "handover-pending.json",
            state / "auto-update/before-update.partial",
            state / "auto-update/after-update",
        )
        clear = all(path_absent(gate) for gate in gates if gate != path)
        return marker if clear and handover_settled() else None
    except (OSError, KeyError, TypeError, ValueError, HeinzelError):
        return None


def standard_unchanged(marker: RecoveryFile, prefix: Path, binary: Path) -> bool:
    """The fence must still match its original private file and the exact physical target directories."""
    try:
        data = json.loads(marker.content)
        expected = standard_record(
            marker.path.parent, prefix, binary, data["token"], data["process_group"], data["boot"]
        )
        return (
            marker.content == (json.dumps(expected, indent=2) + "\n").encode() and recovery_file(marker.path) == marker
        )
    except (OSError, KeyError, TypeError, ValueError, HeinzelError):
        return False

"""Verified recovery of a daemon handover commit whose daemon provably went away before it committed.

A daemon tick that completes a handover writes `handover-pending.json` (the commit form: request, old and new unit
signature, version), then rewrites `install.json`, then removes the token. A check that fails in between (the request
is gone, the unit changed, the daemon was paused) returns and leaves the token. It is a lifecycle gate: every daemon
change and every automatic update then refuses as busy, and only a later tick of the same request could finish it.

A token is archived only while the caller holds the daemon lifecycle and tick locks (so no tick can be writing it), and
only with all of this evidence:

- it is the exact commit form `DaemonService._write_state` writes, nothing else (an install's or removal's `{"token"}`
  form is never touched: its unit files may be half replaced);
- no `handover-request.json` exists, so no later tick can complete it;
- `install.json` is older than the token, so the commit never wrote the marker: the installation is still the one
  before the handover, and the token describes a change that did not happen;
- no other installation gate or rollback copy exists;
- the service manager says the daemon job is not loaded (an inspection that fails proves nothing).

The token is not deleted: it is moved, with its exact bytes, to an archive beside it, after a receipt names the
evidence. Any doubt keeps it.
"""

import hashlib
import json
import logging
import os
import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, cast

from heinzel import HeinzelError
from heinzel.kernel import Installation, installation_mutation_paths
from heinzel.kernel._logging import log_event
from heinzel.modules.system.daemon._recovery_files import RecoveryFile, path_absent, recovery_file, rename_exclusive

if TYPE_CHECKING:
    from pydantic import JsonValue

logger = logging.getLogger(__name__)

HANDOVER = "handover-pending.json"
REQUEST = "handover-request.json"
INSTALL = "install.json"
_KEYS = frozenset({"request_id", "old_unit_signature", "new_unit_signature", "version"})
_REQUEST_ID = re.compile(r"[a-f0-9]{64}")
_MAX_TEXT = 512


def parse_commit_token(content: bytes) -> dict[str, str] | None:
    """Accept only the exact indented commit form a handover tick writes, else None."""
    try:
        parsed: object = json.loads(content)
    except ValueError:
        return None
    if not isinstance(parsed, dict) or content != (json.dumps(parsed, indent=2) + "\n").encode():
        return None
    value = cast("dict[str, object]", parsed)
    if frozenset(value) != _KEYS or not all(
        isinstance(item, str) and 0 < len(item) <= _MAX_TEXT for item in value.values()
    ):
        return None
    if _REQUEST_ID.fullmatch(cast("str", value["request_id"])) is None:
        return None
    return cast("dict[str, str]", value)


@dataclass(frozen=True, slots=True)
class AbandonedHandover:
    """A commit token that provably never committed, and the older install marker that proves it."""

    token: RecoveryFile
    install: RecoveryFile


def _other_gates_absent(state: Path, installation: Installation) -> bool:
    paths = (
        *installation_mutation_paths(installation.prefix, state),
        state / "auto-update/before-update.partial",
        state / "auto-update/after-update",
    )
    return all(path_absent(path) for path in paths)


def _unchanged(state: Path, installation: Installation, found: AbandonedHandover) -> bool:
    daemon = state / "daemon"
    return (
        path_absent(daemon / REQUEST)
        and _other_gates_absent(state, installation)
        and recovery_file(daemon / INSTALL) == found.install
        and recovery_file(daemon / HANDOVER) == found.token
    )


def find_abandoned_handover(
    state: Path, installation: Installation, not_loaded: Callable[[], bool]
) -> AbandonedHandover | None:
    """The commit token whose daemon is provably gone, or None when anything is unproven.

    `not_loaded` is asked last, only when the files already prove the token never committed.
    """
    daemon = state / "daemon"
    try:
        token = recovery_file(daemon / HANDOVER)
        if parse_commit_token(token.content) is None or not path_absent(daemon / REQUEST):
            return None
        if not _other_gates_absent(state, installation):
            return None
        install = recovery_file(daemon / INSTALL)
        if install.modified_ns >= token.modified_ns:
            return None
        found = AbandonedHandover(token, install)
        if not not_loaded() or not _unchanged(state, installation, found):
            return None
    except (OSError, HeinzelError):
        return None
    return found


def _archive_paths(daemon: Path, token: RecoveryFile) -> tuple[Path, Path]:
    digest = hashlib.sha256(token.content + json.dumps(list(token.identity)).encode()).hexdigest()
    stem = f"abandoned-handover-{digest}"
    return daemon / f"{stem}.json", daemon / f"{stem}.receipt.json"


def _write_receipt(receipt: Path, facts: "dict[str, JsonValue]", status: str) -> None:
    from heinzel.modules.system.daemon._runtime import write_private  # noqa: PLC0415 - shared private writer

    write_private(receipt, json.dumps(facts | {"status": status}, indent=2, sort_keys=True) + "\n")


def recover_abandoned_handover(
    state: Path, installation: Installation | None, not_loaded: Callable[[], bool], clock: Callable[[], datetime]
) -> Path | None:
    """Archive a handover commit token whose daemon is provably gone; None when it stays (or there is none).

    The caller must hold the daemon lifecycle lock and the tick lock. Returns the receipt.

    Raises:
        OSError: If the receipt or the exclusive archive move can't be written durably.
        HeinzelError: If the token, request, install marker or a gate changed immediately before the move.
    """
    daemon = state / "daemon"
    path = daemon / HANDOVER
    if installation is None or path_absent(path):
        return None
    found = find_abandoned_handover(state, installation, not_loaded)
    if found is None:
        return None
    archive, receipt = _archive_paths(daemon, found.token)
    if not path_absent(archive):
        return None
    facts: dict[str, JsonValue] = {
        "action": "archive-abandoned-handover",
        "recovered_at": clock().astimezone(UTC).isoformat(),
        "evidence": "daemon-not-loaded",
        "token": found.token.facts(),
        "token_form": "commit",
        "install_marker": found.install.facts(),
        "handover_request": "absent",
        "recovering_pid": os.getpid(),
        "prefix": str(installation.prefix),
        "archive": str(archive),
    }
    # The receipt exists before the move, so no archived token is ever without one; it says whether the move landed.
    _write_receipt(receipt, facts, "archiving")
    if not _unchanged(state, installation, found):
        msg = "The daemon's handover files changed before recovering the pending handover."
        raise HeinzelError(msg)
    rename_exclusive(path, archive, expected_source=found.token)
    _write_receipt(receipt, facts, "archived")
    log_event(logger, "daemon.handover.archived", level=logging.WARNING, receipt=receipt.name)
    return receipt

"""Verified recovery of a daemon `handover-pending.json` whose writer provably went away before it finished.

Two writers leave this token, both under the daemon lifecycle and tick locks:

- a daemon tick completing a handover writes the commit form (request, old and new unit signature, version), then
  rewrites `install.json`, then removes the token; a check that fails in between returns and leaves it;
- an install, restart or uninstall writes the writer form (`{"token"}`), replaces or removes the unit files and
  `install.json` (that last), loads or stops the job, and removes the token; a recovery it cannot verify (for example
  a load refused outside the desktop session) keeps it, and so does a writer that was killed.

Either is a lifecycle gate: every daemon change and every automatic update then refuses as busy, forever.

A token is archived only while the caller holds the daemon lifecycle and tick locks (so no writer runs now), and only
with all of this evidence:

- it is exactly one of the two forms, byte for byte;
- no `handover-request.json` waits for an answer (none exists, or its observation is there), so no later tick can
  complete a handover;
- for the commit form, `install.json` is older than the token and a record whose `handover_id` is not the token's
  request (a clock that stepped back can fake the order, so the content must say the same): the commit never wrote
  its marker, so the recorded installation is the one before;
- for the writer form, `install.json` is a record and the unit files on disk are exactly the ones it records (same
  executable, interval, mode and profile). Its age proves nothing: a refused install or restart puts the previous
  `install.json` back after the token. Whatever the writer replaced was put back, never changed, or written whole
  and consistent; an interrupted uninstall that stopped the job before removing anything is the same state;
- no other installation gate or rollback copy exists;
- the service manager says the daemon job is not loaded and the unit files belong to this profile (an inspection that
  fails proves nothing).

What remains is an installed daemon that is not loaded, which `hz system doctor fix` loads the ordinary way.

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
_WRITER = re.compile(rb'\{\n  "token": "[a-f0-9]{64}"\n\}\n')
COMMIT_FORM, WRITER_FORM = "commit", "writer"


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


def token_form(content: bytes) -> str | None:
    """Which writer's exact form `content` is: `commit`, `writer`, or None for anything else."""
    if parse_commit_token(content) is not None:
        return COMMIT_FORM
    return WRITER_FORM if _WRITER.fullmatch(content) else None


@dataclass(frozen=True, slots=True)
class AbandonedHandover:
    """A token that provably never finished, its form, and the older install marker that proves it."""

    token: RecoveryFile
    install: RecoveryFile
    form: str


def _other_gates_absent(state: Path, installation: Installation) -> bool:
    paths = (
        *installation_mutation_paths(installation.prefix, state),
        state / "auto-update/before-update.partial",
        state / "auto-update/after-update",
    )
    return all(path_absent(path) for path in paths)


def _request_settled(daemon: Path) -> bool:
    from heinzel.modules.system.daemon._handover_answer import handover_answered  # noqa: PLC0415 - recovery only

    return path_absent(daemon / REQUEST) or handover_answered(daemon)


def _unchanged(state: Path, installation: Installation, found: AbandonedHandover) -> bool:
    daemon = state / "daemon"
    return (
        _request_settled(daemon)
        and _other_gates_absent(state, installation)
        and recovery_file(daemon / INSTALL) == found.install
        and recovery_file(daemon / HANDOVER) == found.token
    )


def _record_proves(form: str, token: RecoveryFile, install: RecoveryFile) -> bool:
    """Whether `install.json`'s content says the writer of a `form` token never wrote it; any doubt is False."""
    try:
        recorded: object = json.loads(install.content)
    except ValueError:
        return False
    if not isinstance(recorded, dict):
        return False
    if form == WRITER_FORM:
        return True  # its content proof is the unit files that match this record (`units_match`)
    commit = parse_commit_token(token.content)
    handover_id = cast("dict[str, object]", recorded).get("handover_id")
    return commit is not None and handover_id != commit["request_id"]


def find_abandoned_handover(
    state: Path, installation: Installation, not_loaded: Callable[[], bool], units_match: Callable[[], bool]
) -> AbandonedHandover | None:
    """The token whose writer is provably gone, or None when anything is unproven.

    `units_match` (writer form only) and then `not_loaded` are asked last, only when the files already prove the
    writer never finished.
    """
    daemon = state / "daemon"
    try:
        token = recovery_file(daemon / HANDOVER)
        form = token_form(token.content)
        if form is None or not _request_settled(daemon) or not _other_gates_absent(state, installation):
            return None
        install = recovery_file(daemon / INSTALL)
        older = install.modified_ns < token.modified_ns
        if (form == COMMIT_FORM and not older) or not _record_proves(form, token, install):
            return None
        found = AbandonedHandover(token, install, form)
        if (
            (form == WRITER_FORM and not units_match())
            or not not_loaded()
            or not _unchanged(state, installation, found)
        ):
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
    state: Path,
    installation: Installation | None,
    not_loaded: Callable[[], bool],
    units_match: Callable[[], bool],
    clock: Callable[[], datetime],
) -> Path | None:
    """Archive a handover token whose writer is provably gone; None when it stays (or there is none).

    The caller must hold the daemon lifecycle lock and the tick lock. Returns the receipt.

    Raises:
        OSError: If the receipt or the exclusive archive move can't be written durably.
        HeinzelError: If the token, request, install marker or a gate changed immediately before the move.
    """
    daemon = state / "daemon"
    path = daemon / HANDOVER
    if installation is None or path_absent(path):
        return None
    found = find_abandoned_handover(state, installation, not_loaded, units_match)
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
        "token_form": found.form,
        "install_marker": found.install.facts(),
        "handover_request": "absent" if path_absent(daemon / REQUEST) else "answered",
        "recovering_pid": os.getpid(),
        "prefix": str(installation.prefix),
        "archive": str(archive),
    }
    # The receipt exists before the move, so no archived token is ever without one; it says whether the move landed.
    _write_receipt(receipt, facts, "archiving")
    if found.form == WRITER_FORM:
        facts["unit_files"] = "match-install-record"
    if not _unchanged(state, installation, found):
        msg = "The daemon's handover files changed before recovering the pending handover."
        raise HeinzelError(msg)
    rename_exclusive(path, archive, expected_source=found.token)
    _write_receipt(receipt, facts, "archived")
    log_event(logger, "daemon.handover.archived", level=logging.WARNING, receipt=receipt.name)
    return receipt

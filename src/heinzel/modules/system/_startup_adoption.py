"""Record the installed tool's startup state again when it is proven, and only then (ADR 0108).

A tool that differs from its record blocks every automatic update. Before the updater prepares one, and as the
automatic step of `hz system doctor fix`, this checks whether the tool is provably one a uv install of known sources
leaves (`heinzel.services.install._startup_adoption`). If so it records the tool again, and says so in a receipt
beside the daemon's state (`daemon/adopted-startup-state-<fingerprint>.json`: what was proven, the old record, the
time). Otherwise the old record stays and a person repairs it with `hz system doctor fix`.

It never runs while a lifecycle gate exists, and it walks one tool state once: a refused state leaves
`daemon/startup-state-attempt-<fingerprint>.json` with the reason, and is not walked again. A proof that could not
be attempted (another writer, no release server) leaves nothing and is tried again next time.
"""

import json
import logging
import os
import stat
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import cast

from heinzel import HeinzelError
from heinzel.kernel import Installation, installation_mutation_paths
from heinzel.kernel._logging import log_event
from heinzel.kernel._private_control import private_write
from heinzel.services.install._startup_adoption import AdoptionDeferredError, StartupTrust
from heinzel.services.install._trusted_profile import local_profile, published_core_digest

logger = logging.getLogger(__name__)

FIX = "hz system doctor fix"
RECORD = ".heinzel-startup-state"
PROFILE = "standard-app.json"
HISTORY = "plugins.jsonl"
ARTIFACTS = "app-artifacts"
_MAX_HISTORY = 16 * 1024 * 1024


@dataclass(frozen=True, slots=True)
class Adoption:
    """Whether the tool was recorded again, and why not; `receipt` names what was proven."""

    adopted: bool
    reason: str = ""
    receipt: Path | None = None


def receipt_path(state: Path, fingerprint: str) -> Path:
    """The receipt of the adoption of the tool state `fingerprint`."""
    return state / "daemon" / f"adopted-startup-state-{fingerprint}.json"


def attempt_path(state: Path, fingerprint: str) -> Path:
    """The note that the tool state `fingerprint` was walked and not adopted."""
    return state / "daemon" / f"startup-state-attempt-{fingerprint}.json"


def gates(installation: Installation, state: Path) -> tuple[Path, ...]:
    """Every lifecycle gate, rollback copy and unfinished marker; adoption needs all of them absent."""
    daemon = state / "daemon"
    return (
        *installation_mutation_paths(installation.prefix, state),
        daemon / "handover-pending.json",
        state / "auto-update/before-update.partial",
        state / "auto-update/after-update",
    )


def _present(paths: tuple[Path, ...]) -> Path | None:
    for path in paths:
        try:
            path.lstat()
        except FileNotFoundError:
            continue
        except OSError:
            return path
        return path
    return None


def _history(path: Path) -> dict[str, str]:
    """The requirement of each plugin the history says was added and not removed since."""
    recorded: dict[str, str] = {}
    try:
        if path.stat().st_size > _MAX_HISTORY:
            return {}
        lines = path.read_text(encoding="utf-8").splitlines()
    except (OSError, ValueError):
        return {}
    for line in lines:
        try:
            event: object = json.loads(line)
        except ValueError:
            continue
        fields = cast("dict[str, object]", event) if isinstance(event, dict) else {}
        name, action, requirement = fields.get("distribution"), fields.get("action"), fields.get("requirement")
        if not isinstance(name, str):
            continue
        if action == "add" and isinstance(requirement, str):
            recorded[name] = requirement
        elif action in {"add", "develop", "remove"}:
            recorded.pop(name, None)
    return recorded


def trust(data: Path, published: Callable[[str], str | None] = published_core_digest) -> StartupTrust:
    """What this installation already trusts: its standard-app profile, the published one, the plugin history."""
    profile = local_profile(data / PROFILE)

    def core_digests(version: str) -> set[str]:
        local = profile.get("heinzel")
        if local is not None and local[0] == version:
            return {local[1]}
        digest = published(version)
        return {digest} if digest else set()

    return StartupTrust(
        core_digests=core_digests, artifacts=data / ARTIFACTS, profile=profile, history=_history(data / HISTORY)
    )


def _old_record(prefix: Path) -> str | None:
    try:
        return (prefix / RECORD).read_bytes()[:128].decode("ascii", "replace").strip()
    except OSError:
        return None


def _write(path: Path, facts: dict[str, object], status: str) -> None:
    private_write(path, json.dumps(facts | {"status": status}, indent=2, sort_keys=True) + "\n")


def adopt(
    installation: Installation,
    state: Path,
    data: Path,
    *,
    published: Callable[[str], str | None] = published_core_digest,
    now: Callable[[], datetime] = lambda: datetime.now(UTC),
) -> Adoption:
    """Record the tool's startup state again if, and only if, the whole proof holds; never raises for a refusal.

    The caller holds the update or repair it runs in; this is never called from a web request.
    """
    try:
        return _adopt(installation, state, data, published, now)
    except (HeinzelError, OSError, ValueError) as exc:
        return _refused(f"the tool could not be checked ({exc})")


def _refused(reason: str) -> Adoption:
    log_event(logger, "install.startup.adoption_refused", level=logging.WARNING, reason=reason)
    return Adoption(adopted=False, reason=f"{reason}. Run `{FIX}`.")


def _blocked(installation: Installation, state: Path) -> Adoption | None:
    """Why no proof is attempted at all: no tool, a gate, or nothing to adopt; None when one may be."""
    if not installation.is_tool or not callable(getattr(installation, "prove_startup_state", None)):
        return _refused("hz does not run from a uv tool of this release")
    gate = _present(gates(installation, state))
    if gate is not None:
        return _refused(f"an installation change is unfinished ({gate.name})")
    if installation.startup_state_matches():
        return Adoption(adopted=False, reason="The tool matches its verified record.")
    try:
        recorded = stat.S_ISREG((installation.prefix / RECORD).lstat().st_mode)
    except FileNotFoundError:
        recorded = False
    if not recorded:  # a record is only ever recorded again: a tool hz never verified is not enrolled by proof
        return _refused("hz never recorded this tool")
    return None


def _record(installation: Installation, fingerprint: str) -> str | None:
    """Record exactly `fingerprint`; why that did not land, or None when the tool matches its record now."""
    try:
        installation.record_startup_state(expected=fingerprint)
        if installation.startup_state_matches():
            return None
    except (HeinzelError, OSError) as exc:
        return str(exc)
    return "the record did not match after it was written"


def _adopt(
    installation: Installation,
    state: Path,
    data: Path,
    published: Callable[[str], str | None],
    now: Callable[[], datetime],
) -> Adoption:
    blocked = _blocked(installation, state)
    if blocked is not None:
        return blocked
    fingerprint = installation.startup_fingerprint()
    attempt, receipt = attempt_path(state, fingerprint), receipt_path(state, fingerprint)
    if os.path.lexists(attempt):
        return _refused("this state of the tool was checked before and is not proven")
    facts: dict[str, object] = {
        "fingerprint": fingerprint,
        "previous_record": _old_record(installation.prefix),
        "prefix": str(installation.prefix),
        "at": now().isoformat(),
    }
    _write(attempt, facts, "walking")
    try:
        proven = installation.prove_startup_state(trust(data, published), expected=fingerprint)
    except AdoptionDeferredError as exc:
        attempt.unlink()
        return _refused(f"the tool could not be checked now ({exc})")
    except (HeinzelError, OSError, ValueError) as exc:
        _write(attempt, facts | {"reason": str(exc)}, "refused")
        return _refused(f"the tool is not proven ({exc})")
    facts |= {"proven": proven}
    # The receipt exists before the record, so no adopted record is ever without one; it says whether it landed.
    _write(receipt, facts, "proven")
    failure = _record(installation, fingerprint)
    if failure is not None:
        _write(receipt, facts | {"reason": failure}, "not-recorded")
        _write(attempt, facts | {"reason": failure}, "refused")
        return _refused(f"the proven tool could not be recorded ({failure})")
    _write(receipt, facts, "adopted")
    attempt.unlink()
    log_event(logger, "install.startup.adopted", level=logging.WARNING, fingerprint=fingerprint, receipt=receipt.name)
    return Adoption(adopted=True, receipt=receipt)

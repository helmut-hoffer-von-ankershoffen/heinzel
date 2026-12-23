"""One lock-held daemon mutation and the held plan of an owned daemon's removal."""

__lazy_modules__ = ["heinzel.modules.system.daemon._runtime"]

import hmac
import json
import re
from collections.abc import Callable, Mapping
from contextlib import suppress
from dataclasses import dataclass, field
from pathlib import Path
from typing import cast

from heinzel import HeinzelError
from heinzel.kernel import DaemonHandoverPlan, DaemonHandoverRequest
from heinzel.kernel.install._offline_uv import fsync_directory
from heinzel.kernel.install._tool_uninstall import OwnedFile
from heinzel.modules.system.daemon._runtime import write_private

CONSTRAINTS = "mutation-constraints.json"
"""Beside the pending marker: what its change adds to the uv receipt for the time uv runs, bound to its token."""


def added_by(daemon: Path, token: str) -> dict[str, object]:
    """What the change holding `token` recorded adding to the receipt; empty without a readable record of its own."""
    try:
        record = json.loads((daemon / CONSTRAINTS).read_text(encoding="utf-8"))
        if record["token"] != token:
            return {}
        entries, options = record["constraints"], record["options"]
    except (OSError, ValueError, KeyError, TypeError):
        return {}
    if not isinstance(entries, list) or not isinstance(options, dict):
        return {}
    return {"constraints": cast("list[object]", entries), "options": cast("dict[str, object]", options)}


@dataclass(frozen=True, slots=True)
class MutationHandover:
    """Bind one handover request to this mutation and its verified installation generation."""

    token: str
    generation: str

    def binding(self, request: dict[str, str | int]) -> str:
        """Bind every request field, including its identity and manager ordering evidence."""
        envelope = json.dumps(request).encode()
        message = b"heinzel-mutation-handover-v1\0" + self.generation.encode("ascii") + b"\0" + envelope
        return hmac.digest(bytes.fromhex(self.token), message, "sha256").hex()

    def matches(self, raw: bytes) -> bool:
        """Check the exact writer's format and binding for a request captured from disk."""
        try:
            parsed = json.loads(raw)
            if not isinstance(parsed, dict):
                return False
            values = cast("dict[str, object]", parsed)
            if not all(type(value) in (str, int) for value in values.values()):
                return False
            request = cast("dict[str, str | int]", values)
            if raw != (json.dumps(request, indent=2) + "\n").encode():
                return False
            binding = request.pop("mutation_binding", None)
            request_id = request.get("request_id")
            return (
                isinstance(request_id, str)
                and re.fullmatch(r"[a-f0-9]{64}", request_id) is not None
                and isinstance(binding, str)
                and re.fullmatch(r"[a-f0-9]{64}", binding) is not None
                and hmac.compare_digest(binding, self.binding(request))
            )
        except (ValueError, RecursionError):
            return False


@dataclass(frozen=True, slots=True)
class MutationAuthority:
    pending_path: Path
    token_matches: Callable[[str], bool]
    capture: Callable[[], DaemonHandoverPlan]
    request: Callable[[DaemonHandoverPlan, MutationHandover | None], DaemonHandoverRequest]
    fingerprint: Callable[[], str | None] | None
    checkpoint: Callable[[], bool]
    had_checkpoint: bool
    original_fingerprint: str
    original_identity: str
    rollback_identity: Callable[[], str]


class MutationScope:
    """One lock-held mutation; only trusted host callers can supply checkpoint evidence."""

    def __init__(self, token: str, authority: MutationAuthority) -> None:
        self.token = token
        self.authority = authority
        self.active = True
        self.plan: DaemonHandoverPlan | None = None
        self.expected: str | None = None
        self.requested = False
        self.aborted = False

    @property
    def checkpoint_matched(self) -> bool:
        self._require_active()
        return self.authority.had_checkpoint

    def _require_active(self) -> None:
        if not self.active or not self.authority.token_matches(self.token):
            msg = "The daemon mutation scope is unavailable or its pending token changed."
            raise HeinzelError(msg)

    def capture(self) -> DaemonHandoverPlan:
        """Observe the daemon before anything changes; a refusal here takes the pending marker back.

        Raises:
            HeinzelError: If the daemon cannot be observed, for example outside the desktop session.
        """
        self._require_active()
        if self.plan is not None:
            msg = "The daemon mutation state was already captured."
            raise HeinzelError(msg)
        try:
            self.plan = self.authority.capture()
        except BaseException:
            # The refusal stays the message; a tool that cannot be proven unchanged keeps its marker.
            with suppress(HeinzelError, OSError):
                self._close_unchanged()
            raise
        return self.plan

    def record_added(self, constraints: tuple[str, ...], options: Mapping[str, object]) -> None:
        """Durably note, before uv runs, what this change adds to the receipt; several runs add up."""
        self._require_active()
        daemon = self.authority.pending_path.parent
        known = added_by(daemon, self.token)
        entries = dict.fromkeys((*cast("list[str]", known.get("constraints", [])), *constraints))
        record = {
            "token": self.token,
            "constraints": list(entries),
            "options": cast("dict[str, object]", known.get("options", {})) | dict(options),
        }
        write_private(daemon / CONSTRAINTS, json.dumps(record, indent=2) + "\n")

    def _close_marker(self) -> None:
        self.authority.pending_path.unlink()
        (self.authority.pending_path.parent / CONSTRAINTS).unlink(missing_ok=True)
        fsync_directory(self.authority.pending_path.parent)

    def verified_complete(self, expected: str) -> None:
        self._require_active()
        if self.plan is None or self.expected is not None or not re.fullmatch(r"[a-f0-9]{64}", expected):
            msg = "The verified daemon mutation generation is invalid or already recorded."
            raise HeinzelError(msg)
        self._verify(expected)
        self.expected = expected

    def _verify(self, expected: str) -> None:
        fingerprint = self.authority.fingerprint
        if (
            fingerprint is None
            or fingerprint() != expected
            or self.authority.checkpoint() is not self.authority.had_checkpoint
            or fingerprint() != expected
        ):
            msg = "The installation generation or its durable checkpoint could not be verified."
            raise HeinzelError(msg)
        self._require_active()

    def abort_unchanged(self) -> None:
        self._require_active()
        if self.plan is None or self.expected is not None or self.requested:
            msg = "The mutation cannot be aborted after verification or handover."
            raise HeinzelError(msg)
        self._close_unchanged()

    def _close_unchanged(self) -> None:
        self._verify(self.authority.original_fingerprint)
        if self.authority.rollback_identity() != self.authority.original_identity:
            msg = "The installation identity changed; explicit recovery is required."
            raise HeinzelError(msg)
        self._require_active()
        self._close_marker()
        self.aborted = True
        self.active = False

    def request(self, plan: DaemonHandoverPlan) -> DaemonHandoverRequest:
        self._require_active()
        if self.expected is None or self.plan is not plan or self.requested or self.aborted:
            msg = "The daemon handover does not match this verified mutation."
            raise HeinzelError(msg)
        self._verify(self.expected)
        binding = MutationHandover(self.token, self.expected) if self.authority.had_checkpoint else None
        result = self.authority.request(plan, binding)
        if plan.active and not result.requested:
            msg = "The captured active daemon could not be handed over; mutation recovery is required."
            raise HeinzelError(msg)
        self.requested = True
        return result

    def finish_without_handover(self) -> None:
        self._require_active()
        if self.expected is None or self.requested or self.aborted:
            msg = "The mutation was not verified, or it was already handed over."
            raise HeinzelError(msg)
        self._verify(self.expected)
        self._close_marker()
        self.aborted = True  # nothing is left to commit; the daemon keeps running what it loaded

    def finish_unproven(self, plan: DaemonHandoverPlan, *, restart: bool) -> DaemonHandoverRequest:
        """Close a mutation whose new files are in place and start, but could not be compared.

        Left open it would hold every service on code whose files are gone. The checkpoint is not renewed: it doesn't
        match the tool, so nothing takes it for proven until a later proof. The daemon is asked to restart as after any
        other change, only without a generation it could be bound to.

        Raises:
            HeinzelError: If this is not the open mutation, or it was closed already.
        """
        self._require_active()
        if self.plan is not plan or self.requested or self.aborted:
            msg = "The daemon handover does not match this mutation."
            raise HeinzelError(msg)
        asked = DaemonHandoverRequest(requested=False, reason="It was left as it is")
        if restart:
            try:
                asked = self.authority.request(plan, None)
            except (HeinzelError, OSError) as exc:
                asked = DaemonHandoverRequest(requested=False, reason=str(exc))
        self._close_marker()
        self.aborted = True  # nothing is left to commit
        return asked

    def commit(self) -> None:
        if self.aborted:
            return
        self._require_active()
        if self.expected is None or not self.requested:
            msg = "The mutation was not verified and handed over; explicit recovery is required."
            raise HeinzelError(msg)
        self._verify(self.expected)
        self._close_marker()


@dataclass(frozen=True)
class DaemonRemoval:
    """One held owned daemon plan; its durable coordinator controls stop and final cleanup."""

    files: tuple[OwnedFile, ...]
    stop: Callable[[str], None]
    finish: Callable[[], None]
    manager_units: dict[str, dict[str, object]]
    archives: dict[Path, Path] = field(default_factory=dict[Path, Path])
    """Captured files that final cleanup, also an SDK-free recovery, moves here instead of deleting them."""

"""The host's own check of the selected Claude Code executable before and during a chat turn (ADR 0050)."""

from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from heinzel.modules.heinzel._claude_subscription_model import SubscriptionAdmission


class ClaudeVerifier:
    """Continuity of the user's selected executable and documented no-native-tool invocation, not code attestation."""

    def __init__(self, check: Callable[[], bool], path: Path, digest: str, policy: "SubscriptionAdmission") -> None:
        self._check, self._path, self._digest, self._policy = check, path, digest, policy
        self._release: str | None = None

    def verify(
        self, executable: Path, digest: str, version: str, flags: tuple[str, ...], policy: "SubscriptionAdmission"
    ) -> bool:
        from heinzel.kernel._claude_code import command_flags  # noqa: PLC0415 - model runtime only during an admitted turn
        from heinzel.modules.heinzel._claude_pieces import pieces_flags  # noqa: PLC0415 - as above
        from heinzel.modules.heinzel._claude_subscription_model import (  # noqa: PLC0415 - model runtime only during an admitted turn
            VERSION,
            valid_version,
        )

        # Before launch the bridge names the contract; the observed release must stay the same for the whole turn
        # (the digest is bound too).
        if version != VERSION:
            if not valid_version(version) or self._release not in {None, version}:
                return False
            self._release = version
        return (
            self._check()
            and executable == self._path
            and digest == self._digest
            and flags in {command_flags(policy.model, policy.effort), pieces_flags(policy.model, policy.effort)}
            and policy == self._policy
        )

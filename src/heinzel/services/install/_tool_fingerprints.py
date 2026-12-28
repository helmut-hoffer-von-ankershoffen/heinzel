"""The fingerprints of an owned tool that an `Installation` reads without executing it (ADR 0108)."""

from pathlib import Path

from heinzel.services.install import _continuity_restart, _installation_continuity
from heinzel.spec._errors import HeinzelError


class ToolFingerprints:
    """`content_fingerprint`, and it together with `startup_fingerprint` from the same reads."""

    prefix: Path

    def _continuity_authority(self) -> object:
        """The tool's authority; supplied by `Installation`."""
        raise NotImplementedError

    def content_fingerprint(self) -> str:
        """The startup fingerprint without the tool folder's own identity, which a change of interpreter renews.

        Raises:
            HeinzelError: If the installation cannot be inspected safely.
        """
        return _installation_continuity.content_fingerprint(self.prefix, self._continuity_authority)

    def startup_and_content_fingerprints(self) -> tuple[str, str]:
        """`startup_fingerprint` and `content_fingerprint`, read together: each file once per read, not twice.

        Raises:
            HeinzelError: If the installation cannot be inspected safely.
        """
        return _installation_continuity.fingerprints(self.prefix, self._continuity_authority)

    def startup_state_restarted(self, *, expected: str) -> bool | None:
        """Whether the record is of the tool, now `expected`, before a restart that gave its disk another number.

        None when nobody can say now.

        Raises:
            HeinzelError: If the installation cannot be inspected safely.
        """
        return _continuity_restart.restarted(self.prefix, self._continuity_authority, expected=expected)

    def _unchanged_since_restart(self) -> bool:
        """Whether only a restart set the tool apart from its record; False when nobody can say."""
        try:
            found = _installation_continuity.fingerprint(self.prefix, self._continuity_authority)
            return self.startup_state_restarted(expected=found) is True
        except HeinzelError:
            return False

    def drop_startup_pending(self) -> None:
        """Remove the pending marker of a change that is over, though its new state could not be recorded.

        Raises:
            OSError: If it can't be removed durably.
        """
        _installation_continuity.drop_pending(self.prefix)

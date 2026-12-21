"""The fingerprints of an owned tool that an `Installation` reads without executing it (ADR 0108)."""

from pathlib import Path

from heinzel.services.install import _installation_continuity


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

"""Host-verifier seam for the built-in metadata operation (K2d: moved from the kernel, which keeps its path)."""

from typing import Any

from heinzel.services import _resident
from heinzel.spec._errors import HeinzelError


class CoreMetadataVerifier:
    """Independent verifier supplied by the owner of the core metadata operation."""

    def __call__(self, _item: Any) -> str:  # noqa: ANN401 - the kernel's Exposed, which services cannot import
        """Refuse unimplemented verification.

        Raises:
            HeinzelError: Always, unless an owning module supplies a verifier.
        """
        msg = "Core metadata verification is unavailable"
        raise HeinzelError(msg)


# The kernel path stays the class's home: services resolve the verifier by that type (ADR 0131 trust check).
_resident.publish(globals(), "heinzel.kernel.install._metadata_verifier")

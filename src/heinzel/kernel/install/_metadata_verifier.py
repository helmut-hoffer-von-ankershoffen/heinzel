"""Historical path of the host-verifier seam for the built-in metadata operation, sharing the service module."""

import sys

from heinzel.services.install import _metadata_verifier

CoreMetadataVerifier = _metadata_verifier.CoreMetadataVerifier

# Explicit re-exports advertise the historical API to static consumers. Runtime imports share the service module's
# globals, so a patch set at either path reaches every caller.
sys.modules[__name__] = _metadata_verifier

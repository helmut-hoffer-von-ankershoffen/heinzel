"""Historical path of the publisher-authenticated offline remover (ADR 0131), sharing the service module's globals."""

import sys

from heinzel.services.install import _offline_remover
from heinzel.services.install import _offline_uv as _policy

ARTIFACTS = _policy.ARTIFACTS
LICENSE_HASHES = _policy.LICENSE_HASHES
MAX_BINARY = _policy.MAX_BINARY
METADATA_HASH = _policy.METADATA_HASH
VERSION = _policy.VERSION
VerifiedUV = _offline_remover.VerifiedUV
fsync_directory = _offline_remover.fsync_directory
selection = _offline_remover.selection
stage = _offline_remover.stage
verified_installed_path = _offline_remover.verified_installed_path

# Explicit re-exports advertise the historical API to static consumers. Runtime imports share the service module's
# globals, so a patch set at either path reaches every caller.
sys.modules[__name__] = _offline_remover

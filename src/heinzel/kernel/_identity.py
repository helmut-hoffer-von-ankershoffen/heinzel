"""Trusted installation identity and per-call authentication context (ADR 0068).

Historical import path of `heinzel.services.core._identity`, sharing its globals, classes and patch points.
"""

import sys

from heinzel.services.core import _identity

PRIVATE_DIRECTORY = _identity.PRIVATE_DIRECTORY
PRIVATE_FILE = _identity.PRIVATE_FILE
OWNER = _identity.OWNER
IDENTITY_LIMIT = _identity.IDENTITY_LIMIT
PRIVATE_READ = _identity.PRIVATE_READ
PRIVATE_WRITE = _identity.PRIVATE_WRITE
LOCAL_PERMISSIONS = _identity.LOCAL_PERMISSIONS
LOCAL_READ_PERMISSIONS = _identity.LOCAL_READ_PERMISSIONS
Authentication = _identity.Authentication
Principal = _identity.Principal
CallIdentity = _identity.CallIdentity
CurrentUser = _identity.CurrentUser

# Explicit re-exports advertise the historical API to static consumers. Runtime imports share the service module's
# globals, so a patch set at either path reaches every caller.
sys.modules[__name__] = _identity

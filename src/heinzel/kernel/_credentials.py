"""Credentials: the one way modules and plugins get secrets (ADR 0030).

Historical import path of `heinzel.services.core._credentials`, sharing its globals, classes and patch points.
"""

import sys

from heinzel.services.core import _credentials

subprocess_environment = _credentials.subprocess_environment
CredentialBackend = _credentials.CredentialBackend
environment_variable = _credentials.environment_variable
EnvironmentBackend = _credentials.EnvironmentBackend
DeclaredCredential = _credentials.DeclaredCredential
Credentials = _credentials.Credentials

# Explicit re-exports advertise the historical API to static consumers. Runtime imports share the service module's
# globals, so a patch set at either path reaches every caller.
sys.modules[__name__] = _credentials

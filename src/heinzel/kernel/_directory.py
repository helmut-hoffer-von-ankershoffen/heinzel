"""Drafting a person's reporting lines for setup to confirm: the seam between the `directory` capability and setup.

Historical import path of `heinzel.services.core._directory`, sharing its globals, classes and patch points.
"""

import sys

from heinzel.services.core import _directory

ConfirmedLines = _directory.ConfirmedLines
ReportingDraft = _directory.ReportingDraft
draft_reporting_lines = _directory.draft_reporting_lines

# Explicit re-exports advertise the historical API to static consumers. Runtime imports share the moved module's
# globals, so a patch set at either path reaches every caller.
sys.modules[__name__] = _directory

"""Private captured-write contracts; a declaration is not authority to perform an effect.

Historical import path of `heinzel.spec._captured_write`, sharing its globals, classes and patch points.
"""

import sys

from heinzel.spec import _captured_write

CapturedWriteDraft = _captured_write.CapturedWriteDraft
CapturedWriteReview = _captured_write.CapturedWriteReview
CapturedWriteAcknowledgement = _captured_write.CapturedWriteAcknowledgement
CapturedWriteTarget = _captured_write.CapturedWriteTarget
CapturedWriteLease = _captured_write.CapturedWriteLease
CapturedWriteService = _captured_write.CapturedWriteService

# Explicit re-exports advertise the historical API to static consumers. Runtime imports share the moved module's
# globals, so a patch set at either path reaches every caller.
sys.modules[__name__] = _captured_write

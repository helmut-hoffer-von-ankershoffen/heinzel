"""Running an agent CLI with hard limits: its own process group, a timeout that kills it, capped output.

Historical import path of `heinzel.services.core._bounded_process`, sharing its globals, classes and patch points.
"""

import sys

from heinzel.services.core import _bounded_process

MAX_OUTPUT = _bounded_process.MAX_OUTPUT
GRACE = _bounded_process.GRACE
ProcessOutcome = _bounded_process.ProcessOutcome
ProcessExecute = _bounded_process.ProcessExecute
signal_process_group = _bounded_process.signal_process_group
run_bounded_process = _bounded_process.run_bounded_process

# Explicit re-exports advertise the historical API to static consumers. Runtime imports share the moved module's
# globals, so a patch set at either path reaches every caller.
sys.modules[__name__] = _bounded_process

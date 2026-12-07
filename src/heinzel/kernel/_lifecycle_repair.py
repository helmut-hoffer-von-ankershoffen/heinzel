"""What `hz system doctor fix` repairs (the published path of `heinzel.spec._lifecycle_repair`).

It shares that module's globals, classes and patch points.
"""

import sys

from heinzel.spec import _lifecycle_repair

LifecycleRepair = _lifecycle_repair.LifecycleRepair
NeedsPersonError = _lifecycle_repair.NeedsPersonError
PersonAction = _lifecycle_repair.PersonAction
RepairFinding = _lifecycle_repair.RepairFinding

sys.modules[__name__] = _lifecycle_repair

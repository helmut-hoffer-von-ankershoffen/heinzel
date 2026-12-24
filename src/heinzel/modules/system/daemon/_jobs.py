"""A registered job and a slot to handle: what the tick, the resident service and `run-job` share (ADR 0020, 0169)."""

__lazy_modules__ = [
    "heinzel.modules.system.daemon._models",
]

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING, cast

import heinzel
from heinzel import JobLet
from heinzel.modules.system.daemon._models import Wake
from heinzel.services.core import _activity_recorder as activity

if TYPE_CHECKING:
    from heinzel import NothingDue


@dataclass(frozen=True, slots=True)
class Job:
    """A registered job under its id, `<module>:<job>`."""

    id: str
    let: JobLet
    nothing_due: "Callable[[NothingDue], None] | None" = None
    """Told when the job answers that nothing is due for a while; without it that part of the answer is dropped."""

    def run(self, call: Callable[[Callable[..., object]], object], slot: datetime | None = None) -> object:
        """Run it in this process through `call` (the kernel's), for `slot` if it takes one.

        Its CPU time is charged to the job's own bucket (ADR 0184); `Kernel.call` adds the plugin that owns it.
        """
        with activity.head("scheduler"), activity.label("job", self.id):
            if slot is not None and self.let.run_for_slot is not None:
                answer = self.let.run_for_slot(slot)
            else:
                answer = call(self.let.func)
        # An older hz whose files were just replaced has no such answer, and none of its jobs gives one.
        kind = cast("type[NothingDue] | None", getattr(heinzel, "NothingDue", None))
        if kind is None or not isinstance(answer, kind):
            return answer
        if self.nothing_due is not None:
            self.nothing_due(answer)
        return answer.result


@dataclass(frozen=True, slots=True)
class Due:
    """A slot to handle in this tick: run it, or record why it is skipped."""

    slot: datetime
    wake: Wake
    skip: str | None = None

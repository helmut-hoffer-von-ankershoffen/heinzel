"""The one notification a run of a job may send its person (ADR 0194, point 7).

One for each run, only as the job says. After a run that may read the person's data it says only what waits, in hz's
own words and under the Heinzel's name: a report, a run that did not get done, or something that may need the person. A
phone shows it to everybody who looks at it, and a title can tell, too. A run of a task on a trigger has its words for
the person, but the Heinzel's name instead of a title that may name a place, and no agent finds it in the list (ADR
0264): that it came says that something turned. What needs
the person, and a trouble, is not sent again in the words of the run before. What was held back for that is remembered
too, so that the same trouble stays quiet until a run has nothing to tell or something else. A job that tells every time
does so with every report, at its time also at night: its person ordered it, and silence would look as if it had not
run. An old one never comes later.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._job_records",
    "heinzel.modules.heinzel._job_times",
    "heinzel.modules.heinzel._notice_identity",
    "heinzel.modules.heinzel._rule_marks",
    "heinzel.modules.heinzel._session_crud",
]

from collections.abc import Callable, Iterable
from datetime import UTC, datetime
from functools import partial
from inspect import signature
from typing import Any, Final, Literal

from heinzel import HeinzelError, NoticeKind, Notifications, SessionEvent
from heinzel.modules.heinzel._job_models import HeinzelJob
from heinzel.modules.heinzel._job_records import ENDED, STARTED, TOLD
from heinzel.modules.heinzel._job_times import over_at
from heinzel.modules.heinzel._notice_identity import notice_helper
from heinzel.modules.heinzel._rule_marks import is_ruled
from heinzel.modules.heinzel._session_crud import SessionCrud
from heinzel.spec._unseen import without_unseen

MAX_NOTICE: Final = 300
"""So many letters a Heinzel may write."""
_ABOVE: Final = 60
"""So many more has the line hz writes in front of them in a first run (`sample_line`)."""
UNSAID: Final = "Something may need you. Read it in the chat."
"""What a run says outside that may read the person's data, when its Heinzel has something to tell."""


def told_before(events: Iterable[SessionEvent], job_id: str, run_id: str) -> str:
    """What the run before `run_id` told the person, also if it was held back; empty when it told nothing."""
    found = list(events)
    skipped = {event.key for event in found if event.kind == ENDED and event.data.get("outcome") == "skipped"}
    runs = [e.key for e in found if e.kind == STARTED and e.data.get("job_id") == job_id and e.key not in skipped]
    before = runs[: runs.index(run_id)] if run_id in runs else runs
    told = {event.key: str(event.data.get("text", "")) for event in found if event.kind == TOLD}
    return told.get(before[-1], "") if before else ""


def _emitter(notifications: Notifications, **more: str | bool | None) -> Callable[..., bool]:
    """How a notice goes out; the service of an older hz still in memory may know no order, no place and no sound."""
    emit = notifications.emit_once
    known = signature(emit).parameters
    said: dict[str, Any] = {name: value for name, value in more.items() if value and name in known}
    return partial(emit, **said)


class RunNotice:
    """Sends the notice of one run."""

    def __init__(  # noqa: PLR0913 - whose run it is, and what may be said outside
        self,
        crud: SessionCrud,
        notifications: Callable[[], Notifications],
        session: str,
        run_id: str,
        job: HeinzelJob,
        *,
        private: bool,
    ) -> None:
        """`private`: this run may read the person's data, so its words stay in hz."""
        self._crud, self._notifications, self._session, self._private = crud, notifications, session, private
        self._run_id, self._job = run_id, job
        self.used = False
        """Whether this run has told the person, or tried to."""
        self.where: Literal["phone", "here", "both"] | None = None
        """Where the person wants it; none: hz decides."""

    def before(self) -> str:
        """What the run before told."""
        events = self._crud.repository.control_read(self._session).events
        return told_before(events, self._job.job_id, self._run_id)

    def send(self, text: str, *, ordered: bool = False, outside: str = UNSAID) -> str:
        """Send it, unless this run has sent one or the run before said the same; the answer says which.

        `ordered`: the person wants this one from every run. It comes at its time, also at night and when the run before
        said the same, and is gone once the next one is due. `outside`: hz's words instead of `text`, when that may hold
        what the person's data says.

        Raises:
            HeinzelError: If hz can't send notices here.
        """
        text = " ".join(str(without_unseen(text)).split())[: MAX_NOTICE + _ABOVE]
        if self.used or not text:
            return "Not sent: there is one notice for each run."
        self.used = True
        same = not ordered and text.casefold() == self.before().casefold()
        with self._crud.repository.control_writer(self._session) as writer:
            writer.append(TOLD, key=self._run_id, data={"job_id": self._job.job_id, "text": text, "held": same})
        if same:
            return "Not sent: the notice before said the same, and the person has it already."
        helper, now = notice_helper(self._crud, self._session, "one of its jobs"), datetime.now(UTC)
        try:
            order = f"{self._session}:{self._job.job_id}" if ordered else None
            loud = getattr(self._job, "with_sound", False) is True  # an hz in memory may know none yet
            ruled = is_ruled(self._crud, self._session, self._run_id)
            name = helper.name if helper is not None else "A Heinzel"
            _emitter(self._notifications(), order=order, where=self.where, with_sound=loud, person_only=ruled)(
                NoticeKind.HEINZEL,
                name if self._private or ruled else self._job.title,
                outside if self._private else text,
                route=f"/heinzel?chat={self._session}",
                command="hz heinzel sessions",
                key=f"heinzel-job:{self._run_id}",
                helper=helper,
                expires=over_at(self._job.when, now) if ordered else None,
            )
        except Exception as exc:
            msg = "The notice could not be sent; say it in the report"
            raise HeinzelError(msg) from exc
        return "Sent."

"""The one notice a run of a job may send its person (ADR 0194, point 9).

One for each run, only as the job says. A job that tells only what needs the person does not send the same words as the
run before. What was held back for that is remembered too, so that the same trouble stays quiet until a run has nothing
to tell or something else. A job that tells every time does so: silence would look as if it had not run.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._job_records",
    "heinzel.modules.heinzel._notice_identity",
    "heinzel.modules.heinzel._session_crud",
]

from collections.abc import Callable, Iterable
from typing import Final

from heinzel import HeinzelError, NoticeKind, Notifications, SessionEvent
from heinzel.modules.heinzel._job_models import HeinzelJob
from heinzel.modules.heinzel._job_records import ENDED, STARTED, TOLD
from heinzel.modules.heinzel._notice_identity import notice_helper
from heinzel.modules.heinzel._session_crud import SessionCrud
from heinzel.spec._unseen import without_unseen

MAX_NOTICE: Final = 300


def told_before(events: Iterable[SessionEvent], job_id: str, run_id: str) -> str:
    """What the run before `run_id` told the person, also if it was held back; empty when it told nothing."""
    found = list(events)
    skipped = {event.key for event in found if event.kind == ENDED and event.data.get("outcome") == "skipped"}
    runs = [e.key for e in found if e.kind == STARTED and e.data.get("job_id") == job_id and e.key not in skipped]
    before = runs[: runs.index(run_id)] if run_id in runs else runs
    told = {event.key: str(event.data.get("text", "")) for event in found if event.kind == TOLD}
    return told.get(before[-1], "") if before else ""


class RunNotice:
    """Sends the notice of one run."""

    def __init__(
        self, crud: SessionCrud, notifications: Callable[[], Notifications], session: str, run_id: str, job: HeinzelJob
    ) -> None:
        self._crud, self._notifications, self._session = crud, notifications, session
        self._run_id, self._job = run_id, job
        self.used = False
        """Whether this run has told the person, or tried to."""

    def before(self) -> str:
        """What the run before told."""
        events = self._crud.repository.control_read(self._session).events
        return told_before(events, self._job.job_id, self._run_id)

    def send(self, text: str) -> str:
        """Send it, unless this run has sent one or the run before said the same; the answer says which.

        Raises:
            HeinzelError: If hz can't send notices here.
        """
        text = " ".join(str(without_unseen(text)).split())[:MAX_NOTICE]
        if self.used or not text:
            return "Not sent: there is one notice for each run."
        self.used = True
        same = self._job.tell != "every-time" and text.casefold() == self.before().casefold()
        with self._crud.repository.control_writer(self._session) as writer:
            writer.append(TOLD, key=self._run_id, data={"job_id": self._job.job_id, "text": text, "held": same})
        if same:
            return "Not sent: the notice before said the same, and the person has it already."
        helper = notice_helper(self._crud, self._session, "one of its jobs")
        try:
            self._notifications().emit_once(
                NoticeKind.HEINZEL,
                self._job.title,
                text,
                route=f"/heinzel?chat={self._session}",
                command="hz heinzel sessions",
                key=f"heinzel-job:{self._run_id}",
                helper=helper,
            )
        except Exception as exc:
            msg = "The notice could not be sent; say it in the report"
            raise HeinzelError(msg) from exc
        return "Sent."

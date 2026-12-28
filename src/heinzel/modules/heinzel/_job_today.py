"""The reports that stand on Today: the latest one of each job its person wants to see there (ADR 0194).

A report stays until the next one is done. When a newer run did not get done, the card says so first and keeps the
report before it, with the time it was made.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._job_journal",
    "heinzel.modules.heinzel._job_times",
    "heinzel.modules.heinzel._job_unread",
    "heinzel.modules.heinzel._session_crud",
    "heinzel.modules.heinzel._two_places",
]

import contextlib
import hashlib
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Final

from heinzel import (
    HeinzelError,
    HeinzelLook,
    LiveTime,
    Navigate,
    RunOperation,
    TextWidget,
    WidgetAction,
    WidgetHeinzel,
    WidgetView,
    WidgetViews,
    clean_text,
)
from heinzel.modules.heinzel._job_journal import JobJournal, StandingJob
from heinzel.modules.heinzel._job_models import JobReport, JobReports, JobRun
from heinzel.modules.heinzel._job_times import next_time
from heinzel.modules.heinzel._job_unread import HEAD
from heinzel.modules.heinzel._session_crud import SessionCrud
from heinzel.modules.heinzel._two_places import theirs

MOST: Final = 6
"""How many reports one card holds: the views a card may have."""
_ROOM: Final = 4000
_LINE: Final = 80
_REST: Final = "\n\nThe rest is in the chat."
_SERVICE_OFF: Final = "The background service is off, so no job runs by itself. Switch it on in Settings."
_PAGES: Final = (("daemon", _SERVICE_OFF), ("ai", "AI access in Settings"), ("connectors", "in Settings"))
"""The page of Settings that a line of hz speaks of, by its words; the first one that fits."""


def reports_for_today(crud: SessionCrud, service: Callable[[], bool]) -> JobReports:
    """The latest report of every job that is on and stands on Today; a Heinzel whose journal is damaged has none.

    `service` says whether the background service runs; it is asked only when a report is still to come, the first or
    the next one.
    """
    journal, found = JobJournal(crud), list[JobReport]()
    for head in crud.repository.heads():
        if head.problem:
            continue
        with contextlib.suppress(HeinzelError, OSError):
            standing = journal.standing(head.session)
            if not standing.retired:
                found += [_report(crud, journal, head.session, job) for job in standing.jobs if _is_shown(job)]
    never = datetime.min.replace(tzinfo=UTC)
    return JobReports(
        reports=sorted(found, key=lambda each: each.made_at or never, reverse=True),
        service=all(each.report and each.next_run is None for each in found) or service(),
    )


def _is_shown(job: StandingJob) -> bool:
    return job.job.today and not job.paused


def _report(crud: SessionCrud, journal: JobJournal, session: str, job: StandingJob) -> JobReport:
    done, failed = journal.latest(session, job.job.job_id)
    who = crud.snapshot(session, limit=1)
    return JobReport(
        session_id=session,
        name=who.name,
        appearance=who.appearance,
        job_id=job.job.job_id,
        title=job.job.title,
        report=done.report if done is not None else "",
        unread=done.unread if done is not None else [],
        running=any(run.outcome == "running" for run in journal.runs(session, job.job.job_id)),
        made_at=_ended(done) if done is not None else None,
        problem=failed.reason if failed is not None else "",
        failed_at=(failed.meant_for or failed.started_at) if failed is not None else None,
        next_run=next_time(job.job.when, datetime.now(UTC)),
    )


def _ended(run: JobRun) -> datetime:
    return run.started_at + timedelta(seconds=run.seconds or 0)


# The card ------------------------------------------------------------------------------------------------------------


def today_card(result: JobReports) -> TextWidget | WidgetViews | None:
    """One card for one job; for several, one card the person flips through, always in the same order."""
    shown = sorted(result.reports[:MOST], key=lambda each: (each.name.casefold(), each.title.casefold(), each.job_id))
    if len(shown) < 2:  # noqa: PLR2004 - several
        return _widget(shown[0], _notes(shown[0], result)) if shown else None
    more = len(result.reports) - len(shown)
    rest = [f"{more} more report{'s stand' if more > 1 else ' stands'} in the chat of its Heinzel."] if more else []
    return WidgetViews(
        views=[
            WidgetView(
                id=f"job-{hashlib.sha256(f'{each.session_id} {each.job_id}'.encode()).hexdigest()[:16]}",
                label=_line(f"{each.name}: {each.title}"),
                widget=_widget(each, [*(rest if at == 0 else []), *_notes(each, result)]),
            )
            for at, each in enumerate(shown)
        ]
    )


def _widget(each: JobReport, notes: list[str]) -> TextWidget:
    again, page = (
        _was_missed(each),
        next((page for page, words in _PAGES if any(words in line for line in notes)), None),
    )
    look = HeinzelLook.model_validate(each.appearance.model_dump(include=set(HeinzelLook.model_fields)))
    return TextWidget(
        title=_line(each.title) or "Report",
        notes=notes,
        text=_cut(clean_text(each.report).strip()),
        actions=[*([_again(each)] if again else []), *([_to_settings(page)] if page else [])],
        made_at=LiveTime(at=each.made_at) if each.made_at is not None else None,
        heinzel=WidgetHeinzel(session_id=each.session_id, name=_line(each.name), look=look),
    )


def _line(text: str) -> str:
    text = " ".join(clean_text(text).split())
    return text if len(text) <= _LINE else f"{text[: _LINE - 1].rstrip()}…"


def _clock(moment: datetime) -> str:
    """On the clock of whoever looks at the card."""
    return f"{theirs(moment):%a, %H:%M}"


def _was_missed(each: JobReport) -> bool:
    """Whether the newest run did not get done, and none works on it now."""
    return bool(each.problem) and each.failed_at is not None and not each.running


def _again(each: JobReport) -> WidgetAction:
    """The button after a run that did not get done: else its person waits a day for the next one."""
    return WidgetAction(
        label="Try again",
        icon="play",
        effect=RunOperation(
            operation="run-job-now",
            arguments={"session_id": each.session_id, "job_id": each.job_id},
            confirm="Try again",
            confirm_detail=_line(f"{each.name} does the job once more now: {each.title}"),
        ),
    )


def _to_settings(page: str) -> WidgetAction:
    return WidgetAction(label="Open Settings", icon="link", effect=Navigate(path=f"/?settings={page}"))


def _notes(each: JobReport, result: JobReports) -> list[str]:
    """What hz itself has to say, in plain lines before the report.

    That a newer run did not get done, that there is no report yet, and what the report could not know.
    """
    said, missed = list[str](), _was_missed(each)
    if each.failed_at is not None and missed:
        before = " This is the report before it." if each.report else ""
        said.append(f"The run of {_clock(each.failed_at)} did not get done: {each.problem.rstrip('.')}.{before}")
    if each.running and (each.problem or not each.report):
        said.append(f"{_line(each.name)} is writing {'a new' if each.report else 'the first'} report.")
    elif not each.report:
        said.append(
            f"The first report comes {_clock(each.next_run)}."
            if each.next_run and result.service
            else "No report yet."
            if result.service
            else _SERVICE_OFF
        )
    else:
        if not clean_text(each.report).strip():
            said.append("This report is empty.")
        if each.next_run and not result.service:
            said.append(_SERVICE_OFF)
    return [*said, *([HEAD, *each.unread] if each.unread else [])]


def _cut(text: str) -> str:
    """`text` in the room a card has, cut where a line or a word ends, and saying so."""
    if len(text) <= _ROOM:
        return text
    kept = text[: _ROOM - len(_REST)]
    end = max(kept.rfind("\n"), kept.rfind(" "))
    return f"{kept[:end].rstrip() if end > _ROOM // 2 else kept}{_REST}"

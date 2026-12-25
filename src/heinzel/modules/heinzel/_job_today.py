"""The reports that stand on Today: the latest one of each job its person wants to see there (ADR 0194).

A report stays until the next one is done. When a newer run did not get done, the card says so first and keeps the
report before it, with the time it was made.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._job_journal",
    "heinzel.modules.heinzel._job_times",
    "heinzel.modules.heinzel._session_crud",
]

import contextlib
import hashlib
from datetime import UTC, datetime, timedelta
from typing import Final

from heinzel import HeinzelError, HeinzelLook, LiveTime, TextWidget, WidgetHeinzel, WidgetView, WidgetViews
from heinzel.modules.heinzel._job_journal import JobJournal, StandingJob
from heinzel.modules.heinzel._job_models import JobReport, JobReports, JobRun
from heinzel.modules.heinzel._job_times import next_time
from heinzel.modules.heinzel._session_crud import SessionCrud

MOST: Final = 6
"""How many reports one card holds: the views a card may have."""
_ROOM: Final = 4000
_LINE: Final = 80
_REST: Final = "\n\nThe rest is in the chat."


def reports_for_today(crud: SessionCrud) -> JobReports:
    """The latest report of every job that is on and stands on Today; a Heinzel whose journal is damaged has none."""
    journal, found = JobJournal(crud), list[JobReport]()
    for head in crud.repository.heads():
        if head.problem:
            continue
        with contextlib.suppress(HeinzelError, OSError):
            standing = journal.standing(head.session)
            if not standing.retired:
                found += [_report(crud, journal, head.session, job) for job in standing.jobs if _is_shown(job)]
    never = datetime.min.replace(tzinfo=UTC)
    return JobReports(reports=sorted(found, key=lambda each: each.made_at or never, reverse=True))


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
        return _widget(shown[0]) if shown else None
    return WidgetViews(
        views=[
            WidgetView(
                id=f"job-{hashlib.sha256(f'{each.session_id} {each.job_id}'.encode()).hexdigest()[:16]}",
                label=_line(f"{each.name}: {each.title}"),
                widget=_widget(each),
            )
            for each in shown
        ]
    )


def _widget(each: JobReport) -> TextWidget:
    look = HeinzelLook.model_validate(each.appearance.model_dump(include=set(HeinzelLook.model_fields)))
    return TextWidget(
        title=_line(each.title),
        text=_text(each),
        made_at=LiveTime(at=each.made_at) if each.made_at is not None else None,
        heinzel=WidgetHeinzel(session_id=each.session_id, name=_line(each.name), look=look),
    )


def _line(text: str) -> str:
    text = " ".join(text.split())
    return text if len(text) <= _LINE else f"{text[: _LINE - 1].rstrip()}…"


def _clock(moment: datetime) -> str:
    return f"{moment.astimezone():%a, %H:%M}"


def _text(each: JobReport) -> str:
    """The report, after what is wrong with it: that a newer one did not get done, or that there is none yet."""
    said = list[str]()
    if each.problem and each.failed_at is not None:
        said.append(f"**The run of {_clock(each.failed_at)} did not get done:** {each.problem.rstrip('.')}.")
        if each.report:
            said.append("This is the report before it.")
    if not each.report:
        said.append(f"The first report comes {_clock(each.next_run)}." if each.next_run else "No report yet.")
    before = " ".join(said)
    return _cut("\n\n".join(filter(None, [before, each.report.strip()])))


def _cut(text: str) -> str:
    """`text` in the room a card has, cut where a line or a word ends, and saying so."""
    if len(text) <= _ROOM:
        return text
    kept = text[: _ROOM - len(_REST)]
    end = max(kept.rfind("\n"), kept.rfind(" "))
    return f"{kept[:end].rstrip() if end > _ROOM // 2 else kept}{_REST}"

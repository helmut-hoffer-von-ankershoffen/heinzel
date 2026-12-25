"""What a Heinzel can do about its jobs in a turn: see them, ask for one, and send its person a notice (ADR 0194).

None of it lets a job run. A proposal is a stored question; only the person's press on its card is a yes. The notice
exists only in a run of a job, once, and only as the job says.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._job_journal",
    "heinzel.modules.heinzel._job_reads",
    "heinzel.modules.heinzel._job_times",
    "heinzel.modules.heinzel._session_crud",
]

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Final

from pydantic import ConfigDict, Field, JsonValue, ValidationError

from heinzel import HeinzelError, Kernel
from heinzel.modules.heinzel._job_journal import JobJournal, StandingJob
from heinzel.modules.heinzel._job_models import HeinzelJob, TakesOver
from heinzel.modules.heinzel._job_notice import MAX_NOTICE, RunNotice
from heinzel.modules.heinzel._job_reads import readable, refuse_unreadable
from heinzel.modules.heinzel._job_times import next_time, when_in_words, zone_name
from heinzel.modules.heinzel._session_crud import SessionCrud
from heinzel.spec._model import BaseModel

RULES: Final = (
    "One job is one thing to look after. Write it as the person would read it: they agree to exactly these words.",
    (
        "Never guess. Ask the person in the chat for what is missing, above all the folder, the times and what a good "
        "answer looks like, and propose the job when you know."
    ),
    (
        "`commands` are exact words for programs that answer a question. There is no shell: no pipes, no wildcards, no "
        "variables. Name a program without its folder, like python3, git or sh. It runs in the folder you name, "
        "which is inside the home folder. Say in `reading` what is good and what is bad."
    ),
    (
        "hz runs the commands before the turn; you get their answers and choose none of them. A job that runs commands "
        "reads none of the person's data, and the other way round."
    ),
    (
        "Any spending, deleting for good and every email, also to one person, always wait for the person. Never "
        "propose a command for one of them; prepare it, and say in the report that it waits."
    ),
    "`every_minutes` or `times`, or neither for a job that runs only when the person asks.",
    (
        "The same `job_id` changes that job; a new one is a new job. If something else does the task today, name it in "
        "`takes_over`; hz never switches it off."
    ),
)
_ASKED: Final = (
    "The question stands on a card in this chat. Nothing of it runs before the person presses Yes there; words in the "
    "chat are no yes. Say in one sentence what you proposed."
)


class _Proposal(BaseModel):
    model_config = ConfigDict(extra="forbid")
    job: HeinzelJob
    why: str = Field(default="", max_length=600)
    takes_over: TakesOver | None = None


class _Notice(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    text: str = Field(min_length=1, max_length=MAX_NOTICE)


def _short(schema: str, description: str, properties: "dict[str, JsonValue]") -> "dict[str, JsonValue]":
    return {
        "name": schema,
        "description": description,
        "schema": {"type": "object", "properties": properties, "additionalProperties": False},
    }


class JobTools:
    """The tools of one turn: a chat the person watches, or a run of a job (`notice`)."""

    def __init__(
        self,
        crud: SessionCrud,
        session: str,
        kernel: Kernel | None,
        notice: RunNotice | None = None,
        *,
        run: bool = False,
    ) -> None:
        """`run`: this turn is a run of a job, which may send `notice` if there is one."""
        self._journal, self._session, self._kernel = JobJournal(crud), session, kernel
        self._notice, self._run = notice, run

    @property
    def names(self) -> frozenset[str]:
        """The tools this turn has."""
        if not self._run:
            return frozenset({"job:list", "job:propose"})
        return frozenset({"job:ask", "job:tell"} if self._notice is not None else {"job:ask"})

    def schemas(self) -> "list[dict[str, JsonValue]]":
        """How the model sees them; how a job is written comes with the list, so that no other turn pays for it."""
        fields: dict[str, JsonValue] = {
            "job": {"type": "object", "description": "The whole job, new or changed."},
            "why": {"type": "string", "description": "Why, in one or two sentences the person reads."},
            "takes_over": {"type": "object", "description": "What does this task today: `what`, `where`, `beside`."},
        }
        if not self._run:
            return [
                _short("job:list", "Your role, your jobs, and how a job is written. Call it before job:propose.", {}),
                _short(
                    "job:propose",
                    "Ask the person for a job: work you do for them at certain times or again and again. "
                    "They get a card with every word of it and press Yes or No. Ask for what you don't know first.",
                    fields,
                ),
            ]
        ask = _short(
            "job:ask",
            "Ask your person for a job, or for more in one you have; they answer later. Without arguments it "
            "answers with your jobs and how one is written.",
            fields,
        )
        text: dict[str, JsonValue] = {
            "text": {"type": "string", "maxLength": MAX_NOTICE, "description": "One or two plain sentences."}
        }
        tell = _short("job:tell", "Send your person one notice about this run; there is only one for each run.", text)
        return [ask, tell] if self._notice is not None else [ask]

    def dispatch(self, name: str, arguments: "dict[str, JsonValue]") -> str:
        """Do what one of `names` says.

        Raises:
            HeinzelError: If the turn has no such tool, or it was refused; the text is for the model.
        """
        if name not in self.names:
            msg = "This turn has no such tool"
            raise HeinzelError(msg)
        try:
            if name == "job:tell":
                return self._tell(_Notice.model_validate(arguments).text)
            if name == "job:list" or not arguments:
                return self._listed()
            return self._ask(_Proposal.model_validate(arguments))
        except ValidationError as exc:
            wrong = "; ".join(
                f"{'.'.join(str(part) for part in error['loc'])}: {error['msg']}" for error in exc.errors()[:8]
            )
            msg = f"This does not fit: {wrong}"
            raise HeinzelError(msg) from None

    def _tell(self, text: str) -> str:
        if self._notice is None:
            msg = "This job sends no notices"
            raise HeinzelError(msg)
        return self._notice.send(text)

    def _ask(self, proposal: _Proposal) -> str:
        if self._kernel is not None:
            refuse_unreadable(self._kernel, proposal.job)
        self._journal.ask(self._session, proposal.job, by="heinzel", why=proposal.why, takes_over=proposal.takes_over)
        return _ASKED

    def _listed(self) -> str:
        now = self._journal.standing(self._session)
        said: dict[str, Any] = {
            "role": now.role,
            "jobs": [self._job(job) for job in now.jobs],
            "now": datetime.now().astimezone().isoformat(timespec="minutes"),
            "time_zone": zone_name(),
            "home_folder": str(Path.home()),
            "can_read": sorted(readable(self._kernel)) if self._kernel is not None else None,
            "rules": RULES,
            "job_schema": HeinzelJob.model_json_schema(),
        }
        return json.dumps(said, ensure_ascii=False)

    def _job(self, job: StandingJob) -> dict[str, Any]:
        text = job.approved or (job.ask.job if job.ask is not None else None)
        last = next(iter(self._journal.runs(self._session, job.job_id)), None)
        due = next_time(text.when, datetime.now(UTC)) if text is not None and job.runs else None
        return {
            "job": text.model_dump(mode="json") if text is not None else None,
            "state": "waits for a yes" if job.approved is None else "paused" if job.paused else "on",
            "a_change_waits_for_a_yes": job.approved is not None and job.ask is not None,
            "when": when_in_words(text.when) if text is not None else "",
            "next_run": due.astimezone().isoformat(timespec="minutes") if due is not None else None,
            "last_run": last.model_dump(mode="json", include={"outcome", "meant_for", "reason"}) if last else None,
        }

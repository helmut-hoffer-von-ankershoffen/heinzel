"""How the end of a job's run is written down. A file of its own, which no published hz has loaded (ADR 0180)."""

__lazy_modules__ = ["heinzel.modules.heinzel._job_records", "heinzel.modules.heinzel._session_bodies"]

from typing import TYPE_CHECKING, cast

from heinzel.modules.heinzel._job_records import ENDED
from heinzel.modules.heinzel._session_bodies import immutable_body

if TYPE_CHECKING:
    from pydantic import JsonValue

    from heinzel import SessionWriter
    from heinzel.modules.heinzel._job_models import JobRun


def write_end(writer: "SessionWriter", run: "JobRun") -> None:
    """Keep the end; `partly` is a word 0.9.99rc74 does not know, so for it the run is done and its report readable."""
    partly = run.outcome == "partly"
    kept = run.model_copy(update={"outcome": "done"}) if partly else run
    body = immutable_body(writer, "job-run", kept.model_dump(mode="json"), control=True)
    data = {
        **body.model_dump(mode="json"),
        "job_id": run.job_id,
        "outcome": kept.outcome,
        "read": cast("JsonValue", run.read),
        **({"partly": True} if partly else {}),
        "cost_usd": run.cost_usd,
    }
    writer.append(ENDED, key=run.run_id, data=data)


__all__ = ["write_end"]

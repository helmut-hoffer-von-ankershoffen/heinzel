"""The daemon job that wakes a contract when a row of its `recheck` input moved (ADR 0021, cause `input`).

Every five minutes the job looks at each input whose `recheck` is due, through the contract's own handle, and records
what moved in the durable cursor (`_input_cursor`). Pending wakes render the contract once, all rows together; they
are acknowledged after the render, done or failed, so a failing agent is told once and not paid for every tick, and a
daemon killed mid-render wakes the contract again on its next tick, once.
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._input_cursor",
    "heinzel.modules.heinzel._notices",
]

import functools
import time
from collections.abc import Callable
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, cast

from pydantic import JsonValue

from heinzel import CatchUp, HeinzelError, JobInactive, JobLet
from heinzel.modules.heinzel._input_cursor import InputCursors, InputWake, Row
from heinzel.modules.heinzel._notices import tell
from heinzel.services.core._done_notes import DoneNotes
from heinzel.services.core._durable_state import StateUnreadableError, refused_once

if TYPE_CHECKING:
    from heinzel.modules.heinzel._contracts import Contract
    from heinzel.modules.heinzel._models import Input
    from heinzel.modules.heinzel._service import HeinzelService

QUIET = "no watched input moved"
ACKNOWLEDGE_TRIES = 3
ACKNOWLEDGE_PAUSE = 0.2


def watched(contract: "Contract") -> dict[str, "Input"]:
    """The inputs of a valid contract that wake it on a change: those with a `recheck`."""
    if not contract.valid or contract.frontmatter is None:
        return {}
    return {name: spec for name, spec in contract.frontmatter.hz.inputs.items() if spec.recheck is not None}


def rows(answer: object) -> list[Row]:
    """The tracker's issues as the cursor fingerprints them; an entry without a key or a time is skipped.

    Raises:
        HeinzelError: If the answer is no list of issues.
    """
    if not isinstance(answer, list):
        msg = "tracker.issues_updated answered no list of issues"
        raise HeinzelError(msg)
    found: list[Row] = []
    for issue in cast("list[object]", answer):
        fields = cast("dict[str, object]", issue) if isinstance(issue, dict) else vars(issue)
        key, updated_at, state = fields.get("key"), fields.get("updated_at"), fields.get("state")
        if isinstance(key, str) and isinstance(updated_at, datetime) and updated_at.tzinfo is not None:
            found.append(Row(key, updated_at, str(state or "")))
    return found


def unless_refused(
    cursors: InputCursors, wake: Callable[[], JsonValue | JobInactive]
) -> Callable[[], JsonValue | JobInactive]:
    """`wake`, but a refusal to read the cursors is no crash: said once, and the next run looks again."""

    @functools.wraps(wake)
    def guarded() -> JsonValue | JobInactive:
        try:
            return wake()
        except StateUnreadableError as refused:
            refused_once(refused, cursors.path)
            return JobInactive(reason="the input cursors can't be read now; looking again next time")

    return guarded


def looked(
    service: "HeinzelService", contract: "Contract", cursors: InputCursors, now: datetime
) -> dict[str, InputWake]:
    """Every wake pending for the contract's watched inputs, after a look at those that are due."""
    pending: dict[str, InputWake] = {}
    for name, spec in watched(contract).items():
        if cursors.due(contract.qualified, name, spec.recheck, now):
            found = cursors.look(contract.qualified, name, rows(service.fetch(contract, name, spec, now)), now)
        else:
            found = cursors.pending(contract.qualified, name)
        for item in found:
            pending.setdefault(item.dedupe + "|" + name, item)
    return pending


class Taken:
    """Acknowledges wakes that were run and told; one that can't be is noted beside the cursors, for any process."""

    def __init__(self, cursors: InputCursors) -> None:
        """Acknowledge in `cursors`."""
        self._cursors = cursors
        self.notes = DoneNotes(cursors.path.with_suffix(".done"), "The input cursors")

    def settle(self) -> None:
        """Acknowledge what an earlier run could only note, so that it does not run again.

        Raises:
            StateUnreadableError: If it can't be: then nothing may run.
        """
        self.notes.settle(self._noted)

    def _noted(self, done: JsonValue) -> None:
        contract, name, key, updated_at, state = cast("list[str]", done)
        self._cursors.acknowledge(InputWake(contract, name, key, datetime.fromisoformat(updated_at), state))

    def acknowledge(self, pending: dict[str, InputWake], note: Callable[[JsonValue], None]) -> None:
        """Acknowledge each wake; a refusal is tried again a moment later, then the wake is noted and that said once."""
        for item in pending.values():
            for attempt in range(ACKNOWLEDGE_TRIES):
                try:
                    self._cursors.acknowledge(item)
                    break
                except StateUnreadableError as refused:
                    if attempt + 1 == ACKNOWLEDGE_TRIES:
                        note([item.contract, item.input, item.key, item.updated_at.isoformat(), item.state])
                        refused_once(refused, self._cursors.path)
                    else:
                        time.sleep(ACKNOWLEDGE_PAUSE)


def input_job(
    service: "HeinzelService",
    contract: "Contract",
    cursors: InputCursors,
    clock: Callable[[], datetime],
    timeout: timedelta,
) -> JobLet:
    """The `input-<namespace>-<name>` job of a contract with a `recheck` input.

    Raises:
        HeinzelError: If the contract has errors.
    """
    if contract.frontmatter is None:
        msg = f"{contract.qualified} has errors"
        raise HeinzelError(msg)
    hz = contract.frontmatter.hz

    taken = Taken(cursors)

    def wake() -> JsonValue | JobInactive:
        now = clock()
        taken.settle()
        pending = looked(service, contract, cursors, now)
        if not pending:
            return JobInactive(reason=QUIET)
        woken = sorted({item.key for item in pending.values()})
        with taken.notes.opened() as note:
            try:
                rendered = service.render(contract, scheduled=True)
            except Exception as exc:
                tell(service.kernel, contract, failed=exc, woken=woken)
                taken.acknowledge(pending, note)
                raise
            tell(service.kernel, contract, rendered=rendered, woken=woken)
            taken.acknowledge(pending, note)
        result = rendered.model_dump(mode="json", exclude={"agent": {"draft"}})
        return cast("JsonValue", {**result, "cause": "input", "keys": woken})

    name = f"input-{service.job_name(contract)}"
    wake.__qualname__ = f"heinzel:{name}"
    wake.__doc__ = f"Wake the workflow contract {contract.qualified} when its watched input moved."
    return JobLet(
        name=name,
        func=unless_refused(cursors, wake),
        summary=f"{hz.title}: input wake",
        schedule="*/5 * * * *",
        timeout=timeout,
        retries=0,
        catch_up=CatchUp.LATEST,
        requires=tuple(hz.requirements().values()),
    )

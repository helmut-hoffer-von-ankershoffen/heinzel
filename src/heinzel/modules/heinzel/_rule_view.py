"""The rule of a task to be looked at: the sentence, the expression, what each part says now, and its last changes.

The app, a terminal, the API and a Heinzel that is asked for it in a chat all show this one answer (ADR 0264). It only
reads: it looks at nothing anew and changes no memory.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._rule_memory",
    "heinzel.modules.heinzel._rule_properties",
    "heinzel.modules.heinzel._rule_sources",
    "heinzel.modules.heinzel._rule_words",
    "heinzel.modules.heinzel._rules",
    "heinzel.modules.heinzel._two_places",
]

from datetime import UTC, datetime
from typing import TYPE_CHECKING, Final, Literal

from pydantic import AwareDatetime, Field

from heinzel import HeinzelError
from heinzel.modules.heinzel._rule_memory import Change, Memory, PartSeen
from heinzel.modules.heinzel._rule_models import Rule, RuleWords, Wake
from heinzel.modules.heinzel._rule_properties import runs_low
from heinzel.modules.heinzel._rule_sources import rhythm, source_of
from heinzel.modules.heinzel._rule_words import WAKES, in_words, notation, of_others
from heinzel.modules.heinzel._rules import Ruled, in_plain, names_of, ruled, seen_of
from heinzel.modules.heinzel._two_places import clock_of, theirs
from heinzel.spec._model import BaseModel

if TYPE_CHECKING:
    from heinzel import Kernel
    from heinzel.modules.heinzel._session_crud import SessionCrud

NO_RULE: Final = "This task has no rule: it runs on a schedule, or only when asked"
_HIDDEN: Final = "left out here"
_NOT_YOURS: Final = "What it asks, whether it is so and when it turned is for its person alone."


class RulePart(BaseModel):
    """One comparison of the rule and how it stands."""

    known: bool = Field(description="Whether hz knows its value now.")
    value: str = Field(default="", description="Its value when hz last looked, in words; empty when it is not known.")
    why: str = Field(default="", description="Why it is not known.")
    holds: bool | None = Field(default=None, description="Whether it is so now; null when it is not known.")
    since: AwareDatetime | None = Field(default=None, description="Since when; null: since the first look.")
    looked_at: AwareDatetime | None = Field(default=None, description="When hz last looked.")
    next_look: AwareDatetime | None = Field(default=None, description="When it looks next; null: with every look.")


class RuleLine(BaseModel):
    """One line of the expression: a comparison, or a bracket."""

    depth: int = Field(description="How far it is indented.")
    text: str = Field(description="The line, such as `AND degrees at home less 0, back 2`.")
    part: RulePart | None = Field(default=None, description="How it stands; null for a bracket.")


class RuleChange(BaseModel):
    """One time the outcome of the rule turned."""

    at: AwareDatetime = Field(description="When it turned.")
    late: bool = Field(default=False, description="Whether it was then at the latest.")
    became: bool = Field(description="Whether it became true.")
    because: list[str] = Field(description="What each part said then.")
    woken: bool = Field(description="Whether a run came of it.")
    why: str = Field(default="", description="Why none did, or not yet.")


class TaskRule(BaseModel):
    """The trigger of a task, with its values now and its last changes."""

    session_id: str = Field(description="The Heinzel.")
    task_id: str = Field(description="The job, or the entry of its own schedule.")
    title: str = Field(description="What the task is called.")
    runs_on: Literal["trigger", "schedule"] = Field(description="Which side counts; the rule waits on a schedule.")
    active: bool = Field(description="Whether hz looks at it now: not when the task is paused or over.")
    switched_off: bool = Field(
        default=False, description="Whether triggers are off in Settings: then no such task runs."
    )
    sentence: RuleWords = Field(description="The rule as one plain sentence.")
    wake: Wake = Field(description="Whether it runs when this becomes true, stops being true, or both.")
    lines: list[RuleLine] = Field(description="The expression, one part a line.")
    outcome: bool | None = Field(default=None, description="Whether the whole is true; null: not known yet.")
    since: AwareDatetime | None = Field(default=None, description="Since when; null: since hz first looked.")
    looked_at: AwareDatetime | None = Field(default=None, description="When hz last looked at the rules here.")
    changes: list[RuleChange] = Field(default_factory=list[RuleChange], description="The last changes, newest first.")
    text: str = Field(description="All of it as text, to be copied.")


def task_rule(kernel: "Kernel", crud: "SessionCrud", session: str, task: str, *, private: bool = False) -> TaskRule:
    """The rule of a task. `private`: whoever asks is not its person, and hears only that there is one.

    Raises:
        HeinzelError: If there is no such task here, or it has no rule.
    """
    now = datetime.now(UTC)
    each = next((one for one in ruled(crud, session, now) if one.task == task), None)
    if each is None:
        raise HeinzelError(NO_RULE)
    shown = _view(kernel, session, each, now)
    return _bare(shown, each, now) if private else shown


def _bare(shown: TaskRule, each: Ruled, now: datetime) -> TaskRule:
    """That the task runs on a trigger, and no more: how the rule stands says whether somebody is at home.

    The answer is the same whatever the world does, also once the rule has woken the Heinzel as often as it may.
    """
    part = RulePart(known=False, why=_HIDDEN)
    lines = [
        line if line.part is None else RuleLine(depth=line.depth, text=f"{_front(line.text)}a part", part=part)
        for line in shown.lines
    ]
    over = each.own is not None and each.own.over(now) and not each.own.entry.rests(now)
    text = [f"Runs on a trigger: {_HIDDEN}.", *(f"  {'  ' * line.depth}{line.text}" for line in lines), _NOT_YOURS]
    return TaskRule(
        session_id=shown.session_id,
        task_id=shown.task_id,
        title=_HIDDEN,
        runs_on=shown.runs_on,
        active=shown.active or over,
        switched_off=shown.switched_off,
        sentence=RuleWords(en=_HIDDEN, de="hier ausgelassen"),
        wake=shown.wake,
        lines=lines,
        text="\n".join(text),
    )


def _front(line: str) -> str:
    """The words of the bracket in front of a comparison: AND, OR and NOT."""
    words = list[str]()
    for word in line.split(" "):
        if word not in {"AND", "OR", "NOT"}:
            break
        words.append(f"{word} ")
    return "".join(words)


def _view(kernel: "Kernel", session: str, each: Ruled, now: datetime) -> TaskRule:
    from heinzel.modules.heinzel._rule_runs import switched_on  # noqa: PLC0415 - it loads the runs, which show this

    names, memory = names_of(kernel, session), Memory(kernel, session).read()
    seen = seen_of(kernel, session, memory, each.task, each.rule)
    parts = seen.parts if seen is not None else []
    low, compare = runs_low(), each.rule.comparisons
    lines = [
        RuleLine(
            depth=line.depth,
            text=line.text,
            part=None
            if line.part is None
            else _part(each.rule, line.part, parts[line.part] if line.part < len(parts) else PartSeen(), low=low),
        )
        for line in notation(each.rule, names)
    ]
    assert len(parts) in {0, len(compare)}  # noqa: S101 - the digest is the same, so the parts are
    shown = TaskRule(
        session_id=session,
        task_id=each.task,
        title=each.title,
        runs_on="trigger",
        active=not each.rests,
        switched_off=not switched_on(),
        sentence=in_words(each.rule, names),  # anew: a place may be called something else by now
        wake=each.rule.wake,
        lines=lines,
        outcome=seen.outcome if seen is not None else None,
        since=seen.since if seen is not None else None,
        looked_at=memory.looked,
        changes=[_change(one) for one in reversed(seen.changes)] if seen is not None else [],
        text="",
    )
    return shown.model_copy(update={"text": _text(shown, now)})


def _part(rule: Rule, number: int, seen: PartSeen, *, low: bool) -> RulePart:
    each, following = rule.comparisons[number], None
    try:
        source = source_of(each)[1]
        every = rhythm(each, source, low=low)
        following = seen.looked + every if seen.looked is not None and every else None
    except HeinzelError:
        pass
    return RulePart(
        known=seen.known,
        value=(seen.shown or in_plain(seen.value)) if seen.known else "",
        why="" if seen.known else seen.why or "hz has not looked yet",
        holds=seen.holds if seen.known else None,
        since=seen.since if seen.known else None,
        looked_at=seen.looked,
        next_look=following,
    )


def _change(each: Change) -> RuleChange:
    return RuleChange(
        at=each.at,
        late=each.late,
        became=each.became,
        because=[one.text for one in each.because],
        woken=each.woken,
        why=each.why,
    )


def _text(shown: TaskRule, now: datetime) -> str:
    """The same as text, with the brackets and one part a line."""
    lines = [WAKES[shown.wake]]
    for line in shown.lines:
        beside = f"    [{_stands(line.part, now)}]" if line.part is not None else ""
        lines.append(f"  {'  ' * line.depth}{line.text}{beside}")
    whole = {True: "true", False: "not true", None: "not known yet"}[shown.outcome]
    since = f" since {_when(shown.since, now)}" if shown.since is not None else ""
    looked = f"; hz looked at {_when(shown.looked_at, now)}" if shown.looked_at is not None else ""
    lines.append(f"The whole: {whole}{since}{looked}.")
    if shown.switched_off:
        lines.append("Triggers are switched off in Settings, so it does not run.")
    elif not shown.active:
        lines.append("The task is paused or over, so hz does not look.")
    if shown.changes:
        lines.append("Last changes:")
    for each in shown.changes:
        came = "woken" if each.woken else f"not woken: {each.why}" if each.why else "not woken"
        at = f"{'at the latest ' if each.late else ''}{_when(each.at, now)}"
        because = f" ({'; '.join(each.because)})" if each.because else ""
        lines.append(f"  {at}: became {'true' if each.became else 'false'}{because}; {came}")
    return "\n".join(lines)


def _stands(part: RulePart, now: datetime) -> str:
    if not part.known:
        return f"not known: {part.why}"
    since = f" since {_when(part.since, now)}" if part.since is not None else ""
    following = f"; next look {_when(part.next_look, now)}" if part.next_look is not None else ""
    return f"now {part.value}: {'so' if part.holds else 'not so'}{since}{following}"


def _when(at: datetime, now: datetime) -> str:
    day = theirs(at).date()
    return clock_of(at) if day == theirs(now).date() else f"{day} {clock_of(at)}"


def rule_text(kernel: "Kernel", crud: "SessionCrud", session: str, task: str) -> str:
    """The same for a Heinzel in a chat, whose person may ask for the expression; what others wrote is in a frame."""
    try:
        shown = task_rule(kernel, crud, session, task)
    except HeinzelError as exc:
        return str(exc)
    seen = Memory(kernel, session).read().tasks.get(task)
    outside = seen is not None and (
        any(part.outside for part in seen.parts) or any(why.outside for each in seen.changes for why in each.because)
    )
    return of_others([shown.text]) if outside else shown.text


__all__ = ["NO_RULE", "RuleChange", "RuleLine", "RulePart", "TaskRule", "rule_text", "task_rule"]

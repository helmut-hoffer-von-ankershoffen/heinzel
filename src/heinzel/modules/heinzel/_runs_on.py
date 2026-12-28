"""What a turn tells the Heinzel of itself: its model, version and effort, the way to it, and its Mac (ADR 0227, 0229).

One line goes out with every turn: of a chat, a job, a helper, and one that somebody else's message woke. It is made as
the turn begins, from the very choice the turn runs on, so it is right also a moment after somebody switched. In a chat
it stands behind the newest message and stays there letter for letter, with the time it was true at (`_beside`): so the
AI never reads a talk anew because of it. The newest one counts.

A company may answer with another model than the one that was asked for. Only its answer says so. Then the Heinzel hears
it behind the next tool's result (`NamedAtWork`), and at the latest with its next turn.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._chat_access",
    "heinzel.modules.heinzel._model_names",
    "heinzel.modules.heinzel._this_mac",
    "heinzel.modules.heinzel._turn_activity",
    "heinzel.modules.heinzel._turn_use",
]

import contextlib
import re
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING, Any, Final

from pydantic import JsonValue, ValidationError
from pydantic_ai import RunContext
from pydantic_ai.capabilities import AbstractCapability
from pydantic_ai.messages import ToolCallPart
from pydantic_ai.tools import ToolDefinition

from heinzel import HeinzelError, SessionEvent, UsageEntry
from heinzel.kernel import Effort
from heinzel.modules.heinzel._chat_access import CLAUDE_CODE, key_pays
from heinzel.modules.heinzel._engine import TurnDeps
from heinzel.modules.heinzel._model_names import short, title_of
from heinzel.modules.heinzel._this_mac import in_a_line
from heinzel.modules.heinzel._turn_activity import interactive_turn_id
from heinzel.modules.heinzel._turn_use import paid_by

if TYPE_CHECKING:
    from pydantic_ai.capabilities.abstract import ValidatedToolArgs

    from heinzel.modules.heinzel._levels import LevelChoice
    from heinzel.modules.heinzel._plugin_choice import PluginTurnChoice
    from heinzel.modules.heinzel._session_crud import SessionCrud
    from heinzel.modules.heinzel._session_models import BackendBinding, SessionMessage
    from heinzel.modules.heinzel._turn_use import TurnMeter

BEGINS: Final = "You, this turn: "
"""How the line begins."""
UNKNOWN: Final = "not known"
_NONE: Final = "none, this model takes none"
_RUN: Final = "job.started"
_FAMILIES: Final = frozenset({"fable", "opus", "sonnet", "haiku"})
_FAMILY: Final = re.compile(r"claude-([a-z]+)-\d")
_ALIAS: Final = re.compile(r"\D*")
_DATED: Final = re.compile(r"-(?:\d{8}|\d{4}-\d\d-\d\d|\d\d-\d\d|\d{4}|00\d)(?:-v\d+(?:-\d+)?)?$")
"""What a company puts behind a model's name for one state of it: a date, or a number like 001."""
_LATEST: Final = "-latest"


@dataclass(frozen=True, slots=True)
class RunsOn:
    """What one turn runs on."""

    model: str | None
    """The model hz asks for, as its provider takes it; None when hz leaves that to the provider."""
    title: str = ""
    """Its name for a person."""
    version: str | None = None
    """The exact id its provider names it by; None while nobody has said it."""
    effort: Effort | None = None
    takes_effort: bool | None = None
    """Whether the model takes one; None when nobody knows."""
    access: str = ""
    through: str = ""
    """The way to it and who pays, in words."""
    paid: str = ""
    """`plan` or `api`."""
    answered: bool = False
    """Whether this is the record of an answer, whose version is no memory of an earlier one."""

    @property
    def name(self) -> str:
        """The model for a person, with its number where that is known."""
        return self.title or (title_of(named) if (named := self.version or self.model) else UNKNOWN)

    @property
    def effort_said(self) -> str:
        """How hard it thinks, or that it takes no effort, or that nobody knows."""
        return self.effort or (_NONE if self.takes_effort is False else UNKNOWN)

    @property
    def exactly(self) -> str:
        """Its version, as far as anybody has said it."""
        family = self.model is None or _ALIAS.fullmatch(self.model) is not None  # `sonnet`: its provider picks which
        if self.version is not None:
            return f"{self.version} when it last answered" if family and not self.answered else self.version
        return "version not known until it has answered" if family else f"asked for as {self.model}"

    @property
    def in_words(self) -> str:
        """All of it in one short piece: the model, its version, its effort and the way to it."""
        if self.name == UNKNOWN:
            return f"model {UNKNOWN}, effort {self.effort_said}, through {self.through or UNKNOWN}"
        same = self.version == self.model and self.name.casefold() == str(self.model).casefold()
        version = "" if same else f" ({self.exactly})"
        effort = "it takes no effort" if self.takes_effort is False else f"effort {self.effort_said}"
        return f"{self.name}{version}, {effort}, through {self.through or UNKNOWN}"


def _plain(model: str) -> str:
    """The name without its maker's, in the one way of writing it: `anthropic/claude-opus-5.6` is `claude-opus-5-6`."""
    name = re.sub(r"[.:@]", "-", model.rpartition("/")[2].casefold())
    return name[name.find("claude-") :] if "claude-" in name else name


def another(asked: str | None, named: str | None) -> bool:
    """Whether the model that answered is not the one that was asked for.

    A word without a number (`sonnet`, `acme-large`) stands for whatever its provider runs under it, except that a
    family of Claude stays a family. One of the two names may have a date or `latest` behind it, and nothing else:
    `gpt-6-mini` is not `gpt-6`. A local model asked for without its size (`qwen3`) may answer with it: `qwen3:8b`.
    """
    if not asked or not named or asked == named:
        return False
    one, other = (_plain(each).removesuffix(_LATEST) for each in (asked, named))
    if ":" not in asked and one == _plain(named.partition(":")[0]):
        return False
    if _ALIAS.fullmatch(one):
        family, wanted = _FAMILY.match(other), one.removeprefix("claude-")
        return family is not None and wanted in _FAMILIES and family[1] != wanted
    return one not in {other, _DATED.sub("", other)} and _DATED.sub("", one) != other


def runs_on(binding: "BackendBinding", plugin: "PluginTurnChoice | None", seen: Callable[[], dict[str, str]]) -> RunsOn:
    """What a turn runs on, from the choice it was started with.

    `seen`: which model answered last for each family of Claude Code, which takes `sonnet` and runs the newest.
    """
    named = seen().get(binding.model or "") if binding.backend == CLAUDE_CODE else None
    takes = plugin.offer.thinking is not None if plugin is not None else (True if binding.effort else None)
    return RunsOn(
        model=binding.model,
        title=binding.title or "",
        version=named,
        effort=binding.effort,
        takes_effort=takes,
        access=binding.backend,
        through=_way(binding, plugin),
        paid=paid_by(binding),
    )


def if_known(
    binding: "BackendBinding | None", plugin: "PluginTurnChoice | None", seen: Callable[[], dict[str, str]]
) -> RunsOn | None:
    """The same where the turn says what it is bound to; None where it doesn't."""
    return runs_on(binding, plugin, seen) if binding is not None else None


def would_run_on(choice: "PluginTurnChoice | LevelChoice", seen: Callable[[], dict[str, str]]) -> RunsOn:
    """What the next turn would run on with this choice (`TurnAccess.runs_on`), before anything is started."""
    from heinzel.modules.heinzel._plugin_choice import PluginTurnChoice  # noqa: PLC0415 - only for whoever looks
    from heinzel.modules.heinzel._session_models import BackendBinding  # noqa: PLC0415 - as above

    if not isinstance(choice, PluginTurnChoice):
        on = BackendBinding(backend=CLAUDE_CODE, mode="cli-model", model=choice.model, effort=choice.effort)
        return runs_on(on, None, seen)
    on = BackendBinding(
        backend=choice.source.name,
        mode="api",
        model=choice.offer.id,
        effort=choice.effort,
        title=short(choice.offer.label),
        billing="plan" if choice.source.billing == "plan" else None,
    )
    return runs_on(on, choice, seen)


def _way(binding: "BackendBinding", plugin: "PluginTurnChoice | None") -> str:
    """The way to the AI, and who pays: only as hz knows it, for a plugin need not say either."""
    if binding.backend == CLAUDE_CODE:
        return "Claude Code, your person's plan"
    name = binding.backend
    to = plugin.source.goes_to if plugin is not None else ""
    if to and to.casefold() != name.casefold():
        name = f"{name} ({to})"
    if paid_by(binding) == "plan":
        return f"{name}, your person's plan"
    if plugin is not None and key_pays(plugin.source):
        return f"{name}, paid by use"
    return name


# The turn before ----------------------------------------------------------------------------------------------------


def _jobs_of(events: Iterable[SessionEvent]) -> dict[str, str]:
    """The job each run was of, by the turn of the run."""
    return {
        interactive_turn_id(event.key): str(event.data.get("job_id"))
        for event in events
        if event.kind == _RUN and event.key
    }


def last_answer(crud: "SessionCrud", session: str, events: "list[SessionEvent]", turn: str) -> "SessionMessage | None":
    """The answer before this `turn` of the same work: of the chat, or of the same job. Each has a model of its own."""
    jobs = _jobs_of(events)
    mine = jobs.get(turn)
    for event in reversed(events):
        if event.kind == "message.replied" and event.key not in {None, turn} and jobs.get(event.key or "") == mine:
            with contextlib.suppress(HeinzelError, OSError, ValidationError):
                return crud.read_message(session, event)
            return None
    return None


def as_it_ran(reply: "SessionMessage | None", *, takes_effort: bool | None = None) -> RunsOn | None:
    """What an answer ran on, by its record; None for one from before that was kept.

    `takes_effort`: whether its model takes one, as the start of its turn says. The answer itself only says that none
    was chosen, and that may be so with a model that takes one.
    """
    if reply is None or (binding := reply.backend_binding) is None:
        return None
    used = getattr(reply, "used", None)  # an hz that began before an update may know no such field
    wrote: str | None = getattr(used, "model", None)
    if wrote is None and binding.model is None:
        return None
    return RunsOn(
        model=binding.model,
        title=(binding.title or "") if not another(binding.model, wrote) else "",
        version=wrote,
        effort=binding.effort,
        takes_effort=takes_effort if binding.effort is None else True,
        access=binding.backend,
        through=_way(binding, None),
        paid=paid_by(binding),
        answered=True,
    )


def takes_one(began: "Mapping[str, JsonValue]") -> bool | None:
    """Whether the model takes an effort, as the start of a turn says; None for one from before that was kept."""
    takes = began.get("takes_effort")
    return takes if isinstance(takes, bool) else None


def _changed(now: RunsOn, before: RunsOn) -> bool:
    """Whether something a person could have chosen, or their provider changed, is another thing than before."""
    versions = now.version is not None and before.version is not None and now.version != before.version
    efforts = now.effort != before.effort and UNKNOWN not in {now.effort_said, before.effort_said}
    return (
        versions
        or efforts
        or now.model != before.model
        or (now.access, now.paid) != (before.access, before.paid)
        or another(before.model, before.version)
    )


# The line -----------------------------------------------------------------------------------------------------------


def with_version(now: RunsOn, before: RunsOn | None) -> RunsOn:
    """The same, with the exact version as the provider named it when this model answered last."""
    if now.version is not None or before is None or before.version is None:
        return now
    same = (before.model, before.access) == (now.model, now.access) and not another(before.model, before.version)
    return replace(now, version=before.version) if same else now


def in_parts(now: RunsOn) -> dict[str, str]:
    """The model, its version, its effort and the way to it, each in words."""
    said = {"model": now.name, "version": now.exactly, "effort": now.effort_said}
    return said | {"through": now.through or UNKNOWN}


def line_of(now: RunsOn, before: RunsOn | None = None, mac: str | None = None) -> str:
    """The line for a turn that begins. `before`: what the last turn of the same work ran on."""
    now = with_version(now, before)
    told = f"{BEGINS}{now.in_words}."
    if before is not None and _changed(now, before):
        fell = another(before.model, before.version)
        why = f" (it answered although {title_of(before.model or '')} was asked for)" if fell else ""
        told += f" New since this turn; before: {before.in_words}{why}."
    mac = in_a_line() if mac is None else mac
    return f"{told} Your Mac: {mac}." if mac else told


def told_in(crud: "SessionCrud", session: str, events: "list[SessionEvent]", turn: str, now: RunsOn) -> str:
    """The line for this `turn` of a chat or a job."""
    last = last_answer(crud, session, events, turn)
    before = last.turn_id if last is not None else None
    began = next((each for each in events if each.kind == "interactive.started" and each.key == before), None)
    return line_of(now, as_it_ran(last, takes_effort=takes_one(began.data) if began is not None else None))


# While it works -----------------------------------------------------------------------------------------------------


@dataclass
class NamedAtWork(AbstractCapability[TurnDeps]):
    """Says behind a tool's result which model answers, once its provider has named another one than hz had said."""

    now: RunsOn
    meter: "TurnMeter"
    _said: set[str] = field(default_factory=set[str], init=False)

    async def after_tool_execute(
        self,
        ctx: RunContext[TurnDeps],
        *,
        call: ToolCallPart,
        tool_def: ToolDefinition,
        args: "ValidatedToolArgs",
        result: Any,  # noqa: ANN401 - Pydantic's own word for what a tool gives back
    ) -> Any:  # noqa: ANN401 - as above
        """The result, and behind it the line when there is one to say."""
        del ctx, call, tool_def, args
        return f"{result}\n\n{line}" if isinstance(result, str) and (line := self.line()) else result

    def line(self) -> str:
        """Which model it is by its provider's own name; empty when that was said, or nobody names one."""
        # A meter from before an update doesn't keep the answer's own requests apart from a search's (ADR 0180).
        own: list[UsageEntry] = getattr(self.meter, "own", [])
        named = own[-1].model if own else None
        if named in {None, self.now.version, self.now.model, *self._said} or named is None:
            return ""
        self._said.add(named)
        if another(self.now.model, named):
            return f"{BEGINS}{title_of(named)} ({named}) answers, although {self.now.name} was asked for."
        return f"{BEGINS}{self.now.name}, by its exact name {named}."


__all__ = [
    "BEGINS",
    "NamedAtWork",
    "RunsOn",
    "another",
    "as_it_ran",
    "if_known",
    "in_parts",
    "last_answer",
    "line_of",
    "runs_on",
    "takes_one",
    "told_in",
    "would_run_on",
]

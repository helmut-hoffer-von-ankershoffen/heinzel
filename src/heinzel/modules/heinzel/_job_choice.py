"""What a job runs on, what it would run on with another choice, and whether that costs more (ADR 0227).

One place for the page, the card and the Heinzel's own tool, so that all three say the same. Prices are the list prices
hz has; where it has none, the order of Claude's families decides, and else hz says that it doesn't know. How much
longer a model thinks at an effort nobody can say beforehand, so the numbers for it here are an estimate that only
decides whether hz warns; no person reads them.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._chat_access",
    "heinzel.modules.heinzel._job_turn",
    "heinzel.modules.heinzel._levels",
    "heinzel.modules.heinzel._talk_model",
    "heinzel.modules.heinzel._talk_operations",
]

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Final, cast

from heinzel import HeinzelError
from heinzel.modules.heinzel._chat_access import CLAUDE_CODE
from heinzel.modules.heinzel._job_model import JobModel, instead
from heinzel.modules.heinzel._job_turn import JobTurn, kinds_of, places_of
from heinzel.modules.heinzel._levels import declared_levels
from heinzel.modules.heinzel._model_names import RanOn, seen, short
from heinzel.modules.heinzel._talk_model import named, takes
from heinzel.modules.heinzel._talk_operations import run_of, way_of

if TYPE_CHECKING:
    from heinzel.kernel import Effort
    from heinzel.modules.heinzel._job_models import Access, HeinzelJob
    from heinzel.modules.heinzel._session_crud import SessionCrud
    from heinzel.modules.heinzel._user_chat import UserChatService

_THINKS: Final[dict[str | None, float]] = {"low": 1, "medium": 1.5, None: 1.5, "high": 2, "xhigh": 3, "max": 4}
"""About how much an answer grows with the effort: an estimate, for the warning alone."""
_CLEARLY: Final = 1.6
_A_RUN: Final = (4_000, 20_000, 4_000, 2_000)
"""The words of a middling run: new, read again, kept, written. Only how two models compare comes from it."""
_FAMILIES: Final = ("haiku", "sonnet", "opus", "fable")
SAID: Final = "job.instead"
"""The record that a report has said why its job runs on something else; once for each such pair."""


@dataclass(frozen=True, slots=True)
class Weighed:
    """How a choice compares with what the job runs on now."""

    more: bool
    """Whether it costs more at all, as far as hz can tell; also when it can't."""
    clearly: bool
    line: str
    """What a person reads before they save; empty where it is not more."""


def turn_of(job: "HeinzelJob", access: "Access") -> JobTurn:
    """A run of this job as far as the choice of its model needs one; nothing starts with it."""
    return JobTurn(
        "",
        cast("Any", None),
        kinds_of(access),
        job.job_id,
        thinking=getattr(job, "thinking", None),
        places=places_of(access),
        runs_on=getattr(job, "runs_on", None),
    )


class JobChoices:
    """The models one Heinzel's jobs can run on, asked of its AI once."""

    def __init__(self, chat: "UserChatService", crud: "SessionCrud", session: str, may: "Access") -> None:
        """`may`: what the Heinzel may use, for a job that reads needs another model than one that doesn't.

        Raises:
            HeinzelError: If no Heinzel can work on its AI.
        """
        self._chat, self._crud, self._session, self._may = chat, crud, session, may
        self.access, self.company, self.offers = way_of(chat, session)

    def runs(self, job: "HeinzelJob") -> RanOn | None:
        """What a run of this job would run on now.

        Raises:
            HeinzelError: If none can start.
        """
        plugin, level = self._chat.for_a_turn(self._session, turn_of(job, self._may), talk=False)
        if (choice := plugin or level) is None:
            self._chat.selected(self._session)  # says which AI it is that no Heinzel can work with
        return run_of(choice, self.offers) if choice is not None else None

    def instead(self, job: "HeinzelJob") -> str:
        """Why it runs on something else than somebody chose for it; empty when it does not."""
        return instead(getattr(job, "runs_on", None), self.access, self.runs(job))

    def chosen(self, model: str | None, effort: "Effort | None") -> JobModel | None:
        """The choice of a person or a Heinzel, by the names of this AI; None where nothing is named.

        Raises:
            HeinzelError: If this AI has no such model, or the model doesn't take the effort.
        """
        if not model and effort is None:
            return None
        if not self.offers:
            msg = "This AI names no models, so there is none to choose here"
            raise HeinzelError(msg)
        offer = named(self.offers, model) if model else None
        if offer is not None and effort is not None:
            takes(offer, effort)
        return JobModel(
            model=offer.id if offer is not None else None,
            effort=effort,
            access=self.access,
            title=short(offer.label) if offer is not None else "",
        )

    def kept(self, job: "HeinzelJob") -> str | None:
        """The model an effort alone goes with: the one the job runs on now, where a choice for this job brought it.

        None where hz chooses the model: it goes on choosing, and an effort alone changes nothing about which one.
        """
        chosen: JobModel | None = getattr(job, "runs_on", None)
        named = chosen.model if chosen is not None and chosen.access in {None, self.access} else None
        if named is None and getattr(job, "thinking", None) is None:
            return None
        now = self.runs(job)
        return now.model if now is not None else named

    def with_effort(self, job: "HeinzelJob", effort: "Effort") -> JobModel:
        """The choice of a job where only the effort is said: what it runs on now stays, whoever chose that.

        Raises:
            HeinzelError: If that model doesn't take the effort.
        """
        return self.chosen(self.kept(job), effort) or JobModel(effort=effort, access=self.access)

    def by_hand_only(self, chosen: JobModel) -> str:
        """What of this choice no Heinzel makes by itself, in words; empty when it may."""
        marked = self._marked()
        if chosen.model is not None and marked and chosen.model not in marked:
            return chosen.title or chosen.model
        return "an effort above High" if chosen.effort in {"xhigh", "max"} else ""

    def _marked(self) -> frozenset[str]:
        if self.access == CLAUDE_CODE:
            from heinzel.kernel._claude_code import LEVEL_MODELS  # noqa: PLC0415 - Claude Code's levels only on its path

            return frozenset(LEVEL_MODELS.values())
        return frozenset(declared_levels(self.offers).values())

    # What it costs ----------------------------------------------------------------------------------------------------

    def weigh(self, now: RanOn | None, then: RanOn | None) -> Weighed:
        """Whether `then` costs more than `now` for the same work."""
        if then is None:
            return Weighed(more=True, clearly=False, line="")
        if now is None:
            line = "hz can't tell what the job runs on now, so it can't say whether this costs more."
            return Weighed(more=True, clearly=True, line=line)
        longer = _THINKS[then.effort] / _THINKS[now.effort]
        if (times := self._times(now.model, then.model)) is None:
            line = f"hz has no price for {then.title}, so it can't say whether this costs more than {now.title}."
            return Weighed(more=True, clearly=True, line=line)
        more, clearly = times * longer > 1, times * longer >= _CLEARLY
        if not clearly:
            return Weighed(more, clearly, "This job will cost a little more than now." if more else "")
        said = list[str]()
        if times > 1:
            known = self._price(now.model) and self._price(then.model)
            about = f"about {times:.0f} times as much as" if known and times >= 2 else "clearly more than"  # noqa: PLR2004
            said.append(f"{then.title} costs {about} {now.title} for the same work.")
        if longer > 1 and then.effort_title:
            said.append(f"At “{then.effort_title}” it thinks longer in each run, and that costs more.")
        return Weighed(more, clearly, " ".join(["This job will cost clearly more than now.", *said]))

    def _times(self, now: str, then: str) -> float | None:
        """How many times as much the second model costs as the first; None when nobody knows."""
        if now == then:
            return 1
        if (one := self._price(now)) and (other := self._price(then)):
            return other / one
        ranks = [
            next((at for at, name in enumerate(_FAMILIES) if name in each.casefold()), None) for each in (now, then)
        ]
        if None in ranks:
            return None
        return 2.0 ** (cast("int", ranks[1]) - cast("int", ranks[0]))

    def _price(self, model: str) -> float | None:
        from heinzel.services.ai._spent import price_of_counts  # noqa: PLC0415 - a heavy import, only for a comparison

        if self.access == CLAUDE_CODE:
            folder = self._chat.names_kept
            exact = seen(folder).get(model) if folder is not None else None
            return price_of_counts(exact, "anthropic", *_A_RUN) if exact is not None else None
        source = self._chat.source_of(self.access) if self.access is not None else None
        return price_of_counts(model, source.prices, *_A_RUN) if source is not None else None


def effort_on(
    chat: "UserChatService", crud: "SessionCrud", session: str, job: "HeinzelJob", effort: "Effort"
) -> JobModel:
    """The choice of a job of this Heinzel once only its effort changes, for a card that has no AI at hand.

    Raises:
        HeinzelError: If no Heinzel can work on its AI, or the model of the job doesn't take the effort.
    """
    from heinzel.modules.heinzel._job_journal import JobJournal  # noqa: PLC0415 - the journal asks this for its cards

    return JobChoices(chat, crud, session, JobJournal(crud).access(session)).with_effort(job, effort)


def told_instead(crud: "SessionCrud", session: str, job: "HeinzelJob", line: str) -> bool:
    """Whether a report of this job has said this already."""
    events = crud.repository.control_read(session).events
    newest = next((e for e in reversed(events) if e.kind == SAID and e.data.get("job_id") == job.job_id), None)
    return newest is not None and newest.data.get("line") == line


def keep_told(crud: "SessionCrud", session: str, job: "HeinzelJob", line: str) -> None:
    """Remember that a report has said it, so that the next ones don't."""
    with crud.repository.control_writer(session) as writer:
        writer.append(SAID, data={"job_id": job.job_id, "line": line})


def said_instead(chat: "UserChatService", crud: "SessionCrud", session: str, job: "HeinzelJob", may: "Access") -> str:
    """What the report of this run says about its model, once; a run never fails for it."""
    if getattr(job, "runs_on", None) is None:
        return ""
    try:
        line = JobChoices(chat, crud, session, may).instead(job)
    except HeinzelError:
        return ""
    return "" if not line or told_instead(crud, session, job, line) else line


__all__ = ["SAID", "JobChoices", "Weighed", "effort_on", "keep_told", "said_instead", "told_instead", "turn_of"]

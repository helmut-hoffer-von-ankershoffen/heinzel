"""What a job runs on, what it would run on with another choice, and whether that costs more (ADR 0227).

One place for the page, the card and the Heinzel's own tool, so that all three say the same. Prices are the list prices
hz has; where it has none, the order of Claude's families decides, and else hz says that it doesn't know. How much
longer a model thinks at an effort nobody can say beforehand, so the numbers for it here are an estimate that only
decides whether hz warns; no person reads them.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._chat_access",
    "heinzel.modules.heinzel._job_again",
    "heinzel.modules.heinzel._job_kept",
    "heinzel.modules.heinzel._job_turn",
    "heinzel.modules.heinzel._levels",
    "heinzel.modules.heinzel._model_versions",
    "heinzel.modules.heinzel._talk_model",
    "heinzel.modules.heinzel._talk_operations",
]

from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Any, Final, cast

from heinzel import HeinzelError
from heinzel.modules.heinzel._chat_access import CLAUDE_CODE
from heinzel.modules.heinzel._job_again import language_for
from heinzel.modules.heinzel._job_kept import another_one, before_records, keep, last, pinned
from heinzel.modules.heinzel._job_model import JobModel, answered_by, given, instead, nearest, same_version
from heinzel.modules.heinzel._job_turn import JobTurn, kinds_of, places_of
from heinzel.modules.heinzel._levels import declared_levels
from heinzel.modules.heinzel._model_names import RanOn, ran_on, seen, short, title_of
from heinzel.modules.heinzel._model_versions import (
    FAMILIES,
    another,
    answers,
    by_version,
    claude_job_offers,
    gone,
    version_of,
)
from heinzel.modules.heinzel._talk_model import named, takes
from heinzel.modules.heinzel._talk_operations import way_of

if TYPE_CHECKING:
    from heinzel.kernel import Effort
    from heinzel.modules.heinzel._job_models import Access, HeinzelJob
    from heinzel.modules.heinzel._session_crud import SessionCrud
    from heinzel.modules.heinzel._session_models import BackendBinding
    from heinzel.modules.heinzel._user_chat import UserChatService

_THINKS: Final[dict[str | None, float]] = {"low": 1, "medium": 1.5, None: 1.5, "high": 2, "xhigh": 3, "max": 4}
"""About how much an answer grows with the effort: an estimate, for the warning alone."""
_CLEARLY: Final = 1.6
_A_RUN: Final = (4_000, 20_000, 4_000, 2_000)
"""The words of a middling run: new, read again, kept, written. Only how two models compare comes from it."""
SAID: Final = "job.instead"
"""The record that a report has said why its job runs on something else; once for each such pair."""


@dataclass(frozen=True, slots=True)
class Weighed:
    """How a choice compares with what the job runs on now."""

    more: bool
    """Whether it costs more at all, as far as hz can tell; also when it can't."""
    clearly: bool
    line: str
    """What a person reads before they save; empty where it is not more, and no other model answers."""


def turn_of(job: "HeinzelJob", access: "Access", runs_on: JobModel | None) -> JobTurn:
    """A run of this job as far as the choice of its model needs one, on `runs_on`; nothing starts with it."""
    return JobTurn(
        "",
        cast("Any", None),
        kinds_of(access),
        job.job_id,
        thinking=getattr(job, "thinking", None),
        places=places_of(access),
        runs_on=runs_on,
    )


class JobChoices:
    """The models one Heinzel's jobs can run on, asked of its AI once."""

    def __init__(
        self,
        chat: "UserChatService",
        crud: "SessionCrud",
        session: str,
        may: "Access",
        about: "HeinzelJob | None" = None,
    ) -> None:
        """`may`: what the Heinzel may use, for a job that reads needs another model than one that doesn't.

        `about`: the job it is about; the version it is held to stands among `offers`, too.

        Raises:
            HeinzelError: If no Heinzel can work on its AI.
        """
        self._chat, self._crud, self._session, self._may = chat, crud, session, may
        self.access, self.company, self.offers = way_of(chat, session)
        self._events = crud.repository.control_read(session).events
        folder = chat.names_kept
        self._answers = answers(folder, self.access)
        if self.access == CLAUDE_CODE and by_version():
            held = self._given(about) if about is not None else None
            mine = held.model if held is not None and held.access in {None, self.access} else None
            self.offers = claude_job_offers(folder, CLAUDE_CODE, mine)
        else:
            away = gone(folder, self.access)
            self.offers = [each for each in self.offers if each.id not in away]

    def pinned(self, job: "HeinzelJob") -> JobModel | None:
        """What was chosen for the job, with the version its first run brought (`_job_kept`)."""
        return pinned(self._events, job, self.access)

    def _given(self, job: "HeinzelJob") -> JobModel | None:
        """The same, or the exact model the Heinzel has."""
        return given(self.pinned(job), self._crud.intelligence(self._session)[0].model, self.access)

    def runs(self, job: "HeinzelJob") -> RanOn | None:
        """What a run of this job would run on now: the model that answers, also where hz asks for another one.

        Raises:
            HeinzelError: If none can start, or hz can't tell now whether the model is still there.
        """
        return self._answering(self._asks(job))

    def _answering(self, wants: "tuple[str, RanOn] | None") -> RanOn | None:
        """What really does the work: the AI may have answered with another model the last time."""
        if wants is None:
            return None
        name, asked = wants
        got = self._answers.get(name)
        if got is None or not another(name, got):
            return asked
        offer = next((each for each in self.offers if version_of(each.id) == version_of(got)), None)
        return ran_on(got, short(offer.label if offer is not None else title_of(got)), asked.effort)

    def asks(self, job: "HeinzelJob") -> RanOn | None:
        """What hz would ask for in a run of this job now.

        Raises:
            HeinzelError: As `runs`.
        """
        wants = self._asks(job)
        return wants[1] if wants is not None else None

    def _asks(self, job: "HeinzelJob") -> tuple[str, RanOn] | None:
        """The same, and before it the name hz asks for it by, which may be that of its family.

        Raises:
            HeinzelError: As `runs`.
        """
        turn = turn_of(job, self._may, self.pinned(job))
        plugin, level = self._chat.for_a_turn(self._session, turn, talk=False)
        if (choice := plugin or level) is None:
            self._chat.selected(self._session)  # says which AI it is that no Heinzel can work with
            return None
        offered = getattr(choice, "offer", None)  # of a plugin; the other kind has the bare id
        model: str | None = offered.id if offered is not None else getattr(choice, "model", None)
        if model is None:
            return None
        offer = offered or next((each for each in self.offers if model == each.id or model in each.aliases), None)
        if offer is None:
            return model, ran_on(model, title_of(model), choice.effort)
        return model, ran_on(offer.id, short(offer.label), choice.effort)

    def instead(self, job: "HeinzelJob", language: str = "") -> str:
        """Why it runs on something else than it was given, or than the last time; empty when it does not."""
        wants, chosen = self._asks(job), self._given(job)
        asked, now = wants[1] if wants is not None else None, self._answering(wants)
        here = chosen is None or chosen.access in {None, self.access}
        as_chosen = chosen is None or chosen.model is None or asked is None or same_version(chosen.model, asked.model)
        if here and asked is not None and now is not None and now != asked:
            was = asked.model if as_chosen or chosen is None else chosen.model or asked.model
            lost = "" if as_chosen or chosen is None else short(chosen.title or title_of(was))
            dearer = (self._times(was, now.model) or 0) >= _CLEARLY
            return answered_by(asked, now, lost=lost, dearer=dearer, language=language)
        if chosen is None or chosen.model is None:
            before = last(self._events, job, self.access) or before_records(
                self._crud, self._session, self._events, job, self.access
            )
            by_hz = another_one(before, now, language)
            return by_hz or instead(chosen, self.access, now, language=language)
        dearer = now is not None and (self._times(chosen.model, now.model) or 0) >= _CLEARLY
        there = nearest(chosen, self.offers, declared_levels(self.offers))
        lower = there is not None and there.how == "lower"
        return instead(chosen, self.access, now, dearer=dearer, lower=lower, language=language)

    def chosen(self, model: str | None, effort: "Effort | None", why: str = "") -> JobModel | None:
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
            tier=offer.level if offer is not None else None,
            why=why,
        )

    def kept(self, job: "HeinzelJob") -> str | None:
        """The model an effort alone goes with: the one the job runs on now, where a choice for this job brought it.

        None where hz chooses the model: it goes on choosing, and an effort alone changes nothing about which one.
        """
        chosen: JobModel | None = getattr(job, "runs_on", None)
        named = chosen.model if chosen is not None and chosen.access in {None, self.access} else None
        if named is None and getattr(job, "thinking", None) is None:
            return None
        now = self.asks(job)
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
        if chosen.model is not None and marked and version_of(chosen.model).family not in marked:
            return chosen.title or chosen.model
        return "an effort above High" if chosen.effort in {"xhigh", "max"} else ""

    def _marked(self) -> frozenset[str]:
        """The families this AI marks for its levels, also in another version."""
        if self.access == CLAUDE_CODE:
            from heinzel.kernel._claude_code import LEVEL_MODELS  # noqa: PLC0415 - Claude Code's levels only on its path

            return frozenset(LEVEL_MODELS.values())  # which are the names of the families
        return frozenset(version_of(each).family for each in declared_levels(self.offers).values())

    # What it costs ----------------------------------------------------------------------------------------------------

    def compared(self, now: RanOn | None, after: "HeinzelJob") -> tuple[RanOn | None, Weighed]:
        """What the job would run on as `after`, and how that compares with `now`.

        A card names the model that is asked for. Where another one answers for it, the line says so first.

        Raises:
            HeinzelError: As `runs`.
        """
        then, asked = self.runs(after), self.asks(after)
        weighed = self.weigh(now, then)
        if then is None or asked is None or not another(asked.model, then.model):
            return then, weighed
        answers_it = f"{then.title} answers when hz asks for {asked.title}."
        return then, replace(weighed, line=" ".join(filter(None, [answers_it, weighed.line])))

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
            next((at for at, name in enumerate(FAMILIES) if name in each.casefold()), None) for each in (now, then)
        ]
        if None in ranks:
            return None
        return 2.0 ** (cast("int", ranks[1]) - cast("int", ranks[0]))

    def _price(self, model: str) -> float | None:
        from heinzel.services.ai._spent import price_of_counts  # noqa: PLC0415 - a heavy import, only for a comparison

        if self.access == CLAUDE_CODE:
            folder = self._chat.names_kept
            known = seen(folder) if folder is not None else {}
            exact = model if version_of(model).number else known.get(model)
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

    return JobChoices(chat, crud, session, JobJournal(crud).access(session), job).with_effort(job, effort)


def told_instead(crud: "SessionCrud", session: str, job: "HeinzelJob", line: str) -> bool:
    """Whether a report of this job has said this already."""
    events = crud.repository.control_read(session).events
    newest = next((e for e in reversed(events) if e.kind == SAID and e.data.get("job_id") == job.job_id), None)
    return newest is not None and newest.data.get("line") == line


class RunSays:
    """What the report of a run says about its model, once; a run never fails for it.

    It is asked when the report is written: only then hz knows for sure which version has answered.
    """

    def __init__(  # noqa: PLR0913, PLR0917 - the run, and what is known about it
        self, chat: "UserChatService", crud: "SessionCrud", session: str, job: "HeinzelJob", may: "Access", run: str
    ) -> None:
        """`run`: its records name it, so those of a run on a trigger can be left out for an agent (`_rule_marks`)."""
        self._chat, self._crud, self._session, self._job, self._may, self._run = chat, crud, session, job, may, run
        self._line: str | None = None

    def __call__(self) -> str:
        """The sentence, in the language the person writes; empty where there is nothing to say, or it was said."""
        if self._line is None:
            try:
                choices = JobChoices(self._chat, self._crud, self._session, self._may, self._job)
                line = choices.instead(self._job, language_for(self._crud, self._session, self._job))
            except HeinzelError:
                line = ""
            self._line = "" if not line or told_instead(self._crud, self._session, self._job, line) else line
        return self._line

    def keep(self, binding: "BackendBinding | None", ran: RanOn | None, *, done: bool) -> None:
        """Remember what the run went on, and that its report has said what it had to say.

        Not of a run that failed: its report may never have reached anybody, and the next one says it again.
        """
        if not done:
            return
        if ran is not None:
            backend = binding.backend if binding is not None else None
            keep(self._crud, self._session, self._job, backend, ran, run=self._run)
        if self._line:
            with self._crud.repository.control_writer(self._session) as writer:
                writer.append(SAID, data={"job_id": self._job.job_id, "line": self._line, "run_id": self._run})


__all__ = ["SAID", "JobChoices", "RunSays", "Weighed", "effort_on", "told_instead", "turn_of"]

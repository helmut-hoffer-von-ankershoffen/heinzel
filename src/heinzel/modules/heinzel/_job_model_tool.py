"""The tool with which a person has one job done by another model: “do this one with Opus, high effort” (ADR 0227).

What the person names counts at once, with an Undo. A Heinzel that finds by itself that a job needs more asks with a
card, and a choice that costs no more than now counts at once either way. The models and efforts that only a person
chooses always wait on a card, and there is none unless the person spoke of them: no reading of a message is sure
enough to let the dearest run in every run from now on. Once somebody else's words are in the chat, each of them waits
on a card.

What a word about the model or the effort makes of a job and of a card that waits stands in one table, in
`_job_model_rule`: an effort alone changes only the effort of what the job runs on now.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._job_choice",
    "heinzel.modules.heinzel._job_fields",
    "heinzel.modules.heinzel._job_model_rule",
    "heinzel.modules.heinzel._job_named",
    "heinzel.modules.heinzel._said_changes",
    "heinzel.modules.heinzel._user_chat",
]

from dataclasses import dataclass
from functools import partial
from typing import TYPE_CHECKING, Final, get_args

from pydantic import ConfigDict, Field, JsonValue, ValidationError

from heinzel import HeinzelError
from heinzel.kernel import Effort
from heinzel.modules.heinzel._change_models import MAX_WHY, Author
from heinzel.modules.heinzel._job_choice import JobChoices
from heinzel.modules.heinzel._job_fields import different
from heinzel.modules.heinzel._job_model import JobModel, in_words, one_of_both, words_in
from heinzel.modules.heinzel._job_model_rule import OnTheCard, card_after, is_theirs, keep_whose, meant
from heinzel.modules.heinzel._job_named import mentions, names_effort, names_model
from heinzel.modules.heinzel._said_changes import one_press
from heinzel.modules.heinzel._user_chat import UserChatService
from heinzel.spec._model import BaseModel

if TYPE_CHECKING:
    from collections.abc import Callable

    from heinzel import Kernel
    from heinzel.modules.heinzel._crew import Crew
    from heinzel.modules.heinzel._crew_words import Stand
    from heinzel.modules.heinzel._job_choice import Weighed
    from heinzel.modules.heinzel._job_journal import JobJournal
    from heinzel.modules.heinzel._job_model_rule import After, Meant
    from heinzel.modules.heinzel._job_models import HeinzelAsk, HeinzelJob
    from heinzel.modules.heinzel._model_names import RanOn
    from heinzel.modules.heinzel._other_heinzels import Living

NAME: Final = "job_model"
_CHOICE: Final = frozenset({"runs_on", "thinking"})
"""The fields of a job that say what it runs on."""


class _Asked(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(default="", max_length=100)
    job: str = Field(default="", max_length=200)
    model: str | None = Field(default=None, max_length=100)
    effort: Effort | None = None
    why: str = Field(default="", max_length=MAX_WHY)


@dataclass(frozen=True, slots=True)
class _About:
    """One call: the job it is about, what that runs on now, and what it could run on."""

    asked: _Asked
    one: "Living"
    job: "HeinzelJob"
    now: "RanOn | None"
    choices: JobChoices


class JobModelTool:
    """The tool of one turn."""

    def __init__(  # noqa: PLR0913 - whose turn it is, what it heard, and who says what was done
        self,
        journal: "JobJournal",
        session: str,
        kernel: "Kernel | None",
        crew: "Crew",
        *,
        turn: str | None,
        message: str,
        heard: "Callable[[], bool]",
        itself: "Callable[[str], bool]",
        done: "Callable[[str, Stand], str]",
    ) -> None:
        """`message`: what the person has just written themselves; `heard`: whether anybody else's words are here.

        `itself`: whether a name is that of the Heinzel of this chat; `done`: notes a change that counts, and says it.
        """
        self._journal, self._session, self._kernel, self._crew, self._turn = journal, session, kernel, crew, turn
        self._message, self._heard, self._itself, self._done = message.strip(), heard, itself, done

    @property
    def names(self) -> frozenset[str]:
        """The tools this turn has."""
        return frozenset({NAME}) if self._kernel is not None else frozenset()

    def knows(self, name: str) -> bool:
        """Whether it is one of `names`, also written like the other tools of a turn, `job:model`."""
        return name.replace(":", "_") in self.names

    def schemas(self) -> list[dict[str, JsonValue]]:
        """How the model sees it."""
        if self._kernel is None:
            return []
        efforts: list[JsonValue] = [*get_args(Effort)]
        properties: dict[str, JsonValue] = {
            "name": {"type": "string", "description": "Whose job: what the person calls it. Leave it out for yours."},
            "job": {"type": "string", "description": "The job by its title, if it has more than one."},
            "model": {"type": "string", "description": "The model they named, like “opus”; leave it out if none."},
            "effort": {"type": "string", "enum": efforts, "description": "Only if they spoke of how hard it thinks."},
            "why": {"type": "string", "maxLength": MAX_WHY, "description": "Why, in one short sentence."},
        }
        return [
            {
                "name": NAME,
                "description": "Which model does one job and how hard it thinks there, in every run from now on: for "
                "“do this one with Opus, high effort” or “Haiku is enough for the weather”. The job has to be there "
                "already; for a new one make it first. An effort alone keeps the model the job runs on; another model "
                "alone keeps the effort, where it takes that one. What your person named counts at once; "
                "what you find better "
                "yourself and costs more stands on a card, and so do the dearest models and an effort above high. "
                "For quick, normal and thorough, or for hz to choose again, use `thinking` of heinzel_change; for "
                "your answers here, think_change. With no model and no effort it says what the job runs on and what "
                "there is.",
                "schema": {"type": "object", "properties": properties, "additionalProperties": False},
            }
        ]

    def dispatch(self, name: str, arguments: dict[str, JsonValue]) -> str:
        """Change it, ask for it, or say how it stands.

        Raises:
            HeinzelError: If there is no such job or model, or only a person chooses it; the text is for the model.
        """
        if not self.knows(name) or self._kernel is None:
            msg = "This turn has no such tool"
            raise HeinzelError(msg)
        try:
            asked = _Asked.model_validate({key: value for key, value in arguments.items() if value is not None})
        except ValidationError as exc:
            wrong = "; ".join(f"{'.'.join(map(str, each['loc']))}: {each['msg']}" for each in exc.errors()[:3])
            msg = f"This does not fit: {wrong}"
            raise HeinzelError(msg) from None
        one = self._whose(asked)
        job = self._crew.others.which(one, asked.job, whole=False)[0].job
        chat = self._kernel.resolve(UserChatService)
        choices = JobChoices(chat, self._journal.crud, one.session, self._journal.access(one.session), job)
        now = choices.runs(job)
        if (new := self._their_words(choices, choices.chosen(asked.model, asked.effort))) is None:
            there = "; ".join(f"{each.label} ({', '.join(each.efforts) or 'no effort'})" for each in choices.offers)
            runs = f"It runs on {now.title}, {now.effort_title or 'its usual effort'}. " if now is not None else ""
            return f"{runs}There are: {there or 'no others'}."
        wants = meant(choices, job, new, names_the_model=self._speaks_of_the_model(choices, new))
        after = job.model_copy(update=one_of_both({"runs_on": wants.whole})) if wants.whole is not None else job
        spoken = self._spoken_of(choices, wants.said)
        if after != job and not spoken and (only := choices.by_hand_only(wants.said)):
            msg = (
                f"Only your person chooses {only} for a job: in their own words here, or on the page of the job. By "
                "yourself take no more than high, and none of the dearest models. Say so if it matters to them"
            )
            raise HeinzelError(msg)
        then, weighed = choices.compared(now, after)
        dearest = then is not None and choices.by_hand_only(JobModel(model=then.model, effort=then.effort))
        dear = choices.by_hand_only(wants.said) or (weighed.more and dearest)
        named = self._named(choices, wants.said)
        it = _About(asked, one, job, now, choices)
        # Where the job stays as it is, only their card may follow; a stranger's words are no reason against that.
        may = after == job or (bool(self._message) and not self._heard())
        if may and (after == job or (not dear and (named or not weighed.more))):
            return self._at_once(it, wants, after, weighed, theirs=spoken, plain=named)
        return self._on_a_card(it, wants, theirs=spoken)

    # What becomes of the job and of the card that waits: the table in `_job_model_rule` ------------------------------

    def _at_once(  # noqa: PLR0913 - the change, what it costs, and how it was said
        self, it: _About, wants: "Meant", after: "HeinzelJob", weighed: "Weighed", *, theirs: bool, plain: bool
    ) -> str:
        """Change the job, where anything of it changes, and let the card that waits follow.

        Raises:
            HeinzelError: If neither changes.
        """
        card = self._on_the_card(it, wants)
        fate = card_after(card, wants, counts=True, theirs=theirs, plain=plain)
        if after == it.job:
            if card is None or not (follows := self._follow(it, card, fate, wants.said)):
                raise HeinzelError(_so_already(it, wants.said))
            return f"{_so_already(it, wants.said)}, and nothing changes there.{follows} Say so in one short sentence."
        before, author = self._crew.stand(it.one.session), Author("heinzel", it.asked.why, self._turn)
        fields = {name: getattr(after, name) for name in _CHOICE}
        self._journal.update(it.one.session, it.job.job_id, fields, author, saw=it.job)
        try:
            follows = self._follow(it, card, fate, wants.said) if card is not None else ""
        except HeinzelError as exc:  # the change counts by now, so it must not sound like none
            follows = f" The card that waits stays as it was: {exc}."
        return f"{self._done(it.one.session, before)}{_cost(weighed)}{follows}"

    def _follow(self, it: _About, card: OnTheCard, fate: "After", said: JobModel) -> str:
        """Bring the card that waits in line with what counts now, and say what became of it; empty: it stays."""
        if fate == "goes":
            self._take_back(it)
            return (
                f" The card for {in_words(card.chosen) if card.chosen else 'another one'} is gone, for this answers it."
            )
        if fate != "joins":
            return ""
        try:
            both = _joined(it, card, said)
        except HeinzelError:  # the model doesn't take that effort
            return self._follow(it, card, "goes", said) if said.effort is None else ""
        self._ask(it, both, theirs=True)
        return f" The card for {in_words(both)} still waits for a press: say that too, in one short sentence."

    def _on_a_card(self, it: _About, wants: "Meant", *, theirs: bool) -> str:
        """Ask for it on a card, beside or instead of what waits there.

        Raises:
            HeinzelError: If the person's own question waits, and this is only the Heinzel's idea.
        """
        card, chosen = self._on_the_card(it, wants), wants.whole or wants.said
        fate = card_after(card, wants, counts=False, theirs=theirs, plain=False)
        if card is not None and fate == "refused":
            msg = (
                f"The question of your person about {in_words(card.chosen)} still waits on a card, so nothing of your "
                "own takes its place. Say in one short sentence what you would choose, if it matters"
            )
            raise HeinzelError(msg)
        if card is not None and fate == "joins":
            chosen = _joined(it, card, wants.said)
        self._ask(it, chosen, theirs=theirs)
        _, weighed = it.choices.compared(it.now, it.job.model_copy(update=one_of_both({"runs_on": chosen})))
        whose = "your job" if it.one.session == self._session else f"the job of {it.asked.name}"
        would = f"From its next run on {whose} would run on {in_words(chosen)}"
        return f"This stands on a card right below your answer. {one_press(would)}{_cost(weighed)}"

    def _whose(self, asked: _Asked) -> "Living":
        if not self._itself(asked.name):
            return self._crew.others.named(asked.name, asked.job)
        if (own := self._crew.others.one(self._session)) is None:
            msg = "Your own records can't be read; your page in the app says what is damaged"
            raise HeinzelError(msg)
        return own

    def _their_words(self, choices: JobChoices, chosen: JobModel | None) -> JobModel | None:
        """The choice without what the Heinzel added to the one thing its person has named."""
        if chosen is None or chosen.model is None or chosen.effort is None:
            return chosen
        model = self._speaks_of_the_model(choices, chosen)
        effort = mentions(self._message, chosen.effort)
        if model is effort:
            return chosen
        return choices.chosen(chosen.model, None) if model else choices.chosen(None, chosen.effort)

    def _waiting(self, it: _About) -> "tuple[HeinzelAsk, HeinzelJob] | None":
        """The card of this chat with other words for this job, and the job as it would be."""
        for ask in self._journal.standing(self._session).asks:
            other = ask.other
            if (
                other is not None
                and other.job is not None
                and (other.session_id, other.job_id) == (it.one.session, it.job.job_id)
            ):
                return ask, other.job
        return None

    def _on_the_card(self, it: _About, wants: "Meant") -> OnTheCard | None:
        """The choice on the card that waits, if it asks for another one than the job has."""
        waits = self._waiting(it)
        if waits is None or not _CHOICE & set(different(it.job, waits[1])):
            return None
        on, said, now = (
            waits[1].runs_on,
            wants.said,
            asks.model if (asks := it.choices.asks(it.job)) is not None else None,
        )
        if on is not None:
            model = on.model or now
        else:  # a simple choice for the job of another Heinzel
            model = then.model if (then := it.choices.asks(waits[1])) is not None else None
        # What this AI doesn't have can't be asked for any more, so such a card is not brought in line.
        offered = on is not None and (on.model is None or any(each.id == on.model for each in it.choices.offers))
        here = offered and on is not None and on.access in {None, it.choices.access}
        return OnTheCard(
            on,
            theirs=here and is_theirs(self._journal.crud, self._session, it.one.session, it.job.job_id, on),
            another_model=model != now,
            just_that=on is not None and on == wants.whole,
            effort_alone=on is not None and on.effort is not None and model == now,
            same_model_again=on is not None and said.effort is None and said.model == on.model,
        )

    def _ask(self, it: _About, chosen: JobModel, *, theirs: bool) -> None:
        """Put the choice on the card for this job, with what else stands there, and note whose it is."""
        itself, fields = it.one.session == self._session, one_of_both({"runs_on": chosen})
        self._crew.others.propose(
            it.asked.name, it.job.job_id, fields, None, None, after_reading=self._heard(), itself=itself
        )
        keep_whose(self._journal.crud, self._session, it.one.session, it.job.job_id, chosen, theirs=theirs)

    def _take_back(self, it: _About) -> None:
        """Take the choice off the card, for the person has just answered it; what else it asks for goes on waiting."""
        if (waits := self._waiting(it)) is None or (other := waits[0].other) is None:
            return
        ask, wanted = waits
        now = next(each.job for each in self._journal.jobs(it.one.session) if each.job.job_id == it.job.job_id)
        propose = partial(
            self._crew.others.propose,
            it.asked.name,
            it.job.job_id,
            after_reading=ask.after_reading,
            itself=it.one.session == self._session,
        )
        if set(different(now, wanted)) - _CHOICE:
            propose({name: getattr(now, name) for name in _CHOICE}, None, None)
            return
        self._journal.answer(self._session, ask.ask_id, ask.digest, yes=False)
        if other.state is not None:
            propose({}, None, other.state, until=other.until)

    @staticmethod
    def _words(choices: JobChoices, chosen: JobModel) -> frozenset[str]:
        offer = next((each for each in choices.offers if each.id == chosen.model), None)
        return words_in(offer, choices.offers) if offer is not None else frozenset()

    def _named(self, choices: JobChoices, chosen: JobModel) -> bool:
        """Whether the person wishes for all of the choice in their own message."""
        offers = [each for each in choices.offers if chosen.model in {None, each.id}]
        wished = [words for each in offers if (words := self._wished(choices, JobModel(model=each.id)))]
        if chosen.model is not None and not wished:
            return False
        return chosen.effort is None or names_effort(self._message, chosen.effort, frozenset[str]().union(*wished))

    def _wished(self, choices: JobChoices, one: JobModel) -> frozenset[str]:
        """The words of a model where the person wishes for it, else none."""
        words = self._words(choices, one)
        return words if names_model(self._message, words) else frozenset()

    def _speaks_of_the_model(self, choices: JobChoices, chosen: JobModel) -> bool:
        return chosen.model is not None and any(mentions(self._message, e) for e in self._words(choices, chosen))

    def _spoken_of(self, choices: JobChoices, chosen: JobModel) -> bool:
        """Whether what only a person chooses stands in their message at all: then it may be asked for with a card."""
        model = chosen.model is None or self._speaks_of_the_model(choices, chosen)
        return model and (chosen.effort is None or mentions(self._message, chosen.effort))


def _joined(it: _About, card: OnTheCard, said: JobModel) -> JobModel:
    """The choice on the card with what is said now in the place of its own.

    Raises:
        HeinzelError: If that model doesn't take the effort, or can't be used now.
    """
    on = card.chosen or said
    return it.choices.chosen(said.model or on.model, said.effort or on.effort) or said


def _so_already(it: _About, said: JobModel) -> str:
    title = it.now.title if it.now is not None else ""
    model = it.now.model if it.now is not None else None
    runs = JobModel(model=model, effort=said.effort, title=title) if model or said.effort else said
    return f"That is so already: it runs on {in_words(runs)}"


def _cost(weighed: "Weighed") -> str:
    return f" Tell your person this too, in one short sentence: {weighed.line}" if weighed.line else ""


__all__ = ["NAME", "JobModelTool"]

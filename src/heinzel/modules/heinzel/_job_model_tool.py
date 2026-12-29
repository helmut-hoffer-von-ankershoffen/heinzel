"""The tool with which a person has one job done by another model: “do this one with Opus, high effort” (ADR 0227).

What the person names counts at once, with an Undo. A Heinzel that finds by itself that a job needs more asks with a
card, and a choice that costs no more than now counts at once either way. The models and efforts that only a person
chooses always wait on a card, and there is none unless the person spoke of them: no reading of a message is sure
enough to let the dearest run in every run from now on. Once somebody else's words are in the chat, each of them waits
on a card.

Where only the effort is named, the job keeps the model somebody chose for it, or the one on the card that waits: more
effort must never turn into a smaller model without a word.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._job_choice",
    "heinzel.modules.heinzel._job_fields",
    "heinzel.modules.heinzel._job_named",
    "heinzel.modules.heinzel._said_changes",
    "heinzel.modules.heinzel._user_chat",
]

from typing import TYPE_CHECKING, Any, Final, get_args

from pydantic import ConfigDict, Field, JsonValue, ValidationError

from heinzel import HeinzelError
from heinzel.kernel import Effort
from heinzel.modules.heinzel._change_models import MAX_WHY, Author
from heinzel.modules.heinzel._job_choice import JobChoices
from heinzel.modules.heinzel._job_fields import different
from heinzel.modules.heinzel._job_model import JobModel, in_words, one_of_both, words_in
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
    from heinzel.modules.heinzel._job_models import HeinzelAsk, HeinzelJob
    from heinzel.modules.heinzel._other_heinzels import Living

NAME: Final = "job_model"


class _Asked(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(default="", max_length=100)
    job: str = Field(default="", max_length=200)
    model: str | None = Field(default=None, max_length=100)
    effort: Effort | None = None
    why: str = Field(default="", max_length=MAX_WHY)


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
                "already; for a new one make it first. An effort alone keeps the model chosen for the job; a model "
                "alone thinks at its usual effort. What your person named counts at once; what you find better "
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
        choices = JobChoices(chat, self._journal.crud, one.session, self._journal.access(one.session))
        now = choices.runs(job)
        if (new := self._their_words(choices, choices.chosen(asked.model, asked.effort))) is None:
            there = "; ".join(f"{each.label} ({', '.join(each.efforts) or 'no effort'})" for each in choices.offers)
            runs = f"It runs on {now.title}, {now.effort_title or 'its usual effort'}. " if now is not None else ""
            return f"{runs}There are: {there or 'no others'}."
        new, chosen = self._with_its_model(choices, new, one, job)
        fields: dict[str, Any] = one_of_both({"runs_on": chosen})
        after = job.model_copy(update=fields)
        if after == job:
            msg = f"That is so already: it runs on {in_words(chosen)}"
            raise HeinzelError(msg)
        if (only := choices.by_hand_only(new)) and not self._spoken_of(choices, new):
            msg = (
                f"Only your person chooses {only} for a job: in their own words here, or on the page of the job. By "
                "yourself take no more than high, and none of the dearest models. Say so if it matters to them"
            )
            raise HeinzelError(msg)
        weighed = choices.weigh(now, choices.runs(after))
        # A model that only waits on a card is nobody's choice yet, so it is judged like a new one.
        fresh = new if _model_of(job.runs_on, choices) == chosen.model else chosen
        dear = choices.by_hand_only(fresh) or (weighed.more and choices.by_hand_only(chosen))
        named = self._named(choices, fresh)
        if self._message and not self._heard() and not dear and (named or not weighed.more):
            before = self._crew.stand(one.session)
            author = Author("heinzel", asked.why, self._turn)
            self._journal.update(one.session, job.job_id, fields, author, saw=job)
            if named:
                self._take_back(asked, one, job.job_id, fields)
            return f"{self._done(one.session, before)}{_cost(weighed)}"
        return self._on_a_card(asked, one, fields, weighed)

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
        model = any(mentions(self._message, each) for each in self._words(choices, chosen))
        effort = mentions(self._message, chosen.effort)
        if model is effort:
            return chosen
        return choices.chosen(chosen.model, None) if model else choices.chosen(None, chosen.effort)

    def _with_its_model(
        self, choices: JobChoices, new: JobModel, one: "Living", job: "HeinzelJob"
    ) -> tuple[JobModel, JobModel]:
        """What is new, and all of the choice: an effort goes with the model on the waiting card, else the job's own.

        Raises:
            HeinzelError: If that model doesn't take the effort, or is not offered any more.
        """
        if new.effort is None:
            return new, new
        waits = self._waiting(one, job.job_id)
        kept = _model_of(waits[1].runs_on, choices) if waits is not None else None
        kept = kept or _model_of(job.runs_on, choices)
        if kept is None or new.model not in {None, kept}:
            return new, new
        whole = choices.chosen(kept, new.effort) or new
        return new.model_copy(update={"model": None, "title": ""}), whole

    def _waiting(self, one: "Living", job_id: str) -> "tuple[HeinzelAsk, HeinzelJob] | None":
        """The card of this chat with other words for this job, and the job as it would be."""
        for ask in self._journal.standing(self._session).asks:
            other = ask.other
            if (
                other is not None
                and other.job is not None
                and (other.session_id, other.job_id) == (one.session, job_id)
            ):
                return ask, other.job
        return None

    def _take_back(self, asked: _Asked, one: "Living", job_id: str, fields: dict[str, Any]) -> None:
        """Take another model off the card that waits, for the person has just named this one instead."""
        now = next(each.job for each in self._journal.jobs(one.session) if each.job.job_id == job_id)
        waits = self._waiting(one, job_id)
        if waits is None or waits[1].runs_on is None or waits[1].runs_on == now.runs_on:
            return
        ask, wanted = waits
        if ask.other is not None and ask.other.state is None and set(different(now, wanted)) <= {"runs_on", "thinking"}:
            self._journal.answer(self._session, ask.ask_id, ask.digest, yes=False)
            return
        itself = one.session == self._session  # what else the card asks for goes on waiting
        self._crew.others.propose(
            asked.name, job_id, fields, None, None, after_reading=ask.after_reading, itself=itself
        )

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

    def _spoken_of(self, choices: JobChoices, chosen: JobModel) -> bool:
        """Whether what only a person chooses stands in their message at all: then it may be asked for with a card."""
        words = self._words(choices, chosen)
        model = chosen.model is None or any(mentions(self._message, each) for each in words)
        return model and (chosen.effort is None or mentions(self._message, chosen.effort))

    def _on_a_card(self, asked: _Asked, one: "Living", fields: dict[str, Any], weighed: "Weighed") -> str:
        itself = one.session == self._session
        self._crew.others.propose(asked.name, asked.job, fields, None, None, after_reading=self._heard(), itself=itself)
        whose = "your job" if itself else f"the job of {asked.name}"
        would = f"From its next run on {whose} would run on {in_words(fields['runs_on'])}"
        return f"This stands on a card right below your answer. {one_press(would)}{_cost(weighed)}"


def _model_of(chosen: JobModel | None, choices: JobChoices) -> str | None:
    """The model of a choice that counts on the AI the Heinzel has now."""
    return chosen.model if chosen is not None and chosen.access in {None, choices.access} else None


def _cost(weighed: "Weighed") -> str:
    return f" Tell your person this too, in one short sentence: {weighed.line}" if weighed.line else ""


__all__ = ["NAME", "JobModelTool"]

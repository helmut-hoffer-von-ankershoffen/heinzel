"""A Heinzel says how hard it thinks in the talk with its person, and on which model (ADR 0227).

Up to High it counts at once, with hz's line and an Undo. Extra high, Max and another model can cost much more, so they
are a question on a card, and so is all of it once the turn has heard words that somebody else may have written.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._effort_words",
    "heinzel.modules.heinzel._job_unread",
    "heinzel.modules.heinzel._levels",
    "heinzel.modules.heinzel._said_changes",
    "heinzel.modules.heinzel._said_language",
    "heinzel.modules.heinzel._talk_ask",
    "heinzel.modules.heinzel._talk_model",
    "heinzel.modules.heinzel._talk_operations",
    "heinzel.modules.heinzel._user_chat",
]

import secrets
from typing import TYPE_CHECKING, Final, get_args

from pydantic import ConfigDict, Field, JsonValue, ValidationError

from heinzel import HeinzelError
from heinzel.kernel import Effort
from heinzel.modules.heinzel._change_models import MAX_WHY, Author
from heinzel.modules.heinzel._effort_words import effort_said
from heinzel.modules.heinzel._job_unread import unmarked
from heinzel.modules.heinzel._levels import EFFORT_ORDER
from heinzel.modules.heinzel._said_changes import SAID, one_press
from heinzel.modules.heinzel._said_language import language_of, say, spoken_as
from heinzel.modules.heinzel._talk_ask import ask_for_talk
from heinzel.modules.heinzel._talk_model import choose_for_talk
from heinzel.modules.heinzel._talk_operations import ChatModel, chat_model_view, wanted_now, would_run
from heinzel.modules.heinzel._user_chat import UserChatService
from heinzel.spec._model import BaseModel

if TYPE_CHECKING:
    from collections.abc import Callable

    from heinzel import Kernel
    from heinzel.modules.heinzel._model_names import RanOn
    from heinzel.modules.heinzel._session_crud import SessionCrud

NAME: Final = "think_change"
AT_ONCE: Final[frozenset[Effort]] = frozenset({"low", "medium", "high"})


class _Think(BaseModel):
    model_config = ConfigDict(extra="forbid")

    effort: Effort | None = None
    model: str | None = Field(default=None, max_length=100)
    why: str = Field(default="", max_length=MAX_WHY)


class TalkTool:
    """The tool of one turn."""

    def __init__(  # noqa: PLR0913 - whose turn it is, and what it heard
        self,
        crud: "SessionCrud",
        session: str,
        kernel: "Kernel | None",
        *,
        turn: str | None,
        name: "Callable[[], str]",
        heard: "Callable[[], bool]",
        own: bool,
    ) -> None:
        """`name`: what the Heinzel is called; `heard`: whether somebody else's words are in this turn.

        `own`: whether the person wrote the message themselves, and no agent or program in their place.
        """
        self._crud, self._session, self._kernel, self._turn = crud, session, kernel, turn
        self._name, self._heard, self._own = name, heard, own
        self._before: RanOn | None = None
        self._now: RanOn | None = None
        self._called = ""
        self.words = ""
        """What this turn changed, in hz's words; made with the change, for the end of an answer must not fail."""

    @property
    def names(self) -> frozenset[str]:
        """The tools this turn has."""
        return frozenset({NAME}) if self._kernel is not None else frozenset()

    def knows(self, name: str) -> bool:
        """Whether it is one of `names`, also written like the other tools of a turn, `think:change`."""
        return name.replace(":", "_") in self.names

    def schemas(self) -> list[dict[str, JsonValue]]:
        """How the model sees it."""
        if self._kernel is None:
            return []
        efforts: list[JsonValue] = [*get_args(Effort)]
        properties: dict[str, JsonValue] = {
            "effort": {"type": "string", "enum": efforts},
            "model": {"type": "string", "description": "Another model of your own AI, like “haiku”; leave it out."},
            "why": {"type": "string", "maxLength": MAX_WHY, "description": "Why, in one short sentence."},
        }
        return [
            {
                "name": NAME,
                "description": "How hard you think in this conversation from your next answer on. Use it when your "
                "person wants you to think harder or less, to be more thorough or faster, or names a model, and when "
                "their questions plainly need more than you give now. low, medium and high count at once; xhigh, max "
                "and another model stand on a card your person presses. How hard one of your jobs thinks is "
                "heinzel_change. With nothing given it says what you run on now and what there is.",
                "schema": {"type": "object", "properties": properties, "additionalProperties": False},
            }
        ]

    def said(self, message: str) -> str:
        """`words` in the language of the answer, once that is there; `message`: of the person, with it."""
        if not self.words or self._now is None:
            return self.words
        return _line(spoken_as(self._called, message), self._before, self._now)

    def stands(self) -> str | None:
        """On what it runs in this conversation, how hard it thinks here, and what else there is."""
        if self._kernel is None:
            return None
        return _stands(chat_model_view(self._kernel.resolve(UserChatService), self._crud, self._session))

    def dispatch(self, name: str, arguments: dict[str, JsonValue]) -> str:
        """Change it, ask for it, or say how it stands.

        Raises:
            HeinzelError: If there is no such tool, model or effort; the text is for the model.
        """
        if not self.knows(name) or self._kernel is None:
            msg = "This turn has no such tool"
            raise HeinzelError(msg)
        try:
            asked = _Think.model_validate({key: value for key, value in arguments.items() if value is not None})
        except ValidationError as exc:
            wrong = "; ".join(f"{'.'.join(map(str, each['loc']))}: {each['msg']}" for each in exc.errors()[:3])
            msg = f"This does not fit: {wrong}"
            raise HeinzelError(msg) from None
        chat = self._kernel.resolve(UserChatService)
        now = chat_model_view(chat, self._crud, self._session)
        if asked.effort is None and not asked.model:
            return _stands(now)
        wanted = wanted_now(chat, self._crud, self._session, asked.model or None, asked.effort)
        then = would_run(chat, self._session, wanted)
        if now.next is not None and (then.model, then.effort) == (now.next.model, now.next.effort):
            msg = f"That is so already: you run on {_both(now.next)}"
            raise HeinzelError(msg)
        other = now.next is None or then.model != now.next.model
        if other or then.effort not in AT_ONCE or self._heard() or not self._own:
            line = next((each.line for each in now.models if each.model == then.model), "")
            ask_for_talk(self._crud, self._session, wanted, then, now.next, line, after_reading=self._heard())
            return f"This stands on a card right below your answer. {one_press(f'I would think on {_both(then)}')}"
        self._before = self._before or now.next
        self._called = self._name()
        line = _line(self._called, self._before, then)
        author = Author("heinzel", asked.why, self._turn)
        choose_for_talk(self._crud, self._session, wanted, f"own-{secrets.token_hex(12)}", author)
        self.words, self._now = line, then
        if not line:
            return "Done: you think as before this answer again. Say so in one line."
        return f"Done, and it counts from your next answer on. {line} {SAID}"


def _both(run: "RanOn") -> str:
    return f"{run.title}, {run.effort_title.lower()}" if run.effort_title else run.title


def _stands(now: ChatModel) -> str:
    models = "; ".join(
        f"{each.title} ({', '.join(effort.effort for effort in each.efforts) or 'no effort'})"
        for each in now.models
        if each.usable
    )
    so = f"You run on {_both(now.next)}. " if now.next is not None else ""
    return f"{so}There are: {models or 'no others'}."


def _line(name: str, before: "RanOn | None", now: "RanOn") -> str:
    """What is different, in hz's words; nothing when it is again as it was before this answer."""
    if before is None or now.effort is None or before.effort == now.effort:
        return ""
    if before.effort is None:  # its AI chose by itself, and nobody knows how hard that was
        line = "How hard {who} thinks from now on: {effort}."
    elif EFFORT_ORDER.index(now.effort) > EFFORT_ORDER.index(before.effort):
        line = "{who} thinks harder from now on: {effort}."
    else:
        line = "{who} thinks less from now on: {effort}."
    language = language_of(name)
    return say(language, line, who=unmarked(name), effort=effort_said(now, language))


__all__ = ["AT_ONCE", "NAME", "TalkTool"]

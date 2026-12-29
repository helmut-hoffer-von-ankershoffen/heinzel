"""What a Heinzel can do about its own mood, in a chat with its person: say a sentence, move one step (ADR 0221).

hz works the mood out from what happened. The Heinzel puts its own words to it and may move it one step, up or down,
with its reason; as soon as something new happens, what happened counts again. It moves only its own mood.

Its sentence stands in the list, on its page and in front of later answers, also of other Heinzels. So it is kept only
from a turn that has read and heard nothing private and nothing of a stranger (ADR 0193); the step is a mere choice of
three and always counts.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._mood",
    "heinzel.modules.heinzel._mood_journal",
    "heinzel.modules.heinzel._mood_profile",
]

import contextlib
import re
from datetime import UTC, datetime
from typing import Annotated, Final, Literal, override

from pydantic import BeforeValidator, ConfigDict, Field, JsonValue

from heinzel import HeinzelError
from heinzel.modules.heinzel._command_tools import HandTools
from heinzel.modules.heinzel._mood import Said, moved_by, word_of
from heinzel.modules.heinzel._mood_journal import keep_said, keep_thanks, mood_in
from heinzel.modules.heinzel._mood_profile import told_in_profile
from heinzel.spec._model import BaseModel
from heinzel.spec._unseen import without_unseen

MOOD_SET: Final = "mood_set"
MAX_WORDS: Final = 200
_STEPS: Final[dict[str, int]] = {"up": 1, "stay": 0, "down": -1}
_BEFORE_IT: Final = (
    *("ok", "okay", "oh", "wow", "great", "super", "perfect", "cool", "nice", "yes", "many", "and", "so"),
    *("toll", "klasse", "prima", "wunderbar", "ja", "vielen", "herzlichen", "lieben", "besten", "tausend", "und"),
)
"""What may stand before the thank you in its sentence."""
_THANKS: Final = re.compile(
    rf"(?:(?:{'|'.join(_BEFORE_IT)})[\s,!.]+)*"
    r"(?:thanks|thank you|thx|danke\w*|dank|merci|gracias|grazie|(?:well|nicely) done|(?:good|great|nice) (?:job|work)"
    r"|(?:gut|super|toll|prima) gemacht)\b",
    re.IGNORECASE,
)
_NO_THANKS: Final = re.compile(r"\b(?:but|aber|for nothing|für nichts|in advance|im voraus)\b", re.IGNORECASE)
_SENTENCES: Final = re.compile(r"(?<=[.!?\n])\s+")


def says_thanks(text: str) -> bool:
    """Whether one of the sentences the person wrote begins with a thank you; no AI decides that."""
    return any(
        _THANKS.match(sentence.strip()) is not None and _NO_THANKS.search(sentence) is None
        for sentence in _SENTENCES.split(text[:2000])
    )


def _one_line(text: object) -> object:
    return " ".join(str(without_unseen(text)).split())[:MAX_WORDS] if isinstance(text, str) else text


class _Mood(BaseModel):
    """What the model says."""

    model_config = ConfigDict(extra="forbid")

    says: Annotated[str, BeforeValidator(_one_line)] = ""
    step: Literal["up", "stay", "down"] = "stay"
    why: Annotated[str, BeforeValidator(_one_line)] = Field(default="")


def mood_tool() -> dict[str, JsonValue]:
    """How the model sees it."""
    line: dict[str, JsonValue] = {"type": "string", "maxLength": MAX_WORDS}
    says = "How you are, in one sentence in the first person and in your person's language."
    step: dict[str, JsonValue] = {
        "type": "string",
        "enum": [*_STEPS],
        "description": "up: one step happier than hz worked out. down: one step less. stay: as you are now, with a new "
        "sentence.",
    }
    return {
        "name": MOOD_SET,
        "description": "Put a sentence of your own to how you are, and move your mood one step if there is a reason. "
        "Always call it before you answer when your person cheers you up or wishes you another mood, like “cheer up” "
        "or “Kopf hoch”: that is reason enough. Else only when this chat really changed how you are; to be "
        "asked how you are is no reason. It counts at once, until something new happens. It changes nothing about your "
        "work.",
        "schema": {
            "type": "object",
            "properties": {
                "says": {**line, "description": says},
                "step": step,
                "why": {
                    **line,
                    "description": "With up or down: your reason, in a few words. Never a reproach.",
                },
            },
            "required": ["says", "step"],
            "additionalProperties": False,
        },
    }


class MoodTools(HandTools):
    """The tools of a chat with the one for its own mood; a run of a job has none, for what it does is what counts."""

    @property
    @override
    def names(self) -> frozenset[str]:
        """The tools this turn has."""
        return super().names | (frozenset[str]() if self._run else {MOOD_SET})

    @override
    def schemas(self) -> list[dict[str, JsonValue]]:
        """How the model sees them."""
        return [*super().schemas(), *([] if self._run else [mood_tool()])]

    @override
    def _do(self, name: str, arguments: dict[str, JsonValue]) -> str:
        return self._set_mood(_Mood.model_validate(arguments)) if name == MOOD_SET else super()._do(name, arguments)

    def _set_mood(self, asked: _Mood) -> str:
        step = _STEPS[asked.step]
        if step and not asked.why:
            msg = "Say in `why` what moves you"
            raise HeinzelError(msg)
        self._keep_thanks()  # what the person wrote came first; else it would count as something new
        heard = self._heard_a_stranger()
        crud, session = self._journal.crud, self._session
        why = asked.why
        if asked.step == "stay":  # it stays where it is, also where it moved itself before
            before = mood_in(crud, session, asked=True, talking=True)
            step, why = moved_by(before), why or before.why
        said = Said(datetime.now(UTC), step, "" if heard else asked.says, "" if heard else why)
        keep_said(crud, session, self._turn, said)
        now = mood_in(crud, session, hears_all=self._hears_all, asked=True, talking=True)
        self._tell_profile()
        parts = [f"Done. You are {word_of(now.mood)} now, and your face shows it."]
        if step and now.mood == now.by_facts:
            parts = [f"You are {word_of(now.mood)}, and there is nothing {'above' if step > 0 else 'below'} that."]
        elif step:
            parts.append(
                f"By what happened you are {word_of(now.by_facts)}; one step from there is as far as it goes, and the "
                "next thing that happens decides again."
            )
        if heard:
            parts.append(
                f"Your sentence is not kept, because you read {self._read()} in this chat; say it in your answer."
            )
        return " ".join(
            [*parts, "Tell your person how you are now in one short sentence, with your reason; they know of no steps."]
        )

    @override
    def with_changes(self, text: str) -> str:
        """The turn's answer; a thank you of its person is written down with it."""
        said = super().with_changes(text)
        if not self._run:
            with contextlib.suppress(HeinzelError, OSError):  # an answer never fails on its mood
                self._keep_thanks()
                self._tell_profile()
        return said

    def _keep_thanks(self) -> None:
        if self._turn is not None and says_thanks(self._message):
            keep_thanks(self._journal.crud, self._session, self._turn)

    def _tell_profile(self) -> None:
        if self._kernel is not None:
            told_in_profile(self._kernel, self._journal.crud, self._session)

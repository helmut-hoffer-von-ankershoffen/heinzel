"""Whether a run's answer is a report at all (ADR 0194).

Now and then an AI answers with one stray word, such as "wrong" or "done". Nobody watched the run, so that word would
stand on Today as the brief of the day. It is asked once more; a second stray word is a run that failed.

A file of its own, which no published hz has loaded (ADR 0180).
"""

import re
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Final

from pydantic_ai import ModelRetry
from pydantic_ai.capabilities import AbstractCapability

from heinzel import clean_text
from heinzel.modules.heinzel._engine import Outcome, TurnDeps

if TYPE_CHECKING:
    from pydantic_ai import RunContext

_STRAY: Final = re.compile(r"[^\W\d]+[^\w\s]*", re.ASCII)
"""One word of letters; a number, such as `7` or `23°C`, can be all a job wants, and so can a word without spaces."""
_AGAIN: Final = (
    "“{word}” is all your person would read, and that is no report. Write now what they should read. If one word is "
    "the whole answer, say it in a sentence."
)


def is_stray(text: str) -> bool:
    """Whether `text` is one word and no more, or nothing a person can see."""
    text = clean_text(text).strip()
    return not text or _STRAY.fullmatch(text.strip("*_`\"'")) is not None


@dataclass
class ReportCheck(AbstractCapability[TurnDeps]):
    """Asks once more for a report that is only a word."""

    _asked: bool = field(default=False, init=False)

    async def after_output_validate(self, ctx: "RunContext[TurnDeps]", *, output_context: object, output: Any) -> Any:  # noqa: ANN401 - the keyword names and types are fixed by Pydantic's public protocol
        """The output as it is, unless it is the first stray word.

        Raises:
            ModelRetry: If it is; the model hears why.
        """
        del output_context
        if ctx.partial_output or self._asked or not isinstance(output, Outcome):
            return output
        word = output.summary or output.report
        if is_stray(word):
            self._asked = True
            raise ModelRetry(_AGAIN.format(word=word.strip()))
        return output

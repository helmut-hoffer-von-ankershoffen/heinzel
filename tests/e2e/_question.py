"""What a stand-in AI was asked: the newest words of the person in the request hz sent it."""

import json
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Sequence

    from pydantic_ai.messages import ModelMessage


def question_in(messages: "Sequence[ModelMessage]") -> str:
    """The talk stands in the first prompt, a message a line; behind the question hz may say more of its own."""
    from pydantic_ai.messages import UserPromptPart

    talk = next(part.content for each in messages for part in each.parts if isinstance(part, UserPromptPart))
    told = [talk] if isinstance(talk, str) else [each for each in talk if isinstance(each, str)]
    said = [json.loads(line) for text in told for line in text.split("\n")]
    return next(each["text"] for each in reversed(said) if each["role"] == "user")

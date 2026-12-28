"""A Heinzel says how it is set in the words its person finds on the screen, and hz's German lines are German."""

import re
from pathlib import Path

import pytest

from heinzel.kernel import Effort
from heinzel.modules.heinzel._effort_words import LEVELS, SUMS_UP_AT, SUMS_UP_BY_ITSELF, effort_said, kilo
from heinzel.modules.heinzel._model_names import EFFORT_TITLES, ran_on

pytestmark = pytest.mark.unit


def shown(file: str) -> dict[str, str]:
    """The words of the app, by their keys."""
    text = Path(f"web/src/messages/{file}.ts").read_text(encoding="utf-8")
    return dict(re.findall(r'^  "([\w.]+)":\s+"([^"]*)",$', text, re.MULTILINE))


def test_the_words_are_the_ones_of_the_app():
    page, chat = shown("heinzel"), shown("inside")
    assert {level: page[f"intelligence.level.{level}"] for level in LEVELS} == LEVELS
    assert (chat["room.at.itself"], chat["room.at.size"]) == (SUMS_UP_BY_ITSELF, SUMS_UP_AT)


@pytest.mark.parametrize(
    ("tokens", "said"), [(640, "640"), (9400, "9.4K"), (8000, "8K"), (200_000, "200K"), (1_200_000, "1.2M")]
)
def test_a_size_is_written_as_in_the_chat(tokens, said):
    assert kilo(tokens) == said


@pytest.mark.parametrize("effort", [*EFFORT_TITLES])
def test_a_german_line_has_a_german_level(effort: Effort):
    run = ran_on("m", "M", effort)
    assert effort_said(run, "") == effort_said(run, "English") == EFFORT_TITLES[effort]
    assert effort_said(run, "German") not in {"", *EFFORT_TITLES.values()}

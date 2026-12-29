"""The next question finds the talk in the AI's cache: what it repeats is the same, letter for letter (ADR 0203)."""

import json
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from pydantic_ai.messages import (
    BinaryContent,
    CachePoint,
    ModelRequest,
    ModelResponse,
    TextPart,
    ToolReturnPart,
    UserPromptPart,
)

from heinzel.modules.heinzel import _job_times, _turn_talk
from heinzel.modules.heinzel._claude_subscription_model import _blocks, _pictures
from heinzel.modules.heinzel._runs_on import BEGINS
from heinzel.modules.heinzel._turn_talk import PICTURE, files_in, in_front, length_of, line, talk_for
from tests.unit.modules.long_turn_test import FakeClaude, desk, size  # noqa: F401
from tests.unit.modules.turn_summary_test import talk  # noqa: F401

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]

HELLO = {"role": "user", "at": "Sat 2026-12-26 09:31", "text": 'Grüße, "Tom"\nand Mira'}


def lines(messages) -> list[str]:
    return next(str(p.content) for m in messages for p in m.parts if isinstance(p, UserPromptPart)).split("\n")


def test_a_question_repeats_the_one_before_it_letter_for_letter(talk):  # noqa: F811
    talk.turn(1)
    before = lines(talk.sent[-1])
    for number in range(2, 5):
        talk.turn(number)
        now = lines(talk.sent[-1])
        assert now[: len(before)] == before
        assert len(now) == len(before) + 4  # its answer, the new question, what the Heinzel runs on, and its language
        before = now


def test_the_person_says_when_and_nobody_else(talk):  # noqa: F811
    talk.turn(1)
    talk.turn(2)
    said = [json.loads(each) for each in lines(talk.sent[-1])]
    assert [(each["role"], "at" in each) for each in said] == [
        ("system", False),
        ("user", True),
        ("system", False),  # how it looks, once in the talk
        ("system", False),  # what it runs on
        ("system", False),  # its language
        ("assistant", False),
        ("user", True),
        ("system", False),
        ("system", False),
    ]
    assert said[0]["text"].startswith("`at` is your person's clock when they wrote; with a * it is the workspace's.")


@dataclass
class CachingClaude(FakeClaude):
    """Claude Code with Claude's cache: it holds what stands in front of each mark, and finds only whole blocks again.

    Claude Code sets one mark behind the system prompt and one behind the last block.
    """

    kept: set[tuple[str, ...]] = field(default_factory=set)
    anew: list[int] = field(default_factory=list)
    """How many letters of each request were in no cache."""
    itself: list[int] = field(default_factory=list)
    """How many of these are the one line about what it runs on."""

    def __call__(self, command, **options):
        if "--system-prompt" in command:
            texts = [block["text"] for block in json.loads(options["input"])["message"]["content"]]
            blocks = (command[command.index("--system-prompt") + 1], *texts)
            found = max((at for at in range(1, len(blocks)) if blocks[:at] in self.kept), default=0)
            self.anew.append(sum(map(len, blocks[found:])))
            self.itself.append(sum(len(each) for each in blocks[found:] if f"] {BEGINS}" in each))
            self.kept |= {blocks[:1], blocks}
        return super().__call__(command, **options)


def test_each_question_of_a_long_talk_pays_only_for_what_is_new(desk, tmp_path, monkeypatch):  # noqa: F811
    """Not when the talk goes as one text, or something that changes, such as the clock, stands before its old part."""

    class Clock(datetime):
        minutes = 0

        @classmethod
        def now(cls, tz=None):
            return datetime.now(tz) + timedelta(minutes=cls.minutes)

    monkeypatch.setattr(_turn_talk, "datetime", Clock)
    monkeypatch.setattr(_job_times, "datetime", Clock)
    claude = CachingClaude(lambda _payload: ("final_result", {"report": "a" * 1000}))
    claude.attach(desk, tmp_path)
    for number in range(9):
        Clock.minutes = number % 2
        assert desk.ask(f"question-{number}", "q" * 200).status == "completed"
    first, *others = claude.anew
    assert len(others) == 8
    assert first > 5000  # hz's rules and tools
    own = claude.itself[1:]
    assert all(0 < each < 300 for each in own)  # the newest one alone: those before it are found again
    rest = [new - line for new, line in zip(others, own, strict=True)]
    assert max(rest) < 1600  # the last answer, the new question, and nothing of the 9,000 letters before them


def talked(system, waited=timedelta()):
    said = datetime.now(UTC) - waited
    return talk_for(SimpleNamespace(system=system), [*in_front(None, "How you stand."), HELLO], [HELLO], said)


@pytest.mark.parametrize("system", ["claude-code", "anthropic"])
def test_claude_gets_one_block_for_each_message_and_a_mark_behind_the_last(system):
    *texts, mark = talked(system)
    assert isinstance(mark, CachePoint)
    assert [json.loads(text)["role"] for text in texts] == ["system", "system", "user", "user"]
    assert texts[2] == texts[3] == line(HELLO)
    assert "Grüße" in texts[2]


def test_everybody_else_gets_one_text():
    assert talked("openai").split("\n") == talked("anthropic")[:-1]


def test_a_message_that_waited_hears_what_time_it_is_now():
    *_, late, _ = talked("openai", timedelta(hours=3)).split("\n")
    assert json.loads(late)["text"].startswith("It is ")


def test_claude_code_gets_the_blocks_as_they_are():
    first = ModelRequest([UserPromptPart(talked("claude-code"))])
    done = [first, ModelResponse([TextPart("Hm.")]), ModelRequest([ToolReturnPart("read", "42", "1")])]
    asked, whole = _blocks([first], []), _blocks(done, [])
    assert len(asked) == 4
    assert whole[:4] == asked
    assert json.loads(asked[-1]) == {"message": line(HELLO)}


def test_half_a_letter_stops_no_question():
    assert line({"text": "a\ud83d"}) == '{"text": "a?"}'


FILE, PHOTO = '{"content of": "f-1", "kind": "picture"}', BinaryContent(b"one", media_type="image/jpeg")


@pytest.mark.parametrize("system", ["claude-code", "openai"])
def test_what_is_in_a_file_stands_in_the_talk_with_its_pictures(system):
    """Claude Code gets a block of its own for the file and its pictures, everybody else one text up to each picture."""
    model, now = SimpleNamespace(system=system), datetime.now(UTC)
    seen = talk_for(model, [HELLO, FILE, "f-1, the picture:", PHOTO, HELLO], [HELLO], now)
    assert length_of(seen) >= PICTURE + 3 * len(line(HELLO))
    assert files_in(seen) == {"f-1": len(FILE) + PICTURE}
    if system == "openai":
        assert seen == [f"{line(HELLO)}\n{FILE}\nf-1, the picture:", PHOTO, f"{line(HELLO)}\n{line(HELLO)}"]
        return
    asked = [ModelRequest([UserPromptPart(seen)])]
    first, file, *others = [json.loads(each)["message"] for each in _blocks(asked, [])]
    assert file.startswith(f"{FILE}\nf-1, the picture:\n[picture 1")
    assert [first, *others] == [line(HELLO)] * 3
    assert _pictures(asked) == {1: [("image/jpeg", b"one")]}

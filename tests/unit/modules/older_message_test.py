"""A chat goes on in an hz that updated itself: its messages are still of the class it started with (ADR 0180).

Everything a turn needs is loaded for the first turn after the files were replaced, `SessionMessage` long before.
"""

from typing import Any

import pytest

from heinzel.modules.heinzel import _interactive_turn, _session_crud
from heinzel.modules.heinzel._session_models import SessionMessage
from heinzel.modules.heinzel._turn_history import SUMMARY
from heinzel.modules.heinzel._turn_pace import TurnPace
from tests.unit.cross_version_imports_test import published
from tests.unit.modules.long_turn_test import desk, look, say, size  # noqa: F401 - fixtures
from tests.unit.modules.turn_summary_test import NOTES, summing

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]


def as_in(version: str) -> type[SessionMessage]:
    """The message class of `version`: it takes what a newer file gives it, and knows only its own fields."""
    newer = set(SessionMessage.model_fields) - published(version).fields[f"{SessionMessage.__module__}.SessionMessage"]

    class OlderMessage(SessionMessage):
        def __getattribute__(self, name: str) -> Any:
            if name in newer:
                msg = f"'SessionMessage' object has no attribute {name!r}"
                raise AttributeError(msg)
            return super().__getattribute__(name)

    return OlderMessage


@pytest.mark.parametrize("version", ["0.9.98", "0.9.99rc62"])
def test_a_chat_goes_on_after_the_files_were_replaced(desk, monkeypatch, version: str) -> None:  # noqa: F811
    older = as_in(version)
    for module in (_session_crud, _interactive_turn):
        monkeypatch.setattr(module, "SessionMessage", older)
    # A small room: the turns come to the summary too. The first answer is one that ended early.
    desk.chat.pace = lambda: TurnPace(history_bytes=4000, requests=3)
    unfinished = True

    def respond(_messages, info):
        if summing(info):
            return say(info, NOTES)
        return look(len(desk.asked)) if unfinished and info.function_tools else say(info, "answer ".ljust(400, "a"))

    desk.respond = respond
    first = desk.ask("turn-0")
    assert isinstance(first, older)
    assert first.status == "budget"
    unfinished = False
    for number in range(1, 9):
        assert desk.ask(f"turn-{number}", f"message {number} ".ljust(400, "m")).status == "completed"
    assert desk.events(SUMMARY)

"""The picture of a running answer belongs to a real step: by the name of the call, and "think" while none runs."""

import threading

import pytest

from heinzel.modules.heinzel import _turn_progress
from heinzel.modules.heinzel._turn_doing import THINKS, doing_of
from heinzel.modules.heinzel._turn_progress import Titles, step_teller
from heinzel.modules.heinzel._turn_stop import TurnWork
from heinzel.testing._timing import scaled
from tests.unit.modules.long_turn_test import desk, say, size  # noqa: F401 - fixtures
from tests.unit.modules.turn_stop_test import hangs, run, told  # noqa: F401 - fixtures

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]


@pytest.mark.parametrize(
    ("name", "only_reads", "picture"),
    [
        ("web:search", False, "search"),
        ("web:read", False, "read"),
        ("known:about_person", False, "read"),
        ("shared:notes", False, "search"),
        ("hz:web-search", False, "search"),
        ("code:change", False, "write"),
        ("code:copy", False, "work"),
        ("note:write", False, "write"),
        ("hz:helper", False, "helpers"),
        ("run", False, "work"),
        ("say:Asking Nele …", False, "wait"),
        (THINKS, False, "think"),
        ("hz:calendar-agenda", True, "read"),
        ("hz:mail-search", True, "search"),
        ("hz:calendar-create", False, "work"),
        ("mcp:somebody-find-all", False, "work"),
        ("unavailable", False, "work"),
    ],
)
def test_each_call_has_a_true_picture(name, only_reads, picture):
    assert doing_of(name, only_reads=only_reads) == picture


def test_every_picture_belongs_to_a_tool_there_is():
    from heinzel.modules.heinzel._turn_doing import _OWN

    assert set(_OWN) <= set(_turn_progress._WORDS)


def test_it_thinks_again_once_the_last_tool_has_come_back():
    heard: list[tuple[str, dict]] = []
    work = TurnWork(tell=step_teller(lambda kind, data: heard.append((kind, dict(data))), Titles(None), "t"))
    with work.step("web:search", writes=False):
        with work.step("web:read", writes=False):
            pass
        assert [data["kind"] for kind, data in heard if kind == "doing"] == ["search", "read", "search"], (
            "one still runs"
        )
    assert [data["kind"] for kind, data in heard if kind == "doing"] == ["search", "read", "search", "think"]
    steps = [data for kind, data in heard if kind == "step"]
    assert [data["step"] for data in steps if data["title"]] == [1, 2, 1], "thinking is no step"
    assert not steps[-1]["title"], "and the line no longer names the one that is over"


def test_another_window_reads_the_picture_from_the_state(desk, run):  # noqa: F811
    thinking = threading.Event()
    hangs(desk, thinking, after=1)
    reply = run("long")
    assert thinking.wait(scaled(5))
    assert desk.chat.turn_state(desk.session, "long").doing_kind == "think"
    desk.chat.stop(desk.session, "long")
    reply.result(scaled(5))
    assert desk.chat.turn_state(desk.session, "long").doing_kind == ""

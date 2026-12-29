"""An answer that hz was cut off in goes on by itself when it had only looked, at most five times (ADR 0157)."""

import asyncio
import json
import time
from datetime import UTC, datetime, timedelta
from functools import partial
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest
from pydantic_ai.messages import ModelMessage, UserPromptPart

from heinzel import CurrentUser, HeinzelError
from heinzel.modules.heinzel import _few_tools, _left_turns, _steer, _taken_up, _two_places
from heinzel.modules.heinzel._data_journal import note_read
from heinzel.modules.heinzel._direct_tools import OWN_READS
from heinzel.modules.heinzel._go_on import TIMES, WENT_ON, WITHIN, goes_on, know_again
from heinzel.modules.heinzel._runs_on import BEGINS
from heinzel.modules.heinzel._session_models import MessageRequest
from heinzel.modules.heinzel._turn_activity import interactive_turn_id
from heinzel.modules.heinzel._turn_stop import STOP
from heinzel.modules.heinzel._user_chat import UserChatService
from heinzel.modules.system.runner._snapshot import RunnerSnapshotService
from heinzel.spec._place import BothPlaces, Place
from heinzel.testing import scaled
from tests.unit.modules.long_turn_test import changes, desk, look, results, say, size  # noqa: F401 - fixtures
from tests.unit.modules.user_chat_test import FixtureConfig, fake_claude, setup_chat

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]


@pytest.fixture(autouse=True)
def window(desk):  # noqa: F811
    """The person writes in a window of hz, which asks again when hz is back."""
    with desk.current.local("web-session"):
        yield


class Crash(BaseException):
    """hz ends here, and nothing of it can say so any more."""


def crashes(desk, after: int, request: str = "week"):  # noqa: F811
    """hz ends in the request to the AI that comes after `after` looks."""
    begun = len(desk.sent)

    def respond(_messages, _info):
        if len(desk.sent) - begun > after:
            raise Crash
        return look(len(desk.sent))

    desk.respond = respond
    with pytest.raises(Crash):
        asyncio.run(desk.chat.answer(desk.session, request))


def finishes(desk, text: str = "Done", request: str = "week"):  # noqa: F811
    desk.respond = lambda _messages, info: say(info, text)
    return asyncio.run(desk.chat.answer(desk.session, request)).message


def said_to(messages: list[ModelMessage]) -> list[dict]:
    parts = [part for message in messages for part in message.parts if isinstance(part, UserPromptPart)]
    return [json.loads(line) for part in parts for line in str(part.content).split("\n")]


def write(desk, request: str = "week", text: str = "Sort my week", **along) -> None:  # noqa: F811
    desk.crud.accept(desk.session, MessageRequest(request_id=request, text=text, **along))


def state(desk, request: str = "week"):  # noqa: F811
    return desk.chat.turn_state(desk.session, request)


def test_it_goes_on_where_it_was_and_repeats_nothing(desk):  # noqa: F811
    write(desk)
    crashes(desk, after=2)
    assert (state(desk).status, state(desk).running, state(desk).goes_on) == ("unresolved", False, 1)

    reply = finishes(desk)

    assert (reply.text, reply.ending, reply.steps) == ("Done", None, 2)
    first = desk.sent[-1]  # the first request after the restart has what was read before it
    assert [answer.split("x")[0].strip('" ') for answer in results(first)] == ["page 1", "page 2"]
    assert [each["role"] for each in said_to(first)][-1] == "system"
    assert "hz was restarted" in said_to(first)[-2]["text"]
    assert said_to(first)[-1]["text"].startswith(BEGINS)  # what goes on now may be another model
    assert sum(each["text"] == "Sort my week" for each in said_to(first)) == 1
    assert len(desk.events("interactive.started")) == len(desk.events(WENT_ON)) == 1
    assert (state(desk).status, state(desk).goes_on) == ("completed", None)
    assert finishes(desk).id == reply.id  # asked for once more it is the same answer


def test_what_it_does_after_the_restart_has_numbers_of_its_own(desk):  # noqa: F811
    write(desk)
    crashes(desk, after=2)
    crashes(desk, after=1)
    finishes(desk)
    keys = [event.key for event in desk.events("interactive.tool")]
    assert len(keys) == len(set(keys)) == 6
    steps = [event.key for event in desk.events("interactive.checkpoint")]
    assert len(steps) == len(set(steps))


@pytest.mark.parametrize("read", [False, True], ids=["looked", "read their data"])
def test_without_a_page_it_goes_on_too_unless_it_had_read_the_persons_data(desk, monkeypatch, read):  # noqa: F811
    monkeypatch.setattr(_taken_up, "PAGE_COMES", 0.0)
    monkeypatch.setattr(_taken_up, "PAGE_ASKS", 0.0)
    write(desk)
    crashes(desk, after=2)
    if read:
        note_read(desk.crud.repository, desk.session, interactive_turn_id("week"), "mail")
    desk.respond = lambda _messages, info: say(info, "Done")
    with desk.current.using(None):
        _taken_up.TakenUp(desk.chat, desk.crud, desk.current).look().join(scaled(30))
    assert state(desk).status == ("unresolved" if read else "completed")
    assert state(desk).goes_on == (1 if read else None)


def test_a_look_that_was_cut_off_is_told_as_cut_off(desk, monkeypatch):  # noqa: F811
    from heinzel.modules.heinzel import _direct_tools

    write(desk)

    def ends(*_args, **_named):
        raise Crash

    with monkeypatch.context() as patched:
        patched.setattr(_direct_tools, "_ended", ends)
        desk.respond = lambda _messages, _info: look(1)
        with pytest.raises(Crash):
            asyncio.run(desk.chat.answer(desk.session, "week"))
    assert state(desk).goes_on == 1
    assert finishes(desk).text == "Done"


def test_it_goes_on_five_times_and_then_the_person_decides(desk):  # noqa: F811
    write(desk)
    crashes(desk, after=0)
    for nth in range(1, TIMES + 1):
        assert state(desk).goes_on == nth
        crashes(desk, after=0)
    assert state(desk).goes_on is None
    with pytest.raises(HeinzelError, match="uncertain outcome"):
        finishes(desk)
    assert len(desk.events(WENT_ON)) == TIMES


@pytest.mark.parametrize(("name", "on"), [("heinzel:read", True), ("note:search", True), ("heinzel:change", False)])
def test_a_look_at_heinzels_and_notes_is_a_look_too(desk, name, on):  # noqa: F811
    """These come through a door of their own (`_turn_dispatch`), whose records don't say `looks`."""
    write(desk)
    crashes(desk, after=0)
    turn = interactive_turn_id("week")
    with desk.crud.repository.control_writer(desk.session) as writer:
        for status in ("requested", "completed"):
            data = {"tool": name, "status": status}
            writer.append("interactive.tool", key=f"{turn}-1-{status}", turn=turn, data=data)
    assert (state(desk).goes_on is not None) is on


def test_every_own_tool_that_only_reads_counts_as_a_look():
    small = {each for _, does in _few_tools._TOGETHER.values() for each in does.values()}
    looks = {each.replace("_", ":", 1) for each in small if each.endswith(("_list", "_read", "_search", "_timeline"))}
    assert OWN_READS | looks <= _left_turns._READS


@pytest.mark.usefixtures("changes")
def test_after_a_change_the_person_decides_as_before(desk):  # noqa: F811
    write(desk)
    crashes(desk, after=1)
    assert (state(desk).goes_on, state(desk).tools) == (None, 1)
    with pytest.raises(HeinzelError, match="uncertain outcome"):
        finishes(desk)
    assert desk.events(WENT_ON) == []


def test_an_answer_from_last_week_does_not_go_on(desk):  # noqa: F811
    write(desk)
    crashes(desk, after=1)
    events, turn = desk.crud.repository.control_read(desk.session).events, interactive_turn_id("week")
    assert goes_on(events, turn) is not None
    assert goes_on(events, turn, events[-1].ts + WITHIN + timedelta(seconds=1)) is None


def test_an_answer_that_was_to_stop_does_not_go_on(desk):  # noqa: F811
    write(desk)
    crashes(desk, after=1)
    turn = interactive_turn_id("week")
    with desk.crud.repository.control_writer(desk.session) as writer:
        writer.append(STOP, key=turn, turn=turn, data={"message_id": "week", "origin": "web-session"})
    assert state(desk).goes_on is None


def test_claude_code_goes_on_too(tmp_path):
    """Each request to it takes a slot of the turn for good, so what was cut off can't take the same one again."""
    current = CurrentUser(tmp_path / "identity")
    with current.local("web-session"):
        current, crud, session = setup_chat(current)
        executable = fake_claude(tmp_path, pause=True)
        service = UserChatService(crud, current, RunnerSnapshotService(), load=lambda: FixtureConfig(executable))
        calls = tmp_path / "model-calls"

        async def cut():
            task = asyncio.create_task(service.answer(session, "hello"))
            for _ in range(1000):
                if calls.exists() and calls.read_text() == "x":
                    break
                await asyncio.sleep(0.01)
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task

        asyncio.run(cut())
        assert service.turn_state(session, "hello").goes_on == 1
        fake_claude(tmp_path)
        message = asyncio.run(service.answer(session, "hello")).message
        assert (message.text, message.ending) == ("A real recorded reply", None)


def test_from_a_terminal_the_person_decides_as_before(desk):  # noqa: F811
    with desk.current.local("cli"):
        write(desk)
        crashes(desk, after=1)
        assert state(desk).goes_on is None


@pytest.mark.parametrize("looks", [1, 2])
def test_what_it_heard_while_it_worked_it_hears_again(desk, monkeypatch, looks):  # noqa: F811
    """Once, whether the part that was kept has the words (two looks) or lacks them; and hz takes note of them."""
    write(desk)
    begun, noted = [], []
    monkeypatch.setattr(_steer, "Steer", partial(_steer.Steer, hears=noted.append))

    def respond(_messages, _info):
        begun.append(1)
        if len(begun) == 1:
            write(desk, "friday", "Leave Friday free", when_busy="steer")
        if len(begun) <= looks:
            return look(len(begun))
        raise Crash

    desk.chat._emitter = None
    desk.respond = respond
    from heinzel.kernel.ai._agent_writes import Caller, calling

    with calling(Caller("person", "web-session", attended=True)):
        with pytest.raises(Crash):
            asyncio.run(desk.chat.answer(desk.session, "week"))
        noted.clear()
        finishes(desk)
    assert [each["text"] for each in said_to(desk.sent[-1])].count("Leave Friday free") == 1
    assert noted == ["Leave Friday free"]


@pytest.mark.parametrize(("head", "kept_silent"), [("web-session", True), ("cli", False)])
def test_when_hz_ends_in_order_a_waiting_window_gets_the_whole_answer_later(desk, head, kept_silent):  # noqa: F811
    ending = []
    desk.chat._ends = lambda: lambda: bool(ending)

    def respond(_messages, _info):
        if len(desk.sent) == 1:
            return look(1)
        ending.append(1)
        time.sleep(scaled(0.05))  # until the turn notices
        return look(len(desk.sent))

    with desk.current.local(head):
        write(desk)
        desk.respond = respond
        if kept_silent:
            with pytest.raises(HeinzelError, match="goes on by itself"):
                asyncio.run(desk.chat.answer(desk.session, "week"))
            ending.clear()
            assert finishes(desk).text == "Done"
        else:
            assert asyncio.run(desk.chat.answer(desk.session, "week")).message.ending == "restart"


def test_after_a_withdrawn_yes_it_begins_anew_without_what_it_had_read(desk, monkeypatch):  # noqa: F811
    from heinzel.modules.heinzel._data_journal import note_read
    from heinzel.modules.heinzel._data_rights import TurnDataRights

    write(desk)
    crashes(desk, after=2)
    note_read(desk.crud.repository, desk.session, interactive_turn_id("week"), "mail")
    monkeypatch.setattr(TurnDataRights, "hears_what_was_read", lambda _self: False)
    assert finishes(desk).text == "Done"
    assert results(desk.sent[-1]) == []
    assert "hz was restarted" not in json.dumps(said_to(desk.sent[-1]))


def test_it_stays_bound_by_what_it_had_read():
    noted = []
    rights = SimpleNamespace(
        note_read=lambda kind: noted.append(("read", kind)), note_stranger=lambda where: noted.append(("heard", where))
    )
    events = [
        SimpleNamespace(turn="mine", kind="data.read", data={"kind": "mail"}),
        SimpleNamespace(turn="mine", kind="outside.heard", data={"where": "page"}),
        SimpleNamespace(turn="other", kind="data.read", data={"kind": "calendar"}),
    ]
    know_again(rights, events, "mine")  # type: ignore[arg-type]
    assert noted == [("read", "mail"), ("heard", "page")]


def test_no_file_keeps_where_the_person_or_the_workspace_is(desk, settings, monkeypatch):  # noqa: F811
    """The line of a question goes out with it and into no file, also not into the copy a turn is taken up from."""
    lisbon = Place(town="Lisbon", country="Portugal", latitude=38.72, longitude=-9.14, at=datetime.now(UTC))
    porto = Place(town="Porto", country="Portugal", latitude=41.15, longitude=-8.61, at=datetime.now(UTC))
    known = SimpleNamespace(
        both=lambda: BothPlaces(person=lisbon, workspace=porto),
        person_clock=lambda: ZoneInfo("Europe/Lisbon"),
        workspace_clock=lambda: ZoneInfo("Europe/Lisbon"),
    )
    monkeypatch.setattr(_two_places, "remember", lambda _kernel: known)

    def told() -> str:
        parts = [part for message in desk.sent[-1] for part in message.parts]
        return "".join(str(part.content) for part in parts if isinstance(part, UserPromptPart))

    def kept_files() -> list[str]:
        found = [path for path in settings.state_dir.parent.rglob("*") if path.is_file()]
        assert any(path.name.startswith("turn-checkpoint-") for path in found)
        words = ("Lisbon", "Porto,", "sunrise", "YOUR PERSON:")
        return [path.name for path in found if any(word.encode() in path.read_bytes() for word in words)]

    write(desk)
    crashes(desk, after=2)
    assert "sunrise" in told()
    assert kept_files() == []
    finishes(desk)
    assert "hz was restarted" in told()
    assert told().count("YOUR PERSON: in Lisbon") == 1  # a fresh line, once
    assert kept_files() == []

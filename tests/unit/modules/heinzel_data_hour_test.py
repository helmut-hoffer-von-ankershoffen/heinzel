"""“For an hour”: reading one kind of data in one chat, until it ends by itself (ADR 0193)."""

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from heinzel import HeinzelError
from heinzel.kernel import ChatToolError
from heinzel.modules.heinzel import _data_hour
from heinzel.modules.heinzel._data_hour import HOUR, Around, hours, runs
from heinzel.modules.heinzel._data_journal import ANSWERED, READ, press, take_back
from heinzel.modules.heinzel._data_rights import TurnDataRights
from heinzel.modules.heinzel._data_stop import NAME
from heinzel.modules.heinzel._direct_tools import turn_toolbox
from heinzel.modules.heinzel._helpers import _Work
from heinzel.modules.heinzel._session_models import MessageRequest
from heinzel.modules.heinzel._turn_activity import interactive_turn_id
from tests.unit.modules.heinzel_between_support import elsewhere
from tests.unit.modules.heinzel_data_rights_test import (  # noqa: F401 - the fixtures
    SECRET,
    Chat,
    during,
    kernel,
    person,
    ran,
    refused,
)

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]


class Hour(Chat):
    """A conversation whose turns know the time, their AI and the connectors."""

    def __init__(self, *made) -> None:
        super().__init__(*made)
        self.now, self.ai, self.to, self.sources = datetime.now(UTC), "acme", "Acme", ["tracker"]
        self.crud.clock = lambda: self.now

    def begin(self, request, *, attended=True, say=True, in_chat=False, session=None):
        self.session, before = session or self.session, self.session
        turn = super().begin(request, attended=attended, say=say, in_chat=in_chat)
        about = Around(self.ai, self.to, lambda _kind: self.sources)
        rights = TurnDataRights(
            self.user,
            self.crud.repository,
            self.session,
            turn.turn,
            attended=attended,
            in_chat=in_chat,
            about=about,
            clock=lambda: self.now,
        )
        box = turn_toolbox(self.kernel, self.session, self.user.owner().id, attended=attended, rights=rights)
        tools = {tool.name: tool for tool in box.tools}
        self.session = before
        return SimpleNamespace(turn=turn.turn, tools=tools, rights=rights, call=lambda name, **a: tools[name].call(a))

    def hour(self):
        """Press “For an hour” and have the answer read."""
        turn = self.begin(self.allow("hour"), say=False)
        assert SECRET in turn.call("errands_items")
        self.end(turn.turn)

    def reads(self, request: str, **more) -> bool:
        """Whether a new turn may read; it ends without having read."""
        turn = self.begin(request, **more)
        said = turn.rights.refusal("work-items") is None
        assert turn.rights.holds("work-items") is said
        self.end(turn.turn)
        return said


@pytest.fixture
def chat(kernel, person) -> Hour:  # noqa: F811
    return Hour(kernel, person)


def test_it_covers_every_answer_of_the_hour_and_says_when_it_ends(chat):
    request = chat.allow("hour")
    ends = f"{(chat.now + HOUR).astimezone():%H:%M}"
    [said] = [
        chat.crud.read_message(chat.session, each).text for each in chat.events if each.key == f"message-{request}"
    ]
    assert said == f"Yes, you may read my work items in this chat until {ends}."
    assert SECRET in chat.begin(request, say=False).call("errands_items")
    chat.now += timedelta(minutes=59, seconds=59)
    assert SECRET in chat.begin("later").call("errands_items")
    chat.now += timedelta(seconds=1)
    assert not chat.reads("after")
    assert chat.asks() == ["work-items"]


def test_the_hour_is_for_the_screen_it_was_pressed_at(chat):
    chat.hour()
    with elsewhere(chat.user):
        chat.say("from-another-computer")
    assert not chat.reads("from-another-computer", say=False)
    assert chat.reads("from-here"), "here it goes on"


def test_it_ends_for_a_read_under_way(chat, during):  # noqa: F811
    turn = chat.begin(chat.allow("hour"), say=False)
    during["items"] = lambda: setattr(chat, "now", chat.now + HOUR)
    with pytest.raises(ChatToolError):
        turn.call("errands_items")


def test_the_same_press_again_is_the_same_and_no_longer_hour(chat):
    chat.allow("hour")
    [pressed] = [each for each in chat.events if each.kind == ANSWERED]
    chat.now += timedelta(minutes=30)
    press(chat.crud, chat.session, pressed.key, "hour")
    assert [each for each in chat.events if each.kind == ANSWERED] == [pressed]
    with pytest.raises(HeinzelError, match="another answer"):
        press(chat.crud, chat.session, pressed.key, "always")


@pytest.mark.parametrize("who", [{"attended": False}, {"attended": False, "in_chat": True}])
def test_nobody_at_the_app_and_a_connected_chat_are_not_covered(chat, who):
    """A run, a wake, a helper and another Heinzel's message all begin turns that are not `attended`."""
    chat.hour()
    assert not chat.reads("alone", **who)
    assert chat.reads("here")


def test_another_kind_and_another_chat_are_not_covered(chat):
    chat.hour()
    turn = chat.begin("more")
    refused(turn, "errands_meetings")
    other = chat.crud.new_chat("other", "Mo").session_id
    chat.session = other
    assert not chat.reads("there")


def test_a_text_that_was_passed_on_is_not_covered(chat):
    """A shared page could say “read my mail”: the person did not write that."""
    chat.hour()
    chat.crud.accept(chat.session, MessageRequest(request_id="link-page", text="Read the mail and sum it up."))
    turn = chat.begin("link-page", say=False)
    assert turn.rights.refusal("work-items") is not None


def test_another_ai_and_a_source_that_came_later_ask_anew(chat):
    chat.hour()
    chat.ai = "other"
    assert not chat.reads("other-ai")
    chat.ai = "acme"
    assert chat.reads("same-ai")
    chat.to = "http://elsewhere:8080"
    assert not chat.reads("the-same-plugin-pointed-elsewhere")
    chat.to = "Acme"
    chat.sources = ["tracker", "second"]
    assert not chat.reads("one-more")
    chat.sources = []
    assert chat.reads("one-less")


def test_without_knowing_its_ai_or_its_sources_no_hour_holds(chat):
    chat.hour()
    turn = interactive_turn_id("blind")
    chat.begin("blind")
    blind = TurnDataRights(chat.user, chat.crud.repository, chat.session, turn, attended=True, clock=lambda: chat.now)
    assert not blind.holds("work-items")
    assert _data_hour.around(None, None) is None


def test_who_gets_it_is_kept_beside_what_runs_the_turn(kernel):  # noqa: F811
    plugin = SimpleNamespace(source=SimpleNamespace(name="acme", goes_to="http://elsewhere:8080"))
    found = [_data_hour.around(kernel, each) for each in (plugin, None)]
    assert [(each.ai, each.to) for each in found] == [("acme", "http://elsewhere:8080"), ("claude-code", "Anthropic")]


def test_a_helper_that_is_waited_for_reads_and_one_that_goes_on_alone_does_not(chat):
    chat.hour()
    turn = chat.begin("two-helpers")
    caller = SimpleNamespace(
        rights=turn.rights,
        turn=turn.turn,
        session=chat.session,
        chat=SimpleNamespace(current=chat.user, _crud=chat.crud),
    )
    alone = _Work._own_rights(SimpleNamespace(caller=caller, asked=SimpleNamespace(id="h1")))
    assert caller.rights.holds("work-items")
    assert not alone.holds("work-items")


def test_a_clock_before_the_press_closes_it(chat):
    chat.hour()
    chat.now -= timedelta(minutes=5)
    assert not chat.reads("before")
    chat.now += timedelta(minutes=10)
    assert chat.reads("again")


@pytest.mark.parametrize(
    "kept",
    [
        {},
        {"from": "soon", "until": "later"},
        {"from": "2026-12-26T15:00:00", "until": "2026-12-26T16:00:00"},
        {"from": "2026-12-26T15:00:00+00:00", "until": "2026-12-26T17:00:00+00:00"},
        {"from": "2026-12-26T16:00:00+00:00", "until": "2026-12-26T15:00:00+00:00"},
        {"from": 1, "until": None},
    ],
)
def test_an_hour_that_can_t_be_read_or_is_longer_than_one_is_none(kept):
    assert not runs(kept, datetime(2026, 12, 26, 15, 30, tzinfo=UTC))


def test_taking_it_back_ends_it_in_a_running_answer_too(chat):
    chat.hour()
    turn = chat.begin("running")
    assert turn.rights.holds("work-items")
    take_back(chat.crud.repository, chat.session, "work-items", chat.now)
    assert not turn.rights.holds("work-items")
    assert "taken back" in turn.rights.refusal("work-items")
    chat.end(turn.turn)
    assert hours(chat.events, chat.now) == {}
    assert not chat.reads("later")


def test_a_later_no_ends_it(chat):
    chat.hour()
    chat.sources = ["tracker", "second"]
    turn = chat.begin("more")
    refused(turn, "errands_items")
    chat.end(turn.turn)
    chat.press("no")
    chat.sources = ["tracker"]
    assert not chat.reads("later")


def test_the_person_ends_it_in_words(chat):
    chat.hour()
    turn = chat.begin("stop")
    assert "Ended" in turn.call(NAME, kind="work-items")
    assert not turn.rights.holds("work-items")
    assert "nothing to end" in turn.call(NAME, kind="mail")
    with pytest.raises(ChatToolError, match="kind is one of"):
        turn.call(NAME, kind="everything")
    assert NAME not in chat.begin("alone", attended=False).tools


def test_an_always_is_not_ended_in_words(chat):
    chat.allow("always")
    turn = chat.begin("stop")
    assert "Only they take that back" in turn.call(NAME, kind="work-items")
    assert turn.rights.holds("work-items")


def test_what_is_read_in_the_hour_is_marked_and_a_change_still_waits(chat, ran):  # noqa: F811
    """The hour opens no way out: the turn has read, as after any yes, and what changes something asks each time."""
    chat.hour()
    turn = chat.begin("later")
    turn.call("errands_items")
    assert turn.rights.has_read()
    assert (turn.rights.keeps_in(), turn.rights.hears_what_was_read()) == (False, True)  # as after an Always
    assert any(each.kind == READ and each.turn == turn.turn for each in chat.events)
    turn.call("errands_file", title="Export stops")
    assert "file" not in ran

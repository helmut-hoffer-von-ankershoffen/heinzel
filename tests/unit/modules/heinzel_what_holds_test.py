"""A Heinzel says how it is set, and where its person changes that: it never guesses (ADR 0220). Made up."""

import json
from datetime import timedelta
from types import SimpleNamespace
from typing import Any

import pytest

from heinzel import CalendarHeinzel, HeinzelError
from heinzel.modules.heinzel import _what_holds
from heinzel.modules.heinzel._about_itself import LEFT_OUT
from heinzel.modules.heinzel._alerts import Alerts
from heinzel.modules.heinzel._chat_places import switch_here
from heinzel.modules.heinzel._chat_room import ChatRoom
from heinzel.modules.heinzel._data_hour import clock_words
from heinzel.modules.heinzel._data_journal import ANSWERED, TAKEN_BACK, WORDS, turns_that_heard_a_stranger
from heinzel.modules.heinzel._effort_words import kilo
from heinzel.modules.heinzel._given_folders import GivenTo
from heinzel.modules.heinzel._levels import LevelChange
from heinzel.modules.heinzel._models import HeinzelSettings
from heinzel.modules.heinzel._user_chat import UserChatService
from tests.unit.modules.heinzel_change_test import helga  # noqa: F401
from tests.unit.modules.heinzel_crew_test import Crew, crew  # noqa: F401

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]

ALL = {
    "your_ai",
    "limits",
    "data_you_may_read_here",
    "folders_you_were_given",
    "this_talk_is_summed_up",
    "topics_you_follow",
    "you_may_alert_them_to",
    "notifications",
    "switched_off_for_you",
    "who_speaks_for_the_calendar",
}


def told(crew: Crew) -> dict[str, Any]:  # noqa: F811
    """What it hears of itself when it looks."""
    return json.loads(crew.tools("How are you set?")("heinzel_read"))["set_for_you"]


def test_each_part_says_how_it_is_and_where_it_is_changed(crew):  # noqa: F811
    said = told(crew)
    assert set(said) == ALL | {"what_this_means"}
    assert "never say that you did" in said["what_this_means"]
    for name in ALL:
        assert isinstance(said[name], dict), f"{name}: {said[name]}"  # it could be read
        assert said[name]["changed"], name
    assert len(json.dumps(said)) < 4000  # it is read in one go, with all the rest about it


def test_where_nothing_was_chosen_it_says_so_in_words(crew):  # noqa: F811
    said = told(crew)
    assert said["your_ai"]["thinks"].startswith("Auto")
    assert said["this_talk_is_summed_up"]["now"].startswith("By itself, at about ")
    assert said["data_you_may_read_here"]["without_asking"] == "none"
    for name in ("folders_you_were_given", "topics_you_follow", "you_may_alert_them_to"):
        assert said[name]["now"] == "none", name
    assert (said["switched_off_for_you"]["connectors_in_this_chat"], said["switched_off_for_you"]["skills"]) == (
        "none",
        "none",
    )


def test_it_says_who_speaks_for_the_calendar(crew):  # noqa: F811
    helga = crew.helga  # noqa: F811
    with helga.user.local("cli"):
        speaks = helga.kernel.resolve(CalendarHeinzel)
        speaks.choose(crew.named("Anton").session)
    assert told(crew)["who_speaks_for_the_calendar"]["now"] == "Anton"
    with helga.user.local("cli"):
        speaks.choose(helga.session)
    assert told(crew)["who_speaks_for_the_calendar"]["now"] == "you"


def test_another_ai_and_level_are_what_it_says_next(crew):  # noqa: F811
    helga = crew.helga  # noqa: F811
    with helga.user.local("cli"):
        revision = helga.crud.snapshot(helga.session).profile_revision
        helga.crud.profile(helga.session, "another-level", revision, level=LevelChange(level="high"))
    assert told(crew)["your_ai"]["thinks"] == "Thoroughly"


def test_the_limits_have_the_names_that_settings_give_them(crew):  # noqa: F811
    said = told(crew)["limits"]
    for setting in ("session_max_usd", "all_month_max_usd", "message_max_usd", "searches_month_max", "chat_minutes"):
        assert HeinzelSettings.model_fields[setting].title in said, setting
    assert said[HeinzelSettings.model_fields["session_max_usd"].title].endswith("$0.00 of it used")


def test_what_it_may_read_is_there_as_long_as_it_holds(crew):  # noqa: F811
    helga = crew.helga  # noqa: F811

    def pressed(what: str, **data) -> None:
        with helga.user.local("cli"), helga.crud.repository.control_writer(helga.session) as writer:
            writer.append(what, data=data)

    def may() -> Any:
        return told(crew)["data_you_may_read_here"]["without_asking"]

    pressed(ANSWERED, kind="work-items", answer="always")
    assert may() == {WORDS["work-items"]: "always"}
    pressed(TAKEN_BACK, kind="work-items")
    assert may() == "none"


def test_an_hour_is_said_with_its_end(crew, monkeypatch):  # noqa: F811
    ends = crew.helga.crud.clock() + timedelta(minutes=40)
    monkeypatch.setattr(_what_holds, "hours", lambda *_: {"work-items": SimpleNamespace(data={})})
    monkeypatch.setattr(_what_holds, "until", lambda _: ends)
    assert told(crew)["data_you_may_read_here"]["without_asking"] == {WORDS["work-items"]: f"until {clock_words(ends)}"}


def test_its_folders_are_named_with_what_it_may_do_there(crew, monkeypatch, tmp_path):  # noqa: F811
    given = (
        GivenTo(tmp_path / "Garden", "Garden", change=False),
        GivenTo(tmp_path / "Letters", "Letters", change=True, why="It is not there any more."),
    )
    monkeypatch.setattr(_what_holds, "folders_of", lambda *_: given)
    said = told(crew)["folders_you_were_given"]
    assert said["now"] == [
        {"name": "Garden", "may": "look"},
        {"name": "Letters", "may": "look and change", "closed_now": "It is not there any more."},
    ]
    assert str(tmp_path) not in json.dumps(said)


def test_what_it_may_alert_to_is_left_out_where_private_words_may_not_be_heard(crew):  # noqa: F811
    helga = crew.helga  # noqa: F811
    with helga.user.local("cli"):
        Alerts(helga.kernel, helga.crud).allow(
            helga.session, "topic:garden", "New in #garden", watched=True, stranger=False, at_night=True
        )
        events = helga.crud.repository.control_read(helga.session).events

        def said(*, hears_all: bool, **more: Any) -> Any:
            return _what_holds.what_holds(helga.kernel, helga.crud, helga.session, events, hears_all=hears_all, **more)[
                "you_may_alert_them_to"
            ]["now"]

        assert said(hears_all=True) == ["New in #garden, also at night"]
        assert said(hears_all=False) == [f"{LEFT_OUT}, also at night"]
        Alerts(helga.kernel, helga.crud).allow(helga.session, "rule:1", "Eve is late", watched=True, stranger=False)
        events, marked = helga.crud.repository.control_read(helga.session).events, list[bool]()
        assert "Eve" not in said(hears_all=True)[1]  # it may be a page's word, and nobody marks the turn
        assert "Eve" not in said(hears_all=False, foreign=lambda: marked.append(True))[1]
        assert not marked
        assert said(hears_all=True, foreign=lambda: marked.append(True))[1] == "Eve is late"
        assert marked


def test_names_that_may_come_from_a_read_need_the_right_to_hear(crew, monkeypatch, tmp_path):  # noqa: F811
    helga = crew.helga  # noqa: F811
    given = (GivenTo(tmp_path / "a", "Taxes", change=False), GivenTo(tmp_path / "b", "Letters", change=True))
    monkeypatch.setattr(_what_holds, "folders_of", lambda *_: given)
    with helga.user.local("cli"):
        helga.kernel.resolve(CalendarHeinzel).choose(crew.named("Anton").session)
        # Anton's name was written after a read.
        monkeypatch.setattr(_what_holds.Others, "hidden", lambda *_: frozenset({("", "name")}))
        events = helga.crud.repository.control_read(helga.session).events
        yes, no = (
            _what_holds.what_holds(helga.kernel, helga.crud, helga.session, events, hears_all=hears)
            for hears in (True, False)
        )
    assert [each["name"] for each in yes["folders_you_were_given"]["now"]] == ["Taxes", "Letters"]
    assert [each["name"] for each in no["folders_you_were_given"]["now"]] == [LEFT_OUT, "Letters"]
    assert yes["who_speaks_for_the_calendar"]["now"] == "Anton"
    assert no["who_speaks_for_the_calendar"]["now"] == LEFT_OUT


def test_looking_makes_no_shelf_where_nobody_has_a_skill(crew):  # noqa: F811
    root = crew.helga.kernel.settings
    before = {*root.data_dir.rglob("*skills*"), *root.state_dir.rglob("*skills*")}
    assert told(crew)["switched_off_for_you"]["skills"] == "none"
    assert {*root.data_dir.rglob("*skills*"), *root.state_dir.rglob("*skills*")} == before


def test_the_length_of_the_talk_is_the_number_that_the_chat_offers(crew):  # noqa: F811
    helga = crew.helga  # noqa: F811
    with helga.user.local("cli"):
        room = ChatRoom(helga.kernel.resolve(UserChatService), helga.crud, helga.user)
        [size, *_] = room.sum_up_at(helga.session, 24).lengths
    assert told(crew)["this_talk_is_summed_up"]["now"] == f"at about {kilo(size.tokens)} of talk, chosen for this chat"


def test_the_ai_is_named_as_on_the_page(crew, monkeypatch):  # noqa: F811
    monkeypatch.setenv("HEINZEL_CAPABILITIES__AI_ACCESS", "claude-code")
    assert told(crew)["your_ai"]["ai"] == "Claude, the one for all your person's Heinzels"


def test_a_connector_that_is_off_in_this_chat_is_named(crew):  # noqa: F811
    helga = crew.helga  # noqa: F811
    with helga.user.local("cli"):
        switch_here(helga.crud, helga.session, "tracker", on=False)
    assert told(crew)["switched_off_for_you"]["connectors_in_this_chat"] == ["tracker"]


def test_one_part_that_cannot_be_read_hides_no_other(crew, monkeypatch):  # noqa: F811
    def broken(*_: object) -> None:
        msg = "The record needs repair"
        raise HeinzelError(msg)

    monkeypatch.setattr(_what_holds, "folders_of", broken)
    said = told(crew)
    assert said["folders_you_were_given"] == "can't be read now, so say that you don't know"
    assert isinstance(said["limits"], dict)


def test_only_itself_hears_how_it_is_set_and_not_with_a_time(crew):  # noqa: F811
    tools = crew.tools("How is Anton set?")
    assert "set_for_you" not in json.loads(tools("heinzel_read", name="Anton"))
    assert "set_for_you" not in tools("heinzel_read", when="today")


def test_no_tags_and_no_own_times_are_said_too(crew):  # noqa: F811
    said = json.loads(crew.tools("Which tags do you have?")("heinzel_read"))
    assert (said["tags"], said["wakes_itself"]) == ("none", "none")


@pytest.mark.parametrize(("key", "marked"), [("topic:garden", False), ("rule:1", True)])
def test_the_words_of_a_rule_it_may_alert_to_mark_the_turn(crew, key, marked):  # noqa: F811
    helga = crew.helga  # noqa: F811
    with helga.user.local("cli"):
        Alerts(helga.kernel, helga.crud).allow(helga.session, key, "Tulips late", watched=True, stranger=False)
    tools = crew.tools("How are you set?")
    said = json.loads(tools("heinzel_read"))
    assert said["set_for_you"]["you_may_alert_them_to"]["now"] == ["Tulips late"]
    assert (tools.heard(), "whose_words" in said) == (marked, marked)
    with helga.user.local("cli"):
        turns = turns_that_heard_a_stranger(helga.crud.repository.control_read(helga.session).events)
    assert (f"turn-{crew.turn}" in turns) is marked, "the turns that hear this answer later hear those words too"

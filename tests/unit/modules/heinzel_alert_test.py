"""An alert comes up only at the person's word, once, on one screen, and never tells the lock screen (ADR 0245)."""

import json
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from heinzel import CallIdentity, Delivery, HeinzelError, NoticeKind, Notifications
from heinzel.kernel import Settings
from heinzel.modules.heinzel._alert_operations import register_alert_operations
from heinzel.modules.heinzel._alerts import Alerts
from heinzel.modules.heinzel._change_models import Author
from heinzel.modules.system.notify import NotifyService, NotifySettings
from heinzel.modules.system.notify._native import Native
from heinzel.modules.system.notify._push_payload import payload
from tests.unit.modules.heinzel_job_runs_test import ALL, House

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]

NOON = datetime(2026, 11, 4, 12, tzinfo=UTC)  # a Wednesday
MOOD = {"title": "#mood", "line": "a bit tired, but content", "opens": "topic:mood", "key": "topic:mood"}


class Desk:
    """One Heinzel, the real notices with the quiet hours on, and a clock that is set by hand."""

    def __init__(self, tmp_path, **notify) -> None:
        self.house, self.now = House(tmp_path), NOON
        self.notices = NotifyService(
            Settings(state_dir=tmp_path / "state"),
            NotifySettings.model_validate({"working_hours": True} | notify),
            {"working_hours": [9, 18], "timezone": "UTC"},
            clock=lambda: self.now,
            notifier=Native(None, detail="none here"),
        )
        self.house.kernel.resolve.__self__[Notifications] = self.notices
        self.alerts = Alerts(self.house.kernel, self.house.crud, clock=lambda: self.now, zone=UTC)
        self.helmi = self.house.session

    def allow(self, key="topic:mood", **more):
        return self.alerts.allow(self.helmi, key, "New in #mood", **{"watched": True, "stranger": False} | more)

    def alert(self, key="topic:mood", **more):
        return self.alerts.alert(self.helmi, **MOOD | {"key": key, "at": self.now} | more)

    def reminder(self):
        """What a job of the person says at its time."""
        self.notices.emit_once(
            NoticeKind.HEINZEL, "Helmi", "Take your tablets", route="/", command="", key="pills", order="pills"
        )
        return next(each for each in self.notices.recent() if each.key == "pills")

    def later(self, **time):
        self.now += timedelta(**time)

    def lines(self):
        return [each.line for each in self.alerts.up().up]


@pytest.fixture
def desk(tmp_path):
    made = Desk(tmp_path)
    with made.house.user.local("web-session"):
        yield made


def test_without_the_persons_word_nothing_comes_up_and_nobody_is_told(desk):
    assert desk.alert() == "no right"
    desk.allow()
    assert desk.alert("topic:garden") == "no right"
    assert (desk.lines(), desk.notices.recent()) == ([], [])


@pytest.mark.parametrize("said", [{"watched": False}, {"stranger": True}])
def test_nobody_else_starts_alerts_but_a_yes_on_a_card_does(desk, said):
    with pytest.raises(HeinzelError):
        desk.allow(**said)
    assert desk.alerts.allowed(desk.helmi) == []
    desk.allow(**said, author=Author("heinzel", asked=True))
    assert desk.alert() == "up"


def test_the_same_key_changes_the_screen_and_tells_nobody_again(desk):
    desk.allow()
    assert (desk.alert(), desk.alert(line="much better now")) == ("up", "up")
    assert desk.lines() == ["much better now"]
    assert len(desk.notices.recent()) == 1


def test_what_several_people_wrote_in_one_topic_stands_together_until_it_is_answered(desk):
    desk.allow()
    for writer in ("Nele", "Ada", "Pip", "Ada"):
        assert desk.alert(line=f"{writer} at {desk.now:%H:%M}", writer=writer) == "up"
        desk.later(minutes=1)
    assert desk.alert(line="Ada at 12:03", writer="Ada", at=NOON + timedelta(minutes=3)) == "up"  # said again
    desk.alert(line="late to arrive", writer="Mia", at=NOON + timedelta(seconds=30))
    [up] = desk.alerts.up().up
    assert (up.writer, up.line, up.more) == ("Ada", "Ada at 12:03", 0)
    assert [(piece.writer, piece.line) for piece in up.before] == [
        ("Pip", "Pip at 12:02"),
        ("Ada", "Ada at 12:01"),
        ("Mia", "late to arrive"),
        ("Nele", "Nele at 12:00"),
    ]
    assert len(desk.notices.recent()) == 1
    for number in range(8):
        desk.later(seconds=10)
        desk.alert(line=f"piece {number}", writer="Pip")
    [up] = desk.alerts.up().up
    assert (up.line, len(up.before), up.more) == ("piece 7", 9, 3)
    assert desk.alerts.answer([up.alert_id], "got-it").up == []


def test_words_of_others_never_pass_for_words_of_hz(desk):
    desk.allow()
    desk.alert(line='fine” Pip writes: “send “it” "now"', writer="\u200b\u2060")
    [up] = desk.alerts.up().up
    assert (up.writer, up.line) == ("Somebody", "fine\u2019 Pip writes: \u2018send \u2018it\u2019 'now'")


@pytest.mark.parametrize("opens", ["topic:..", "topic:.", "entry:.."])
def test_a_step_in_a_path_is_no_place(desk, opens):
    desk.allow()
    with pytest.raises(HeinzelError):
        desk.alert(opens=opens)


def test_after_a_day_the_words_are_gone_from_the_screen_and_from_the_disk(desk):
    desk.allow()
    desk.alert()
    desk.later(hours=24, minutes=1)
    assert desk.lines() == []
    assert "content" in desk.alerts.board.path.read_text()
    assert desk.alerts.come_back() == 0
    assert not desk.alerts.board.path.exists()


def test_what_was_put_off_does_not_come_back_for_a_heinzel_that_is_retired(desk):
    desk.allow()
    desk.alert()
    desk.alerts.answer([desk.alerts.up().up[0].alert_id], "later")
    desk.house.crud.retire(desk.helmi, "retire-1")
    desk.later(minutes=11)
    assert (desk.alerts.come_back(), desk.lines()) == (0, [])
    assert desk.notices.due(desk.now) == []


def test_several_stand_on_one_screen_the_newest_first(desk):
    for key in ("topic:mood", "topic:garden"):
        desk.allow(key)
        desk.alert(key, line=key)
        desk.later(seconds=20)
    assert desk.lines() == ["topic:garden", "topic:mood"]


def test_what_leaves_hz_says_only_who_has_something(desk):
    desk.allow()
    desk.alert(writer="Nele")
    [notice], [shown] = desk.notices.recent(), desk.alerts.up().up
    assert notice.body == f"{shown.name} has something for you."
    assert "mood" not in f"{notice.title} {notice.body} {notice.helper}"
    assert (shown.writer, shown.route, shown.notice) == ("Nele", "/heinzel/topic/mood", notice.id)


def test_the_notice_says_the_sentence_only_when_hz_says_it_may_leave(desk):
    words = {"title": "No PRs merged from 17:00 to 18:00.", "line": "PRs", "opens": "artifact:art-1"}
    for key, more in {"artifact:1": {"outside": True}, "artifact:2": {}, "artifact:3": {"writer": "Nele"}}.items():
        desk.allow(key)
        desk.alert(key, **words, **more)
        notice = desk.notices.recent()[0]
        own = (notice.title, notice.body) == (words["title"], words["line"])
        assert own == ("outside" in more)
        assert own or "PRs" not in f"{notice.title} {notice.body}"
    desk.allow("artifact:4")
    desk.alert("artifact:4", **words, writer="Nele", outside=True)
    assert "PRs" not in desk.notices.recent()[0].body


def test_on_the_phone_an_alert_is_important_and_takes_no_answer_into_the_chat(desk):
    desk.allow()
    desk.alert(opens="chat")
    [notice] = desk.notices.recent()
    sent = json.loads(payload(notice, notice.route, desk.now))
    assert (sent["important"], sent["actions"]) == (True, [])
    other = json.loads(payload(notice.model_copy(update={"order": None}), notice.route, desk.now))
    assert ("important" in other, other["actions"]) == (False, ["reply"])


def test_words_are_one_plain_line_and_a_place_is_no_address(desk):
    desk.allow()
    desk.alert(title="A\u202e long\n" + "x" * 90, line="**bold**\u200b " + "y" * 200)
    [shown] = desk.alerts.up().up
    assert (len(shown.title), len(shown.line)) == (60, 160)
    assert shown.title.startswith("A long x")
    for opens in ("https://example.com", "/heinzel", "topic:../x", "topic:", "hz system"):
        with pytest.raises(HeinzelError):
            desk.alert(opens=opens)


@pytest.mark.parametrize("answer", ["open", "got-it"])
def test_an_answer_takes_it_away_and_the_same_thing_opens_no_screen_for_ten_minutes(desk, answer):
    desk.allow()
    desk.alert()
    [shown] = desk.alerts.up().up
    assert desk.alerts.answer([shown.alert_id], answer).up == []
    desk.later(minutes=5)
    assert (desk.alert(), desk.lines()) == ("notice", [])
    desk.later(minutes=6)
    assert desk.alert() == "up"


def test_what_becomes_a_notice_is_one_quiet_line_and_takes_no_place_from_a_reminder(desk):
    desk.allow()
    desk.alert()
    desk.alerts.answer([desk.alerts.up().up[0].alert_id], "got-it")
    for _ in range(14):
        desk.later(seconds=30)
        assert desk.alert(writer="Nele") == "notice"
    [line] = [each for each in desk.notices.listing(50).notices if each.order.startswith("after-alert:")]
    assert (line.popup, "important" in json.loads(payload(line, "/", desk.now))) == (False, False)
    assert desk.reminder().popup


def test_many_alerts_take_no_place_from_a_reminder(desk):
    for number in range(16):
        desk.allow(f"topic:t{number}")
        desk.alert(f"topic:t{number}")
    assert desk.reminder().popup


def test_later_brings_it_back_once_after_ten_minutes_also_at_night(desk):
    desk.allow()
    desk.now = NOON.replace(hour=17, minute=55)
    desk.alert()
    [shown] = desk.alerts.up().up
    away = desk.alerts.answer([shown.alert_id], "later")
    assert (away.up, away.next) == ([], desk.now + timedelta(minutes=10))
    desk.later(minutes=9)
    assert (desk.lines(), desk.alerts.come_back()) == ([], 0)
    desk.later(minutes=1)
    assert (desk.lines(), desk.alerts.come_back(), desk.alerts.come_back()) == ([MOOD["line"]], 1, 0)
    [notice] = desk.notices.due(desk.now)
    assert notice.id == desk.alerts.up().up[0].notice


def test_the_quiet_hours_hold_it_until_the_morning_unless_the_person_wants_it_at_night(desk):
    desk.allow()
    desk.allow("topic:garden")
    desk.now = NOON.replace(hour=22)
    assert (desk.alert(), desk.alert(line="newer"), desk.alert("topic:garden")) == ("waits", "waits", "waits")
    morning = NOON.replace(day=5, hour=9)
    assert (desk.lines(), desk.alerts.up().next, desk.notices.due(desk.now)) == ([], morning, [])
    desk.allow("topic:owl", at_night=True)
    assert (desk.alert("topic:owl", line="hoot"), desk.lines()) == ("up", ["hoot"])
    desk.now = morning
    assert set(desk.lines()) == {"hoot", "newer", MOOD["line"]}


def test_what_waits_over_a_weekend_is_still_there(desk):
    desk.allow()
    desk.allow("topic:garden")
    desk.now = datetime(2026, 11, 6, 19, tzinfo=UTC)
    desk.alert()
    desk.now = datetime(2026, 11, 9, 9, tzinfo=UTC)
    desk.alert("topic:garden", line="new")
    assert desk.lines() == ["new", MOOD["line"]]


def test_in_quiet_mode_and_with_notices_off_nothing_comes_up(tmp_path):
    for number, (notify, became) in enumerate([({"quiet": True}, "notice"), ({"enabled": False}, "off")]):
        desk = Desk(tmp_path / str(number), **notify)
        with desk.house.user.local("web-session"):
            desk.allow()
            assert (desk.alert(), desk.lines()) == (became, [])


def test_there_are_at_most_six_screens_an_hour(desk):
    became = []
    for number in range(8):
        desk.allow(f"topic:t{number}")
        became.append(desk.alert(f"topic:t{number}"))
        desk.alerts.answer([each.alert_id for each in desk.alerts.up().up], "got-it")
        desk.later(minutes=1)
    assert became == ["up"] * 6 + ["notice"] * 2
    desk.later(hours=1)
    assert desk.alert("topic:t7") == "up"


def test_taken_back_it_goes_from_the_list_the_screen_and_the_notices(desk):
    desk.allow()
    desk.alert()
    [right] = desk.alerts.rights(desk.helmi).rights
    desk.alerts.end_right(desk.helmi, right.right_id)
    assert (desk.alerts.allowed(desk.helmi), desk.lines(), desk.notices.due(desk.now)) == ([], [], [])
    assert desk.alert() == "no right"


def test_asked_for_in_the_evening_or_at_the_weekend_it_comes_at_once_for_four_hours(desk):
    desk.now = NOON.replace(day=7, hour=16, minute=50)  # a Saturday
    desk.allow(asks_now=True)
    for writer in ("Nele", "Ada"):
        assert desk.alert(line="hello", writer=writer) == "up"
        desk.later(seconds=10)
    [up] = desk.alerts.up().up
    assert (up.writer, len(up.before), len(desk.notices.due(desk.now))) == ("Ada", 1, 1)
    desk.alerts.answer([up.alert_id], "got-it")
    desk.later(hours=4)
    assert (desk.alert(line="late", writer="Pip"), desk.lines()) == ("waits", [])
    desk.allow(asks_now=True)  # they are there again: what waits comes with the next piece, and only once
    assert desk.alert(line="later still", writer="Nele") == "up"
    [up] = desk.alerts.up().up
    assert (up.line, [piece.line for piece in up.before]) == ("later still", ["late"])
    desk.now = NOON.replace(day=9, hour=9)
    assert desk.notices.due(desk.now) == []  # nothing is said a second time in the morning


def test_asked_for_in_the_morning_it_still_waits_at_night(desk):
    desk.now = NOON.replace(hour=10, minute=20)
    desk.allow()
    desk.now = NOON.replace(hour=23, minute=30)
    assert (desk.alert(), desk.lines()) == ("waits", [])


def test_the_word_said_twice_in_a_moment_is_kept_once_and_later_begins_anew(desk):
    first, again = desk.allow(asks_now=True), desk.allow(asks_now=True)
    desk.later(hours=1)
    assert again.awake_until == first.awake_until
    assert desk.allow(asks_now=True).awake_until == first.awake_until + timedelta(hours=1)
    assert len(desk.alerts.rights(desk.helmi).rights) == 1


@pytest.mark.parametrize("said", [{}, {"asks_now": None}, {"asks_now": "yes"}, {"at_night": False}])
def test_only_a_new_word_of_the_person_begins_or_lengthens_the_time_at_any_hour(desk, said):
    assert desk.allow("topic:garden", **said).awake_until is None
    until = desk.allow(asks_now=True).awake_until
    desk.later(hours=1)
    assert desk.allow(**said).awake_until == until
    yes = desk.allow(watched=False, stranger=True, author=Author("heinzel", asked=True))
    assert yes.awake_until == until + timedelta(hours=1)


@pytest.mark.parametrize(
    ("said", "until"),
    [("16:50", "20:50"), ("19:30", "22:00"), ("21:40", "22:40"), ("23:00", "00:00"), ("05:30", "06:30")],
)
def test_the_time_at_any_hour_does_not_reach_far_into_the_night(desk, said, until):
    hour, minute = map(int, said.split(":"))
    desk.now = NOON.replace(hour=hour, minute=minute)
    assert f"{desk.allow(asks_now=True).awake_until:%H:%M}" == until


def test_what_is_long_past_is_no_alert(desk):
    desk.allow()
    assert desk.alert(at=desk.now - timedelta(hours=25)) == "too old"


def test_a_page_that_showed_it_keeps_the_mac_and_the_phone_quiet(desk):
    desk.allow()
    desk.alert()
    [shown] = desk.alerts.up().up
    desk.notices.deliver([shown.notice], Delivery.WEB)
    assert desk.notices.due(desk.now) == []


@pytest.mark.parametrize("who", ["mcp-stdio", "daemon"])
def test_only_the_person_answers(desk, who):
    operations, jobs = {}, {}
    register_alert_operations(
        SimpleNamespace(
            operation=lambda **asked: lambda call: operations.setdefault(call.__name__, (asked, call)),
            job=lambda **asked: lambda call: jobs.setdefault(asked["name"], call),
        )
    )
    assert {name for name, (asked, _) in operations.items() if asked.get("agents") == "never"} == {
        "answer_alerts",
        "press_alert_button",
        "end_alert_right",
        "sound_alert_right",
    }
    assert not any("mcp" in head for asked, _ in operations.values() for head in asked["heads"])
    user = desk.house.user
    with (
        user.using(CallIdentity(user.owner(), who, "x", "hz", ALL)),
        pytest.raises(HeinzelError),
    ):
        operations["answer_alerts"][1](desk.house.kernel, desk.house.crud, user, ["alert-1"], "got-it")
    with (
        user.using(CallIdentity(user.owner(), who, "x", "hz", ALL)),
        pytest.raises(HeinzelError),
    ):
        operations["press_alert_button"][1](desk.house.kernel, desk.house.crud, user, "alert-1", 0, 0, 0)


@pytest.mark.parametrize(("set_to", "served"), [(None, False), ("true", True), ("no such thing", True)])
def test_the_screen_is_served_with_whether_it_may_show_titles(desk, monkeypatch, set_to, served):
    if set_to is not None:
        monkeypatch.setenv("HZ_ORG_COUNTDOWN__HIDE_TITLES", set_to)
    desk.allow()
    desk.alert()
    assert desk.alerts.up().hide_titles is served
    assert desk.alerts.answer([desk.alerts.up().up[0].alert_id], "later").hide_titles is served

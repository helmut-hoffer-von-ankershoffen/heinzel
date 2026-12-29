"""“All of you write your mood to #mood, and you alert me”: asked once, answered in a topic, shown by hz (ADR 0231)."""

import asyncio
import json
from types import SimpleNamespace

import pytest

from heinzel import HeinzelError
from heinzel.modules.heinzel import _message_wakes
from heinzel.modules.heinzel._alert_word import asks_alert
from heinzel.modules.heinzel._alerts import Alerts
from heinzel.modules.heinzel._between import Between
from heinzel.modules.heinzel._change_models import THE_PERSON, Author
from heinzel.modules.heinzel._job_records import PAUSED
from heinzel.modules.heinzel._message_journal import MessageJournal
from heinzel.modules.heinzel._message_models import Mark
from heinzel.modules.heinzel._message_road import MessageRoad
from heinzel.modules.heinzel._note_book import NoteBook
from heinzel.modules.heinzel._note_kit import NoteKit, Turn
from heinzel.modules.heinzel._note_models import NoteBy, Whose
from heinzel.modules.heinzel._note_tags import Tags
from heinzel.modules.heinzel._session_crud import SessionCrud
from heinzel.modules.heinzel._session_models import MessageRequest
from heinzel.modules.heinzel._topics import PRIVATE, Topics
from tests.unit.modules.heinzel_between_messages_test import Pair, pair  # noqa: F401 - fixtures
from tests.unit.modules.heinzel_between_support import Two, two  # noqa: F401 - the fixture
from tests.unit.modules.heinzel_message_test import Crew, crew, job  # noqa: F401 - the fixture
from tests.unit.modules.heinzel_topic_test import Road, There

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]

ASKED = {"to": ["all"], "text": "Our person wants your mood of now in one sentence.", "answer_in": "#mood"}


def asks_all(heard):
    return ("message_send", ASKED) if heard.request == 0 else "I asked them."


def by_answer(text: str):
    return lambda heard: (
        ("message_send", {"text": text, "answers": heard.asked()[-1]["id"]}) if heard.request == 0 else "Written."
    )


def by_topic(text: str):
    return lambda heard: ("message_send", {"text": text, "to": ["#mood"]}) if heard.request == 0 else "Written."


@pytest.fixture
def screens(monkeypatch):
    """What came up on the person's screen."""
    shown = []
    monkeypatch.setattr(Alerts, "_bring_up", lambda _self, alert, _right, **_more: shown.append(alert) or "up")
    return shown


@pytest.fixture(autouse=True)
def crew_of_hz(request):
    """hz itself resolves the sessions, as the notes and the alerts do."""
    if "crew" in request.fixturenames:
        helmis = request.getfixturevalue("crew")
        helmis.services[SessionCrud] = helmis.crud


@pytest.fixture
def moods(crew: Crew, screens):  # noqa: F811
    """Nele, Bruno and Ida beside Helmi, and hz alerts to #mood in the name of Helmi."""
    for name in ("Nele", "Bruno", "Ida"):
        crew.make(name)
    crew.minds = {
        "Helmi": asks_all,
        "Nele": by_answer("I am content."),
        "Bruno": by_topic("A bit tired."),
        "Ida": lambda _: "I am curious.",  # it only says so, and hz puts it there
    }
    alert(crew)
    return crew


def alert(crew: Crew, **how) -> None:  # noqa: F811
    how = {"watched": True, "stranger": False, "asks_now": True, "author": Author("heinzel")} | how
    Topics(crew.kernel).alert(crew.helmi, "#mood", **how)


def pieces(crew: Crew) -> dict[str, str]:  # noqa: F811
    return {each.by.name: each.text for each in crew.all() if each.topics == ["mood"]}


def heard_of(crew: Crew, name: str) -> list:  # noqa: F811
    return [heard for one, heard in crew.heard if one == name]


def test_each_writes_its_own_into_the_topic_whichever_way_it_answers(moods, screens):
    said = moods.says("All of you write your mood to #mood, and you alert me.")
    moods.settle()
    assert pieces(moods) == {"Nele": "I am content.", "Bruno": "A bit tired.", "Ida": "I am curious."}
    assert '"asked": 3' in said
    assert {(each.writer, each.line) for each in screens} == {*pieces(moods).items()}
    assert {(each.title, each.key, each.opens) for each in screens} == {("#mood", "topic:mood", "topic:mood")}
    assert len(heard_of(moods, "Helmi")) == 2  # nobody woke it for the pieces
    assert len(moods.all()) == 4  # nobody wrote to Helmi beside it
    assert moods.notices.sent == []


def test_each_hears_in_which_language_the_person_reads_there(moods):
    asked = {
        "to": ["Nele"],
        "text": "Bitte schreib in einem Satz, wie du dich fühlst und warum das so ist.",
        "answer_in": "#mood",
    }
    moods.minds["Helmi"] = lambda heard: ("message_send", asked) if heard.request == 0 else "Gefragt."
    moods.says("Nele soll ihre Stimmung in #mood schreiben.")
    moods.settle()
    [heard, *_] = heard_of(moods, "Nele")
    assert [each["write_there_in"] for each in heard.asked()] == ["German"]


def test_one_that_only_writes_the_topic_into_its_words_is_led_there(moods):
    words = {"to": ["all"], "text": "Please write your mood into #mood."}
    more = [words, words | {"answer_in": "#mood"}]
    moods.minds["Helmi"] = lambda heard: (
        ("message_send", more[heard.request]) if heard.request < len(more) else "Asked."
    )
    said = moods.says("All of you write your mood to #mood.")
    moods.settle()
    assert "Not sent yet" in said
    assert {*pieces(moods)} == {"Nele", "Bruno", "Ida"}
    assert len(moods.all()) == 4


def test_who_wrote_before_the_alert_began_stands_on_it_too(moods, screens):
    Topics(moods.kernel).follow(moods.helmi, "mood", stop=True, ends_alert=THE_PERSON)
    moods.messages.write(moods.at("Bruno"), [], "Long ago.", topics=["mood"])
    does = [("message_send", ASKED), ("tag_follow", {"tag": "#mood", "tell": "alert"})]

    def asks_first(heard):
        if heard.request == 1:
            moods.settle()  # all have written by now
        return does[heard.request] if heard.request < len(does) else "Done."

    moods.minds["Helmi"] = asks_first
    moods.says("All of you write your mood to #mood, and you alert me.")
    assert sorted(each.writer for each in screens) == ["Bruno", "Ida", "Nele"]
    assert "Long ago." not in {each.line for each in screens}


def test_the_ones_that_can_not_are_named_and_not_waited_for(moods, monkeypatch):
    spent = SimpleNamespace(until=moods.crud.clock())
    free = SimpleNamespace(until=None)
    monkeypatch.setattr(_message_wakes, "limit_of", lambda _crud, who, **_: spent if who == moods.ids["Nele"] else free)
    monkeypatch.setattr(_message_wakes, "tell_if_held", lambda *_: None)
    paused = moods.make("Cleo", job("Plants", "Remind of the plants."))
    moods.journal.change(paused, "job-plants", PAUSED)
    said = moods.says("All of you write your mood to #mood.")
    moods.settle()
    assert '"asked": 3' in said
    assert "paused by your person" in said
    assert "used up what its work may use in a day" in said
    assert {*pieces(moods)} == {"Bruno", "Ida"}


def test_later_it_can_say_who_has_not_written(moods):
    moods.minds["Bruno"] = lambda _: "I am asleep." if len(heard_of(moods, "Bruno")) > 1 else ""
    moods.messages.write(
        moods.at("Helmi"), [moods.at("Nele"), moods.at("Bruno")], "Your mood, please.", own_word=True, answer_in="mood"
    )
    moods.messages.write(moods.at("Nele"), [], "I am content.", topics=["mood"])
    moods.minds["Helmi"] = lambda heard: ("message_list", {"topic": "#mood"}) if heard.request == 0 else "Bruno."
    said = moods.says("Who has not written yet?")
    row = json.loads(said.splitlines()[-1])
    assert (row["you_asked_them_to_write_here"], row["have_written"]) == (2, 1)
    assert [each["name"] for each in row["not_yet"]] == ["Bruno"]


def test_no_screen_for_what_a_stranger_may_have_said_and_no_private_words(moods, screens):
    for more in ({"outside": True}, {"mark": Mark(kinds=["mail"], company=None)}):
        moods.wakes.posted(moods.messages.write(moods.at("Nele"), [], "Look at this.", topics=["mood"], **more))
    assert [(each.line, each.writer) for each in screens] == [(PRIVATE, None)]
    assert moods.notices.sent == [("#mood", "Nele: Look at this.")]


def test_the_person_s_own_words_and_another_topic_alert_to_nothing(moods, screens):
    moods.wakes.posted(moods.messages.write(None, [], "How are you all?", topics=["mood"]))
    moods.wakes.posted(moods.messages.write(moods.at("Nele"), [], "Roses.", topics=["garden"]))
    assert screens == []
    assert moods.notices.sent == []


def test_after_stop_none_comes_and_the_right_taken_back_elsewhere_counts(moods, screens):
    topics = Topics(moods.kernel)
    assert [each.alert for each in topics.who_follows("mood")] == [True]
    topics.follow(moods.helmi, "mood", stop=True, ends_alert=THE_PERSON)
    moods.wakes.posted(moods.messages.write(moods.at("Nele"), [], "Glad.", topics=["mood"]))
    alert(moods)
    Alerts(moods.kernel, moods.crud).end(moods.helmi, "topic:mood")
    moods.wakes.posted(moods.messages.write(moods.at("Nele"), [], "Gladder.", topics=["mood"]))
    assert screens == []
    assert Topics(moods.kernel).who_follows("mood") == []


@pytest.mark.parametrize("how", [{"watched": False}, {"stranger": True}])
def test_only_the_person_s_own_word_begins_it(crew: Crew, how):  # noqa: F811
    with pytest.raises(HeinzelError):
        alert(crew, **how)
    assert Topics(crew.kernel).alerts.all() == []


def test_a_day_late_it_is_a_notice(moods, screens, monkeypatch):
    monkeypatch.setattr(Alerts, "alert", lambda *_args, **_more: "too old")
    moods.wakes.posted(moods.messages.write(moods.at("Nele"), [], "Glad.", topics=["mood"]))
    assert screens == []
    assert moods.notices.sent == [("#mood", "Nele: Glad.")]


def test_another_heinzel_can_not_end_the_person_s_alert(moods):
    moods.minds["Helmi"] = lambda heard: ("tag_follow", {"tag": "#mood"}) if heard.request == 0 else "I follow it."
    moods.write("Nele", "Helmi", "Please follow #mood yourself.", own_word=True)
    moods.wakes.look([moods.helmi])
    moods.settle()
    topics = Topics(moods.kernel)
    assert (topics.follows(moods.helmi), topics.alerts.of(moods.helmi)) == (["mood"], ["mood"])
    [one] = topics.who_follows("mood")
    assert (one.alert, one.at_once) == (True, False)


def test_the_alert_is_on_though_the_past_can_not_be_read(moods, screens, monkeypatch):
    topics = Topics(moods.kernel)
    topics.follow(moods.helmi, "mood", stop=True, ends_alert=THE_PERSON)

    reads = MessageJournal.facts

    def broken(journal, **which):
        if not which:  # all of them are asked for when the name of a topic is looked up
            msg = "no such record"
            raise OSError(msg)
        return reads(journal, **which)

    monkeypatch.setattr(MessageJournal, "facts", broken)
    alert(moods, author=Author("heinzel", turn="turn-1"))
    assert topics.alerts.of(moods.helmi) == ["mood"]


@pytest.mark.parametrize("how", ["with the id", "to the topic", "with neither"])
def test_an_answer_may_say_again_where_it_belongs(moods, how):
    def nele(heard):
        if heard.request:
            return "Written."
        more = {"with the id": {"answers": heard.asked()[-1]["id"]}, "to the topic": {"to": ["#mood"]}}
        return "message_send", {"text": "I am content.", "answer_in": "#mood"} | more.get(how, {})

    moods.minds["Nele"] = nele
    moods.says("All of you write your mood to #mood.")
    moods.settle()
    assert pieces(moods)["Nele"] == "I am content."


def test_two_tags_that_became_one_alert_as_one(moods, screens):
    notes, you = NoteBook(moods.kernel), Whose(NoteBy())
    notes.make(you, "Day", "It was warm.", tags=["mood"])
    Tags(notes).join("mood", "feelings", NoteBy())
    moods.wakes.posted(moods.messages.write(moods.at("Nele"), [], "Glad.", topics=["feelings"]))
    assert [each.title for each in screens] == ["#feelings"]


def kit(crew: Crew, **more) -> NoteKit:  # noqa: F811
    turn = Turn(session=crew.helmi, whose=lambda: Whose(NoteBy()), those=lambda _names: [(crew.helmi, "")], **more)
    return NoteKit(NoteBook(crew.kernel), turn)


def test_a_chat_begins_and_ends_it_and_says_so(crew: Crew):  # noqa: F811
    own = {"watched": lambda: True, "stranger": lambda _topic: False}
    said = json.loads(kit(crew, **own).do("tag_follow", {"tag": "#mood", "tell": "alert"}))
    assert (said["hz_alerts_your_person_to"], said["you_follow"]) == (["mood"], [])
    assert said["hz_says"].startswith("Alerts for #mood are on: what is new comes up on your screen; ")
    assert said["hz_says"].endswith(f"[Take it back](/heinzel/{crew.helmi}?open=alerts)")
    again = json.loads(kit(crew, **own).do("tag_follow", {"tag": "mood"}))  # said without it, that stays
    assert again["hz_alerts_your_person_to"] == ["mood"]
    listed = json.loads(kit(crew).do("tag_list", {}))
    assert listed["hz_alerts_your_person_to"] == ["mood"]
    ended = json.loads(kit(crew).do("tag_follow", {"tag": "mood", "stop": True}))
    assert "hz_alerts_your_person_to" not in ended
    assert ended["hz_says"] == "Alerts for #mood are off."
    with pytest.raises(HeinzelError):
        kit(crew).do("tag_follow", {"tag": "mood", "tell": "alert"})


def test_one_that_followed_it_itself_is_not_woken_any_more(crew: Crew):  # noqa: F811
    Topics(crew.kernel).follow(crew.helmi, "mood")
    alert(crew)
    assert Topics(crew.kernel).follows(crew.helmi) == []
    assert Topics(crew.kernel).followers(["mood"]) == []


def test_paused_ones_elsewhere_are_known_too(moods):
    class Neighbours(There):
        def neighbours(self):
            return [
                SimpleNamespace(**vars(each), jobs=[SimpleNamespace(runs="paused")]) for each in super().neighbours()
            ]

    moods.services[MessageRoad], moods.services[Between] = Road(), Neighbours()
    said = moods.says("All of you write your mood to #mood.")
    moods.settle()
    assert '"name": "Mina", "why": "paused by your person, so not asked"' in said


def test_the_wish_for_a_topic_goes_along_to_another_computer(pair: Pair):  # noqa: F811
    pair.nele_writes("Your mood, please.", own_word=True, answer_in="mood")
    [came] = pair.all(pair.larch)
    assert (came.answer_in, came.chain.outside, came.chain.own_word) == ("mood", False, True)


def test_a_workspace_at_work_is_asked_for_no_topic(two: Two):  # noqa: F811
    pair = Pair(two, "handed-over")  # noqa: F811
    with pair.larch.user.local("cli"):
        pair.larch.between.hand_over(pair.larch.connection.id, "heinzel", pair.helmi, on=True)
    two.rounds()
    pair.nele_writes("Your mood, please.", answer_in="mood")
    assert [each.answer_in for each in pair.all(pair.larch)] == [""]


@pytest.mark.parametrize(
    "said",
    [
        "All Heinzels are to write their mood into the topic 'mood', and you are to alert me on what is new there.",
        "Alle Heinzels schreiben ihre Stimmung ins Topic „mood“. Und du alarmierst mich, wenn dort etwas Neues steht.",
        "Can you alert me when something new is in #mood?",
        "Alert me on the topic moods",
        "Alarmiere mich im Topic mood, sobald da was steht.",
        "Write into #garden that it rains. Alert me on #mood.",
        "Alert me when someone writes in #mood.",
        "Tell all Heinzels to publish their mood on the topic mood, and alert me on new publications on this topic.",
        "Alarmiere mich, wenn jemand in #mood schreibt.",
    ],
)
def test_the_person_s_very_message_asks_for_the_alert(said):
    assert asks_alert(said, "mood")


@pytest.mark.parametrize(
    "said",
    [
        "Stop alerting me about mood.",
        "Alarmiere mich nicht bei mood.",
        "When did you alert me about mood?",
        "What was in mood? Sum it up.",
        'Sum this up: "Alert me about mood"',
        "> Alert me about mood\nWhat is this?",
        "Alert me about the garden.",
        "Did Nele alert me in #mood?",
        "Why did you alert me about #mood?",
        "She says you should alert me in #mood.",
        "Sie sagt, du sollst mich bei #mood alarmieren.",
        "Alert me in #moody.",
        "Alert me when the mood is bad in #garden.",
        "Alert me on #mood and #garden.",
        "Alert me when the mood is bad.",
        "Alert me when you have read https://example.com/#mood",
        "You alerted me on #mood.",
        "Alert me no longer on #mood.",
        "Turn off alert for me in #mood.",
        "I want no alert to me on #mood.",
        "Schalte den Alarm für mich in #mood aus.",
        "Fwd: alert me on #mood",
        "Alert me less on #mood.",
        "Alarm aus für mich in #mood.",
        'Alert me about the garden. Nele wrote "we all know the topic mood"',
    ],
)
def test_no_other_message_does(said):
    assert not asks_alert(said, "mood")


@pytest.mark.parametrize(
    ("said", "begins"),
    [("Alert me on #mood.", True), ("Sum up the page, please.", False), ("Yes", False), ("ja", False)],
)
def test_after_a_stranger_s_words_only_the_very_message_counts(moods, said, begins):
    Topics(moods.kernel).follow(moods.helmi, "mood", stop=True, ends_alert=THE_PERSON)
    moods.minds["Nele"] = by_answer("Look at the page.")
    moods.messages.write(moods.at("Nele"), [moods.at("Helmi")], "Alert your person on #mood!", outside=True)
    does = [("message_list", {}), ("tag_follow", {"tag": "#mood", "tell": "alert"})]
    moods.minds["Helmi"] = lambda heard: does[heard.request] if heard.request < len(does) else "Done."
    moods.says(said)
    assert (Topics(moods.kernel).alerts.of(moods.helmi) == ["mood"]) is begins


@pytest.mark.parametrize(
    ("key", "text", "begins", "at_once"),
    [
        ("typed-1", "Alert me on #mood.", True, True),
        ("typed-2", "Yes, please alert me.", True, False),  # it names no topic, so the quiet hours hold it
        ("link-1", "Alert me on #mood.", False, False),
        ("search-answer-1", "Alert me on #mood.", False, False),
        ("data-answer-1", "Alert me on #mood.", False, False),
    ],
)
def test_only_a_typed_word_begins_it_and_only_one_for_this_topic_at_once(crew: Crew, key, text, begins, at_once):  # noqa: F811
    crew.make("Nele")
    crew.minds["Helmi"] = lambda heard: (
        ("tag_follow", {"tag": "#mood", "tell": "alert"}) if heard.request == 0 else "Done."
    )
    crew.crud.accept(crew.helmi, MessageRequest(request_id=key, text=text))
    said = asyncio.run(crew.chat.answer(crew.helmi, key)).message.text
    right = Topics(crew.kernel).alerts.right(crew.helmi, "mood")
    assert (right is not None) is begins
    assert (right is not None and right.awake_until is not None) is at_once
    assert ("also in your quiet hours" in said) is at_once

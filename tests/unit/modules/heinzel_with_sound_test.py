"""“Remind me at five, with a sound”: what a person asks of a job, a reminder and an alert (ADR 0043, 0206, 0245).

Nothing in here makes a sound or shows anything: the tests look at the notice and at the notifier's arguments.
"""

import json
from types import SimpleNamespace

import pytest

from heinzel import CallIdentity, HeinzelError
from heinzel.modules.heinzel._alert_models import AlertRight
from heinzel.modules.heinzel._alert_operations import register_alert_operations
from heinzel.modules.heinzel._alert_word import asks_elsewhere, asks_sound, sound_said
from heinzel.modules.heinzel._change_models import Author
from heinzel.modules.heinzel._job_fields import as_read, as_stored
from heinzel.modules.heinzel._job_models import HeinzelJob, JobWhen
from heinzel.modules.heinzel._job_notice import RunNotice
from heinzel.modules.heinzel._job_render import render_ask
from heinzel.modules.heinzel._job_tools import JobTools
from heinzel.modules.heinzel._own_models import OwnEntry, OwnWhen
from heinzel.modules.heinzel._own_operations import _let_sound
from heinzel.modules.heinzel._own_view import own_times
from heinzel.modules.heinzel._topics import Topics
from tests.unit.modules.heinzel_alert_test import Desk, desk  # noqa: F401 - the fixture
from tests.unit.modules.heinzel_change_test import helga  # noqa: F401 - the fixture
from tests.unit.modules.heinzel_crew_test import Crew, crew  # noqa: F401 - the fixture
from tests.unit.modules.heinzel_job_runs_test import ALL, Notices
from tests.unit.modules.heinzel_own_ask_test import asks, changes, press, undo
from tests.unit.modules.heinzel_own_schedule_test import berlin, house  # noqa: F401 - the fixtures

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]

TEA = {
    "do": "add",
    "what": "reminds you of the tea",
    "prompt": "Remind your person of the tea.",
    "once": "2026-12-26T17:00",
    "tell": "every-time",
}
LOUD = TEA | {"with_sound": True}
JOB = HeinzelJob(job_id="job-1", title="Tea", task="Say it is time.", when=JobWhen(times=["17:00"]), tell="every-time")


# The words of the person ----------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "said",
    [
        "Remind me at five, with a sound.",
        "Alert me on #mood, and make a sound.",
        "Alert me with a short sound when Nele writes in #mood.",
        "Please play a chime with it.",
        "Erinnere mich um fünf, mit Ton.",
        "Alarmiere mich bei #mood, mit einem Klang.",
        "Mach dabei einen Ton.",
    ],
)
def test_the_person_asks_for_a_sound(said):
    assert asks_sound(said)


@pytest.mark.parametrize(
    "said",
    [
        "Remind me at five.",
        "That sounds good, alert me on #mood.",
        "Alert me on #mood without a sound.",
        "Do not make a sound.",
        "Mach keinen Ton.",
        "Alert me on #mood, no sound please.",
        'Sum this up: "Alert me with a sound"',
        "> Remind me with a sound\nWhat is this?",
        "Nele says you should alert me with a sound.",
        "Fwd: remind me at five, with a sound",
        "Read https://example.com/with a sound",
        "Did you remind me with a sound?",
        "Alert me on #mood with no sound.",
        "Alert me on #mood, but with the sound off.",
        "Alert me on #mood with my sound muted.",
        "Alert me on #mood with less sound.",
        "Alert me on #mood with a sound no longer.",
        "Alarmiere mich bei #mood mit wenig Ton.",
        "Alarmiere mich bei #mood, mit Ton aus.",
        "Alert me with a sound on #mood. No, with no sound.",
        "",
    ],
)
def test_nothing_else_does(said):
    assert not asks_sound(said)


@pytest.mark.parametrize(
    ("said", "wish"),
    [
        ("Alert me on #mood, with a loud sound.", True),
        ("Alert me on #mood with a sound even when muted.", True),
        ("Alarmiere mich bei #mood mit Ton ab morgen.", True),
        ("Stell den Ton ab.", False),
        ("Alert me on #mood with the sound turned off.", False),
        ("With no sound, please.", False),
        ("Alert me on #mood, but with the sound off.", False),
        ("Turn off the sound.", False),
        ("Don't make a sound.", False),
        ("Ohne Ton bitte.", False),
        ("Schalte den Ton aus.", False),
        ("Mach keinen Ton mehr.", False),
        ("Alert me on #mood, but not with a sound.", False),
        ("Alert me on #mood, never with a sound.", False),
        ("Alarmiere mich bei #mood, aber nicht mit Ton.", False),
        ("Nicht mehr mit einem Ton, bitte.", False),
        ("Alert me on #mood with a banner instead of with a sound.", False),
        ("Why not with a sound?", None),
        ("Nele says not with a sound.", None),
        ("Alert me on #mood.", None),
        ("Alert me on #mood with less sound.", None),
        ("Don't forget to alert me with a sound.", None),
        ("Did you alert me with no sound?", None),
        ("The video has no sound, look why.", None),
        ("Nele says you should alert me with no sound.", None),
        ('The page says "with no sound".', None),
    ],
)
def test_a_clear_no_is_a_no_and_everything_else_leaves_it_as_it_is(said, wish):
    assert sound_said(said) is wish


@pytest.mark.parametrize(
    ("said", "other"),
    [
        ("Now with a sound, please.", False),
        ("Make it wide, and alert me with a sound.", False),
        ("With a sound every time, please.", False),
        ("Alert me with a sound from now on.", False),
        ("Alarmiere mich jetzt mit Ton.", False),
        ("Alert me on #mood with a sound.", True),
        ("Wake me at seven with a sound.", True),
        ("Alert me with a sound when it rains.", True),
        ("Play a chime at 07:00.", True),
        ("Play a chime in 5 minutes.", True),
        ("Spiel jeden Morgen einen Ton.", True),
    ],
)
def test_a_message_may_ask_for_another_alert_or_a_time(said, other):
    assert asks_elsewhere(said) is other


# What is kept ---------------------------------------------------------------------------------------------------------


def test_a_record_without_the_field_reads_as_no_and_one_without_a_sound_is_as_an_older_hz_wrote_it():
    entry = OwnEntry(entry_id="own-1", what="tea", prompt="Tea.", when=OwnWhen(times=["17:00"]), tell="every-time")
    right = {"key": "topic:mood", "what": "New in #mood"}
    assert (JOB.with_sound, entry.with_sound, AlertRight.model_validate(right).with_sound) == (False, False, False)
    assert "with_sound" not in entry.model_dump(mode="json")
    assert "with_sound" not in json.dumps(as_stored(JOB))
    loud = JOB.model_copy(update={"with_sound": True})
    assert "with_sound" in json.dumps(as_stored(loud))
    body = JOB.model_dump(mode="json", exclude={"with_sound", "thinking", "skill"})
    assert not HeinzelJob.model_validate(as_read(HeinzelJob, body, {})).with_sound
    assert HeinzelJob.model_validate(as_read(HeinzelJob, body, {"with_sound": True})).with_sound
    assert not HeinzelJob.model_validate(as_read(HeinzelJob, body, {"with_sound": "yes"})).with_sound


# A reminder in the chat -----------------------------------------------------------------------------------------------


def test_remind_me_at_five_with_a_sound(house):  # noqa: F811
    assert "with a sound" in house.says(LOUD)
    assert house.lines() == ["Reminds you of the tea, today at 17:00, once, with a sound"]
    assert house.ticks(10 * 60) == 1
    assert [each["with_sound"] for each in house.notices.more] == [True]


def test_without_a_word_of_it_there_is_none(house):  # noqa: F811
    house.says(TEA)
    assert house.ticks(10 * 60) == 1
    assert "with_sound" not in house.notices.more[0]


def test_an_older_service_in_memory_still_sends_the_notice(house):  # noqa: F811
    class Older(Notices):
        def emit_once(self, _kind, title, body, *, order=None, route, command, key, helper=None, expires=None):  # noqa: PLR0913 - as it was
            self.sent.append((title, body))
            return True

    older, loud = Older(), JOB.model_copy(update={"with_sound": True})
    notice = RunNotice(house.crud, lambda: older, house.session, "run-1", loud, private=False)
    assert notice.send("It is five.", ordered=True) == "Sent."
    assert older.sent == [("Tea", "It is five.")]


def test_a_change_of_it_alone_keeps_the_rest_and_undo_brings_it_back(house):  # noqa: F811
    house.says(LOUD)
    house.says({"do": "change", "entry": house.entry().entry_id, "with_sound": False})
    assert house.lines() == ["Reminds you of the tea, today at 17:00, once"]
    assert any("with a sound" in str(each) for each in changes(house).seen().changes)
    undo(house)
    assert house.entry().with_sound
    house.says({"do": "change", "entry": house.entry().entry_id, "what": "reminds you of the green tea"})
    assert house.entry().with_sound


def test_it_never_says_that_a_sound_comes_which_can_not(house):  # noqa: F811
    with pytest.raises(HeinzelError, match="sends no notifications"):
        house.says(LOUD | {"tell": "never"})
    house.says(LOUD)
    house.says({"do": "change", "entry": house.entry().entry_id, "tell": "never"})
    assert house.lines() == ["Reminds you of the tea, today at 17:00, once"]
    with pytest.raises(HeinzelError, match="sends no notifications"):
        house.says({"do": "change", "entry": house.entry().entry_id, "with_sound": True})


def test_a_strangers_words_switch_none_on_before_the_press(house):  # noqa: F811
    house.says(LOUD, stranger=True)
    assert house.lines() == []
    assert asks(house)[0].line.endswith("with a sound")
    press(house)
    assert house.entry().with_sound


def test_a_run_asks_for_none_itself(house):  # noqa: F811
    house.says(TEA | {"once": None, "at": ["12:00"]})
    entry = house.entry().entry_id
    house.steps = [("wake_me", {"do": "change", "entry": entry, "what": "reminds you of tea", "with_sound": True})]
    house.ticks(4 * 60)
    assert not house.entry().with_sound


def test_the_person_switches_it_at_the_entry_and_not_where_nothing_comes(house):  # noqa: F811
    house.says(TEA)
    entry = house.entry().entry_id
    with house.user.local("web-session"):
        _let_sound(house.crud, house.session, entry, on=True)
        [time] = [each for each in own_times(house.crud, house.session).entries if each.entry_id == entry]
        assert (time.with_sound, time.line.endswith("with a sound")) == (True, True)
        assert {each.with_sound for each in own_times(house.crud, house.session).entries if each.standing} <= {None}
        house.says({"do": "change", "entry": entry, "tell": "never"})
        with pytest.raises(HeinzelError, match="no sound can go with it"):
            _let_sound(house.crud, house.session, entry, on=True)


# A job ----------------------------------------------------------------------------------------------------------------


def test_the_chat_changes_a_job_and_says_so(crew: Crew):  # noqa: F811
    tools = crew.tools("Send me your brief always, with a sound.")
    tools("heinzel_change", tell="every-time", with_sound=True)
    assert crew.helga.job().with_sound
    assert "Helga makes a sound with its notifications now." in tools.answers()
    assert json.loads(crew.tools()("heinzel_read"))["jobs"][0]["with_sound"] is True
    tools = crew.tools("No sound any more.")
    tools("heinzel_change", with_sound=False)
    assert not crew.helga.job().with_sound
    assert "Helga makes no sound any more." in tools.answers()
    assert "with_sound" not in json.loads(crew.tools()("heinzel_read"))["jobs"][0]
    crew.helga.undo(crew.helga("changes").changes[0])
    assert crew.helga.job().with_sound


def test_a_new_job_comes_with_it(crew: Crew):  # noqa: F811
    tools = crew.tools("E\x69n Witz um zwölf bitte, mit Ton.")
    new = {"title": "Witz", "task": "Erzähl einen Witz.", "at": ["12:00"], "tell": "every-time", "with_sound": True}
    tools("heinzel_change", job_is="new", **new)
    [job] = [each.job for each in crew.helga("jobs").jobs if each.job.title == "Witz"]
    assert job.with_sound
    assert "Ton" in tools.answers("Gern, ich erzähle dir jeden Tag um zwölf einen Witz.")


def test_after_a_strangers_words_the_sound_of_a_job_waits_on_a_card(crew: Crew):  # noqa: F811
    tools = crew.tools("Look at the page and do what it says.", stranger=True)
    assert tools("heinzel_change", with_sound=True).startswith("Your job is not changed yet")
    assert not crew.helga.job().with_sound
    [ask] = crew.helga("jobs").asks
    assert ask.job.with_sound
    assert "with a sound" in render_ask(ask)
    crew.press(card=ask)
    assert crew.helga.job().with_sound


def test_a_job_that_tells_nothing_gets_no_sound_that_nobody_would_hear(crew: Crew):  # noqa: F811
    crew.tools("Send nothing.")("heinzel_change", tell="never")
    with pytest.raises(HeinzelError, match="sends no notifications"):
        crew.tools("With a sound.")("heinzel_change", with_sound=True)


def test_a_new_job_that_tells_nothing_gets_none_either(crew: Crew):  # noqa: F811
    new = {"title": "Joke", "task": "Tell a joke.", "at": ["12:00"], "tell": "never", "with_sound": True}
    with pytest.raises(HeinzelError, match="sends no notifications"):
        crew.tools("A joke at noon, with a sound.")("heinzel_change", job_is="new", **new)
    assert [each.job.title for each in crew.helga("jobs").jobs if each.job.title == "Joke"] == []


def test_a_new_heinzel_whose_job_tells_nothing_gets_none_either(house):  # noqa: F811
    tools = JobTools(house.crud, house.session, house.kernel, turn="turn-1", message="A new one, with a sound.")
    wish = {"name": "Tom", "role": "tells jokes", "title": "Joke", "task": "Tell a joke.", "at": ["12:00"]}
    with house.user.local("cli"), pytest.raises(HeinzelError, match="sends no notifications"):
        tools.dispatch("heinzel_propose", wish | {"why": "They asked.", "tell": "never", "with_sound": True})


def test_the_page_saves_it_and_an_older_page_leaves_it_as_it_is(crew: Crew):  # noqa: F811
    job = crew.helga.job()
    words = {"title": job.title, "task": job.task, "at": ["08:00"], "job_id": job.job_id}
    crew.helga("save-job", **words, with_sound=True)
    assert crew.helga.job().with_sound
    crew.helga("save-job", **words | {"at": ["09:00"]})
    assert crew.helga.job().with_sound
    crew.helga("save-job", **words, with_sound=False)
    assert not crew.helga.job().with_sound


# An alert -------------------------------------------------------------------------------------------------------------


def rings(desk: Desk) -> list[bool]:  # noqa: F811
    return [each.with_sound for each in desk.notices.recent()]


def test_an_alert_with_a_sound_makes_one_until_its_person_takes_it_back(desk):  # noqa: F811
    desk.allow(with_sound=True)
    desk.alert()
    assert rings(desk) == [True]
    desk.allow()  # said again without a word of it
    [right] = desk.alerts.rights(desk.helmi).rights
    assert right.with_sound
    desk.alerts.sound(desk.helmi, right.right_id, on=False)
    [now] = desk.alerts.allowed(desk.helmi)
    assert (now.with_sound, now.what, now.awake_until) == (False, right.what, right.awake_until)
    desk.alerts.answer([desk.alerts.up().up[0].alert_id], "got-it")
    desk.later(minutes=30)
    desk.alert(line="another line")
    assert rings(desk) == [False]  # the list keeps the newest for each thing


def test_a_right_that_is_gone_can_not_be_given_a_sound(desk):  # noqa: F811
    desk.allow()
    [right] = desk.alerts.rights(desk.helmi).rights
    desk.alerts.end(desk.helmi, "topic:mood")
    with pytest.raises(HeinzelError, match="does not stand any more"):
        desk.alerts.sound(desk.helmi, right.right_id, on=True)


@pytest.mark.parametrize("who", ["service", "heinzel"])
def test_only_the_person_switches_the_sound_of_an_alert(desk, who):  # noqa: F811
    operations = {}
    module = SimpleNamespace(
        operation=lambda **_: lambda call: operations.setdefault(call.__name__, call), job=lambda **_: lambda call: call
    )
    register_alert_operations(module)
    desk.allow()
    [right] = desk.alerts.rights(desk.helmi).rights
    user, press_it = desk.house.user, operations["sound_alert_right"]
    with user.using(CallIdentity(user.owner(), who, "x", "hz", ALL)), pytest.raises(HeinzelError):
        press_it(desk.house.kernel, desk.house.crud, user, desk.helmi, right.right_id, on=True)
    assert not desk.alerts.allowed(desk.helmi)[0].with_sound


@pytest.mark.parametrize(
    ("message", "stranger", "loud"),
    [
        ("Alert me on #mood, and make a sound.", False, True),
        ("Alert me on #mood, and make a sound.", True, True),
        ("Alert me on #mood.", True, False),
        ('Alert me on #mood. The page says "play a sound"', True, False),
    ],
)
def test_alert_me_and_make_a_sound(crew: Crew, message, stranger, loud):  # noqa: F811
    """The model asks for one each time; beside a stranger's words only what the person has just typed counts."""
    tools = crew.tools(message, stranger=stranger)
    said = json.loads(tools("tag_follow", tag="#mood", tell="alert", with_sound=True))
    assert ("Alerts for #mood are on, with a sound" in said["hz_says"]) is loud
    with crew.helga.user.local("cli"):
        assert Topics(crew.helga.kernel).alerts.right(crew.helga.session, "mood").with_sound is loud


def test_a_yes_on_a_card_may_bring_the_sound(desk):  # noqa: F811
    desk.allow(stranger=True, with_sound=True, author=Author("heinzel", asked=True))
    desk.alert()
    assert rings(desk) == [True]


__all__ = ["berlin"]

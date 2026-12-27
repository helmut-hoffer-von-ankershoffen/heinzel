"""After a change in the chat there is one line: hz's own, with what stands now and the next time (ADR 0198)."""

from datetime import datetime, timedelta

import pytest

from heinzel.modules.heinzel import _said_changes, _said_language
from heinzel.modules.heinzel._job_journal import JobJournal
from heinzel.modules.heinzel._said_changes import SAID, job_line, soon
from tests.unit.modules.heinzel_change_test import BRIEF, helga  # noqa: F401 - the Heinzel, by its name
from tests.unit.modules.heinzel_other_test import two  # noqa: F401

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]

ONE = "Done."


def test_the_heinzel_is_on_again_and_one_line_says_it(helga, monkeypatch):  # noqa: F811
    """The person had “Saved. The job … State: on. Before: paused.” and the model's own “Done: …” below it."""
    monkeypatch.setattr(_said_changes, "left_today", lambda *_: [])  # what is left of today depends on the hour
    tools = helga.tools("turn-1")
    tools.dispatch("job_change", {"every_minutes": 120, "from": "07:00", "to": "22:00", "paused": True})
    assert tools.with_changes(ONE) == (
        "Helga is paused. Its times once it is on again: every 2 hours from 07:00 to 22:00. Before: every day at 07:00."
    )
    tools = helga.tools("turn-2")
    heard = tools.dispatch("job_change", {"paused": False})
    said = tools.with_changes(ONE)
    assert said.startswith("Helga is on again: every 2 hours from 07:00 to 22:00. Next: ")
    assert "\n" not in said
    assert said in heard  # the model hears the very line, so that it does not say it again
    assert heard.endswith(SAID)


def test_what_the_model_has_to_say_besides_stays(helga, monkeypatch):  # noqa: F811
    monkeypatch.setattr(_said_changes, "left_today", lambda *_: [])  # what is left of a day has its own tests
    tools = helga.tools("turn-1")
    tools.dispatch("job_change", {"at": ["06:30"]})
    first, answer = tools.with_changes("And your train is late today.").split("\n\n")
    assert first.startswith("Helga runs every day at 06:30 now. Before: every day at 07:00. Next: ")
    assert first.endswith("06:30.")
    assert answer == "And your train is late today."


def test_without_a_change_the_one_word_stays_the_answer(helga):  # noqa: F811
    tools = helga.tools("turn-1")
    assert tools.with_changes(ONE) == ONE
    tools.dispatch("job_change", {"at": ["06:30"]})
    heard = tools.dispatch("job_change", {"at": ["07:00"]})
    assert "again as it was before" in heard
    assert tools.with_changes("It is as it was.") == "It is as it was."


def test_a_heinzel_with_two_jobs_names_the_one_that_is_different(helga, monkeypatch):  # noqa: F811
    monkeypatch.setattr(_said_changes, "left_today", lambda *_: [])  # what is left of a day has its own tests
    helga("save-job", title="Evening brief", task="Say what is left.", at=["19:00"])
    tools = helga.tools("turn-1")
    tools.dispatch("job_change", {"job_id": BRIEF.job_id, "paused": True})
    assert tools.with_changes(ONE) == f"“{BRIEF.title}” is paused."


def test_the_end_of_an_answer_reads_nothing_any_more(helga, monkeypatch):  # noqa: F811
    """What was changed is saved by then; a journal that can't be read must not take the answer away."""
    tools = helga.tools("turn-1")
    tools.dispatch("job_change", {"at": ["06:30"]})
    tools.dispatch("role_change", {"role": "Look after my mornings."})
    monkeypatch.setattr(JobJournal, "_events", None)
    monkeypatch.setattr(_said_language, "profile_of", None)
    assert tools.with_changes("Good morning.").startswith("Helga is there for something else now: ")


def test_a_name_and_words_are_only_themselves(helga):  # noqa: F811
    """They stand where Markdown is read, so a link in them would be one."""
    with helga.user.local("cli"):
        [before] = JobJournal(helga.crud).standing(helga.session).jobs
    now = type(before)(BRIEF.model_copy(update={"title": "[Mail](https://example.com)"}), paused=False)
    line = job_line("*Helga*", before, now, only=True)
    assert "[Mail](" not in line
    assert "*Helga*" not in job_line("*Helga*", before, type(before)(before.job, paused=True), only=True)


@pytest.mark.parametrize(
    ("ahead", "words"),
    [
        (timedelta(minutes=30), "19:00"),
        (timedelta(hours=12, minutes=30), "tomorrow at 07:00"),
        (timedelta(days=2, hours=12, minutes=30), "Monday at 07:00"),
        (timedelta(days=6, hours=12, minutes=30), "1 January at 07:00"),
    ],
)
def test_the_next_time_as_a_person_says_it(ahead, words):
    now = datetime(2026, 12, 25, 18, 30).astimezone()
    assert soon(now + ahead, now) == words


# A card that is not what was asked for ------------------------------------------------------------------------------


def test_the_model_hears_what_the_card_says_and_puts_a_wrong_one_right_itself(helga):  # noqa: F811
    tools = helga.tools("turn-1")
    asked = {
        "name": "Anton",
        "role": "Says the time.",
        "title": "Hourly time",
        "task": "Say what time it is.",
        "every_minutes": 60,
        "from": "07:00",
        "to": "22:00",
    }
    heard = tools.dispatch("heinzel_propose", asked)
    assert "The card says: Anton, “Hourly time” runs every hour from 07:00 to 22:00." in heard
    assert "call this tool once more now" in heard
    again = {key: value for key, value in asked.items() if key not in {"from", "to"}}
    assert "every hour, on the hour, day and night" in tools.dispatch("heinzel_propose", again)
    [ask] = helga("jobs").asks  # and there is only the right one
    assert ask.heinzel.jobs[0].when.first is None
    tools.dispatch("heinzel_propose", asked | {"name": "Berta"})
    helga.tools("turn-2").dispatch("heinzel_propose", asked | {"title": "Another"})
    assert [each.heinzel.name for each in helga("jobs").asks] == [
        "Anton",
        "Berta",
        "Anton",
    ]  # another wish stands beside


@pytest.mark.parametrize(
    ("wish", "answer"),
    [
        ({"every_minutes": 120, "from": "07:00", "to": "22:00"}, "Every 2 hours from 07:00 to 22:00"),
        ({"task": "Say it in Latin."}, "Anton would do that from the next time on"),
        ({"state": "pause"}, "Anton would take a break, with no end set"),
        ({"state": "retire"}, "Anton would retire, and you can bring it back on its page"),
    ],
)
def test_the_answer_above_a_card_is_what_will_be_and_the_press(two, wish, answer):  # noqa: F811
    """“The card for Anton is right below. Pressing its button makes Anton …” said what the card says already."""
    heard = two.says(**wish)
    assert f"like “{answer}. One press and it counts.”" in heard
    assert "describe neither it nor its button" in heard


def test_starting_again_says_when_it_comes(two):  # noqa: F811
    two.says(state="pause")
    two.press()
    assert "“Anton would start again: every hour, on the hour, day and night. One press" in two.says(state="resume")


def test_a_card_about_its_own_job_says_what_it_holds_too(helga):  # noqa: F811
    heard = helga.tools("turn-1", stranger=True).dispatch("job_change", {"at": ["06:30"]})
    assert "like “Every day at 06:30. One press and it counts.”" in heard
    assert "call this tool once more now" in heard


@pytest.mark.parametrize(
    ("message", "said"),
    [
        ("Pause Helga", "Helga is paused."),
        ("Can you pause Helga?", "Helga is paused."),
        ("Kannst du Helga pausieren?", "Helga macht Pause."),
        ("Mach du mal Pause, Helga", "Helga macht Pause."),
    ],
)
def test_a_word_of_both_languages_tells_none(helga, message, said):  # noqa: F811
    tools = helga.tools("turn-1", message=message)
    tools.dispatch("job_change", {"paused": True})
    assert tools.with_changes(ONE).startswith(said)

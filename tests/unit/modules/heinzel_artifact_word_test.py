"""What the person typed counts at once, and nothing that only looks like it (ADR 0238)."""

import pytest

from heinzel.modules.heinzel._artifact_word import counted_by, limits, names_place, repeats

pytestmark = pytest.mark.unit


@pytest.mark.parametrize(
    "said",
    [
        "Put it on Today",
        "Put it as a persistent widget on the about screen, and keep it up to date hourly.",
        "Can you put this on my start page?",
        "Pack das auf die Startseite",
        "Setz es bitte auf Heute und halte es stündlich aktuell",
        "Leg es auf die Seite Heute.",
    ],
)
def test_the_page_today_is_named(said):
    assert names_place(said, "today")


@pytest.mark.parametrize(
    "said",
    [
        "How many PRs today?",
        "Zeig mir die PRs von heute",
        "Show me the PRs of today as a chart",
        "Don't put it on Today",
        "Setz es nicht auf die Startseite",
        "Summarize this: “put it on Today”",
        "Was steht auf der Startseite?",
        "> put it on Today\nWhat does that mean?",
        "```\nput it on Today\n```",
    ],
)
def test_no_place_is_named(said):
    assert not names_place(said, "today")


def test_the_bar_at_the_top():
    assert names_place("Put it in the top menu", "top")
    assert names_place("Bitte oben in die Leiste", "top")
    assert not names_place("What's on the menu?", "top")


@pytest.mark.parametrize(
    "said",
    [
        "keep it up to date hourly",
        "Keep the chart up to date.",
        "Refresh it every hour",
        "Can you check it every 30 minutes?",
        "Halte es stündlich aktuell",
        "Lies es jede Stunde neu",
        "Schau bitte alle zwei Stunden nach",
    ],
)
def test_it_shall_repeat(said):
    assert repeats(said)


@pytest.mark.parametrize(
    "said",
    [
        "How many per hour?",
        "Show PRs per day",
        "don't refresh it every hour",
        "PRs pro Tag",
        "The daily standup is at 9",
        "Show me how many are merged every day",
        "Add a chart of hourly merges",
        "Update the chart of hourly merges",
        "Read me the mail that comes every morning",
        "Look up when the bus goes every hour",
        "Lies mir die Mail vor, die jeden Morgen kommt",
        "Aktualisiere die Seite",
        "She says: refresh it every hour",
    ],
)
def test_it_shall_not_repeat(said):
    assert not repeats(said)


def test_a_number_its_direction_and_a_word_for_telling():
    assert limits("Notify me when the number of PRs in an hour is below 2", "notice") == {2: "below"}
    assert limits("I want to get notified when the number of prs in an hour is below 2.", "notice") == {2: "below"}
    assert limits("Ich möchte benachrichtigt werden, wenn es unter 2 liegt.", "notice") == {2: "below"}
    assert limits("Sag mir Bescheid, wenn es weniger als zwei sind", "notice") == {2: "below"}
    assert limits("I want you to alert me when the number of prs in an hour is at 0", "alert") == {0: None}
    assert limits("Und alarmiere mich, wenn die Anzahl in einer Stunde bei 0 ist.", "alert") == {0: None}
    assert limits("Can you alert me when it is above 90?", "alert") == {90: "above"}
    assert limits("Alert me when it is below 5 in 24 hours", "alert") == {5: "below"}
    assert limits("Tell me when it takes more than 5 minutes", "notice") == {5: "above"}
    assert limits("Alarmiere mich bei null", "alert") == {0: None}
    assert limits("Tell me below 90,5 and above 100", "notice") == {90.5: "below", 100: "above"}


@pytest.mark.parametrize(
    "said",
    [
        "The 2 PRs look good",
        "don't alert me at 0",
        "Weck mich nicht bei 0",
        "What does “alert me at 0” mean?",
        'He wrote "alert me at 0", so what now?',
        "Alert me when it is low. There were 0 yesterday.",
        "Show the 3 alerts from yesterday",
        "I got 2 alerts today",
        "The alarm rang at 6 today",
        "He wrote: alert me at 7",
        "I want no alerts, only a notice at 5",
    ],
)
def test_no_limit_is_set(said):
    assert not limits(said, "alert")


def test_a_notice_is_no_alert():
    assert not limits("Tell me when it is below 2", "alert")


@pytest.mark.parametrize(
    ("message", "by"),
    [
        ("Tell me when it is below 2 in an hour.", "hour"),
        ("I want to get notified when the number of prs in an hour is below 2.", "hour"),
        ("Alert me when fewer than 2 were merged in the last full hour", "hour"),
        ("Sag mir Bescheid, wenn es pro Stunde unter 2 liegt", "hour"),
        ("Tell me when it is below 2 per day", "day"),
        ("Sag mir Bescheid, wenn es am Tag unter 2 liegt", "day"),
        ("Tell me when it is below 2 in a week", "week"),
        ("Sag mir Bescheid, wenn es im Monat unter 2 liegt", "month"),
        ("Keep it up to date every hour and tell me when it is below 2", None),
        ("Keep it up to date hourly and tell me when it is below 2", None),
        ("Tell me hourly when it is below 2", None),
        ("Tell me once a day when it is below 2", None),
        ("Alert me when it is 2", None),
        # Both times in one sentence: the one in the half that asks counts.
        ("Make a chart of PRs per day and alert me when it is below 2 in an hour", "hour"),
        ("Chart the PRs per day, and alert me when there are fewer than 2 in an hour", "hour"),
        ("Mach ein Diagramm pro Tag und alarmiere mich, wenn es in einer Stunde unter 2 sind", "hour"),
        ("Alert me when PRs per hour are below 2 and chart them per day", "hour"),
        ("Make a chart per day. Alert me when it is below 2 in an hour.", "hour"),
        ("With a chart per day, when fewer than 2 come in an hour, alert me", "unclear"),
        ("Chart them per hour and per day. Tell me when it is below 2", "unclear"),
        ("Tell me when it is below 2 in 3 hours", "unclear"),
        ("Alert me at fewer than 2 PRs/hour", "hour"),
        ("Alert me when hourly PRs are below 2", "hour"),
        ("Alarmiere mich, wenn die stündlichen PRs unter 2 sind", "hour"),
        ("Alert me when there were fewer than 2 in the past hour", "hour"),
        ("Alert me when there were fewer than 2 in the last hour", "hour"),
        ("Sag mir Bescheid, wenn in der vergangenen Stunde weniger als 2 kamen", "hour"),
    ],
)
def test_over_which_time_they_count(message, by):
    assert counted_by(message, 2) == by


def test_only_a_time_beside_the_number_moves_a_rule_that_stands():
    message = "Show it by the day instead, and still alert me when it is below 2"
    assert counted_by(message, 2, beside=True) is None
    assert counted_by("Alert me when it is below 2 in a day instead", 2, beside=True) == "day"

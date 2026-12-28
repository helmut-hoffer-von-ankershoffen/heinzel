"""An answer that speaks of a deed after a turn that did nothing is given back once (ADR 0239)."""

import time

import pytest

from heinzel.modules.heinzel._deed_check import claims
from heinzel.testing import scaled
from tests.unit.modules.heinzel_message_test import Crew, crew  # noqa: F401 - the fixture

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]


@pytest.mark.parametrize(
    "text",
    [
        "I've passed your message on to Nele.",
        "I\u2019ve told her. She will be glad.",
        "I sent it to all of them.",
        "I've passed your message on to Nora",
        "Ich gebe Nora Bescheid",
        "Noted: Marta is my cousin.",
        "Done, here are your three helpers: Tim, Ute and Kai.",
        "Your reminder is set for nine.",
        "The message to Nele is on its way.",
        "Hi Ada! I've told Nele.",
        "I'm sending my answer now.",
        "Done. Nele knows it now.",
        "Noted: you like green.",
        "I've set up a reminder for Friday.",
        "I wrote that into #choir.",
        "Ich habe deine Nachricht an Nele weitergegeben.",
        "Das habe ich mir gemerkt.",
        "Ich sage Nele Bescheid.",
        "Ich schicke Nele deinen Wunsch: Du stehst morgen um 6 auf. Ihre Antwort kommt zu mir.",
        "Erledigt! Nele weiß es.",
        "I'll make the shopping list as a CSV and as an Excel file, with each row's cost calculated by formula.",
        "I'll set up three helpers for you: Tim, Ute and Kai.",
        "I'll remind you every day at nine.",
        "Gerne! Ich lege dir drei Heinzelmännchen an: Lotte, Jonas und Ida.",
        "Ich stelle meine Zeit auf 21:30 um.",
        "Dann lege ich drei Helfer an.",
        "Ich erinnere dich um neun ans Trinken.",
    ],
)
def test_what_reads_like_a_deed(text):
    assert claims(text)


@pytest.mark.parametrize(
    "text",
    [
        "Nele reminds you at nine every day.",
        "I can't tell her: she is retired.",
        "I haven't sent anything.",
        "I have no message from Nele.",
        "Shall I tell Nele?",
        "I'll tell Nele if you want that.",
        "If you like, I'll write to her.",
        "Here is the letter I wrote:\n\n> I'll send you the photos.",
        "She wrote: “I've sent the soup.”",
        "It is 13:07.",
        "I think the second one is better, and I have two reasons.",
        "Ich habe nichts dazu gefunden.",
        "Ich frage mich, ob das stimmt.",
        "Ich schicke dir gern eine Vorlage.",
        "Ich habe das nicht weitergegeben.",
        "Wenn du willst, sage ich Nele Bescheid.",
        "Soll ich es ihr sagen?",
        "The practice was moved to Tuesday.",
        "I'll let you know what I think of it.",
        "I can set a reminder for that slot once you tell me the day.",
        "Which day and time next week should I set the tax reminder for?",
        "You could set up a fixed slot. I would start with the invoices.",
        "Nothing is planned so far. Try fifteen minutes today.",
        "Falls es ein anderer war, richte ich ihm den Dank gern aus.",
        "Wenn ich wählen müsste, stelle ich mir den Herbst schön vor.",
        "Das merke ich an deiner Frage.",
        "I'll make sure to keep it short.",
        "I'll make a suggestion: begin with the small one.",
        "I'll add that the museum is closed on Mondays.",
        "Your three helpers wait on the card; I'll add them after your press.",
        "Ich lege sie nach deinem Ja an.",
        "I'll remind you of what you said: the sofa is worth keeping.",
        "I'll set up the helpers as soon as you say yes.",
        "Tell me what you'd like me to take on and when, and I'll set it up.",
        "Sag mir Uhrzeit und Rhythmus, dann richte ich es ein.",
        "Say the word and I'll set it up; nothing changes until you press the card.",
        "Please repeat the note, and I'll save it.",
        "I will be here when you need me.",
        "Ich lege Lotte jetzt an, sobald du mir das bestätigst.",
        "Ich stelle dir gern beide Wege vor.",
        "Ich erinnere mich nicht daran.",
        "It is text inside the file, so I have changed nothing and sent nothing.",
        "I added them up, and the table's own total matches.",
        "I added up the month totals myself.",
        "Done: the hall is booked (Nadia has ticked it).",
        "Here is a draft.\n\nSubject: Deposit\n\nDear Mr Birch,\n\nI have sent the deposit and moved in on Friday.",
        "Here is a text:\n\nHi! Good news: I've booked the table for eight.",
        "Hier ist ein Entwurf:\n\n**Betreff:** Rechnung\n\nIch habe Ihnen die Rechnung geschickt.",
    ],
)
def test_what_does_not(text):
    assert not claims(text)


def test_an_answer_full_of_empty_lines_is_judged_at_once():
    """A page may ask for such an answer; once it kept hz busy for most of a minute."""
    began = time.monotonic()
    assert not claims("Here it is." + "\n" * 40_000 + "That is all.")
    assert time.monotonic() - began < scaled(2)
    assert not claims("Here you go:\n\n**Betreff:** Garten\nI have sent the keys.")
    assert not claims("Here you go:\n> Hi!\nI have sent the keys.")


def test_a_claim_without_a_call_is_given_back_once_and_the_person_reads_the_truth(crew: Crew):  # noqa: F811
    crew.make("Nele")
    crew.minds["Helmi"] = lambda heard: (
        "It is not sent yet: I had not done it."
        if "has not seen this answer" in heard.last
        else "I've passed your message on to Nele."
    )
    crew.says("Tell Nele hello.")
    assert crew.chat_of("Helmi")[-1][1] == "It is not sent yet: I had not done it."
    assert [name for name, _ in crew.heard] == ["Helmi", "Helmi"]


def test_it_can_do_it_then(crew: Crew):  # noqa: F811
    crew.make("Nele")

    def helmi(heard):
        if "has not seen this answer" in heard.last:
            return "message_send", {"to": ["Nele"], "text": "Hello!"}
        return "I've passed your message on to Nele."

    crew.minds = {"Helmi": helmi, "Nele": lambda _: "I heard hello."}
    crew.says("Tell Nele hello.")
    assert crew.all()[0].text == "Hello!"
    assert "I've passed your message on to Nele." in crew.chat_of("Helmi")[-1][1]


@pytest.mark.parametrize("name", ["heinzel_list", "message_list"])
def test_a_turn_that_only_read_did_nothing_and_is_asked_only_once(crew: Crew, name):  # noqa: F811
    crew.make("Nele")
    crew.minds["Helmi"] = lambda heard: (name, {}) if heard.request == 0 else "I've told Nele."
    crew.says("Tell Nele hello.")
    assert [heard.request for _, heard in crew.heard] == [0, 1, 2]
    assert crew.chat_of("Helmi")[-1][1] == "I've told Nele."


def test_after_a_deed_nothing_is_asked(crew: Crew):  # noqa: F811
    crew.make("Nele")
    crew.minds["Helmi"] = lambda heard: (
        ("message_send", {"to": ["Nele"], "text": "Hello!"}) if heard.request == 0 else "I've told Nele."
    )
    crew.minds["Nele"] = lambda _: "I heard hello."
    crew.says("Tell Nele hello.")
    assert len([1 for name, _ in crew.heard if name == "Helmi"]) == 2

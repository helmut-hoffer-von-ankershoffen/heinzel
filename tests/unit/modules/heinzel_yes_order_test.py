"""A plain yes to what the Heinzel has just offered is an order: it is done at the first yes (ADR 0239)."""

import asyncio
import contextlib
import json
import time
from functools import partial
from pathlib import Path
from types import SimpleNamespace

import pytest
from pydantic_ai import ModelRetry
from pydantic_ai.exceptions import UnexpectedModelBehavior, UsageLimitExceeded

from heinzel.modules.heinzel._crew_tools import CrewTools
from heinzel.modules.heinzel._direct_tools import what_it_did
from heinzel.modules.heinzel._engine import Outcome
from heinzel.modules.heinzel._session_models import MessageRequest
from heinzel.modules.heinzel._yes_order import YesOrder, is_yes, left_undone, the_offer
from heinzel.testing._timing import scaled
from tests.unit.modules.heinzel_message_test import Crew, crew  # noqa: F401 - the fixture
from tests.unit.modules.heinzel_own_schedule_test import berlin  # noqa: F401 - the fixture
from tests.unit.modules.heinzel_owner_cases_test import world  # noqa: F401 - the fixture

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]

OFFER = "A fine town.\n\nShall I save Porto as your place “home”?"
OFFER_DE = "Eine schöne Stadt.\n\nSoll ich Porto als deinen Ort „Zuhause“ speichern?"
NOT_YET = "Nothing has been saved yet, I only asked.\n\nShall I save Porto as your place “home”?"
NOT_YET_DE = "Es ist noch nichts gespeichert.\n\nSoll ich Porto als deinen Ort „Zuhause“ speichern?"
SAVES = ("named_place", {"do": "town", "place": "home", "town": "Porto"})
PRESSED = "You had offered them"


# Every one of these orders must also be held by the web outbox when delivery is delayed (ADR 0157).
QUEUED_YES = Path(__file__).resolve().parents[3] / "web/src/chat/yesOrder.vectors.json"


@pytest.mark.parametrize("text", json.loads(QUEUED_YES.read_text(encoding="utf-8")))
def test_yes_shared_with_the_chat_outbox(text: str) -> None:
    assert is_yes(text)


@pytest.mark.parametrize(
    "text",
    [
        *(
            "Yes",
            "Yes!",
            "yes please",
            "ok",
            "OK.",
            "sure",
            "Sure, go ahead!",
            "please do",
            "go ahead",
            "👍",
            "👍🏽",
            "Yes 👍",
            "ok 👌",
            "Yes, thanks",
        ),
        *(
            "Ja",
            "Ja!",
            "Ja bitte",
            "Ja, bitte.",
            "mach das",
            "Ja, mach das bitte",
            "Gerne",
            "Klar, mach mal",
            "Ja, danke",
        ),
    ],
)
def test_only_a_yes(text):
    assert is_yes(text)


@pytest.mark.parametrize(
    "text",
    [
        *("", "No", "Yes?", "Yes, but as work", "ok, and what is on today?", "thanks", "Not now", "yes " * 30),
        *("Nein", "danke", "Ja, aber Lisbon", "Ja oder nein", "bitte nicht", "mach das nicht"),
        *("ok 👎", "Yes 👎", "ok 🙄", "yes 😂", "Yes :(", "ok...", "ok…", "Yes /s", "“Yes”", "👍👎"),
    ],
)
def test_no_yes_or_more_than_one(text):
    assert not is_yes(text)


@pytest.mark.parametrize(
    ("answer", "offer"),
    [
        (OFFER, "Shall I save Porto as your place “home”?"),
        (OFFER_DE, "Soll ich Porto als deinen Ort „Zuhause“ speichern?"),
        (
            "**Do you want me to note that the bike is in the cellar?**",
            "Do you want me to note that the bike is in the cellar?",
        ),
        ("Good idea. If you like, I can remind you every day at 9.", "If you like, I can remind you every day at 9."),
        ("Shall I wear a green hat?", "Shall I wear a green hat?"),
        ("Möchtest du, dass ich dich jeden Tag um 9 erinnere?", "Möchtest du, dass ich dich jeden Tag um 9 erinnere?"),
        ("It is an \u2018easy\u2019 one, isn't it. Shall I note that?", "Shall I note that?"),
        ("From Ada: “Shall I bring a cake?”\n\nShe waits. Shall I note that down?", "Shall I note that down?"),
        ("> Shall I come at 8?\n\nShall I save Porto as home?", "Shall I save Porto as home?"),
        ("I know this:\n- the bike\n- the car\n\nShall I note that?", "Shall I note that?"),
    ],
)
def test_the_one_thing_it_offered(answer, offer):
    assert the_offer(answer) == offer


@pytest.mark.parametrize(
    "answer",
    [
        "",
        "Porto is a fine town.",
        "Shall I save Porto as home or work?",
        "Soll ich es als Zuhause oder als Arbeit speichern?",
        "Shall I save Porto as home? Shall I remind you to pack?",
        "Shall I save Porto? And what shall it be called?",
        "Shall I send Ada the note?",
        "Shall I delete the note?",
        "Soll ich die Notiz löschen?",
        "Shall I book the hotel?",
        "It costs 20 euros. Shall I do that?",
        "Then the folder is gone for good. Shall I go ahead?",
        "Shall I explain how that works?",
        "Soll ich dir das erklären?",
        "Shall I save " + "Porto " * 100 + "?",
        "Shall I do that?",
        "Shall I save it and call Ada?",
        "Shall I note it, then ask Ada?",
        "Soll ich Ada bitten, das zu speichern?",
        "Soll ich Ada bitten das zu notieren?",
        "The note goes to Ada by mail. Shall I save it?",
        "Shall I save Porto? That shares it with Ada.",
        "Shall I save your password?",
        "Shall I remind Ada?",
        "Shall I make a call about the note?",
        "Shall I make the note visible to Ada?",
        "Shall I add Ada to the guest list?",
        "Shall I change the appointment?",
        "Shall I set a reminder that texts Ada?",
        "Shall I create a task that writes to Ada every day?",
        "Shall I set up a daily task that gives Ada the news?",
        "Shall I save it, handing it to Ada?",
        "Shall I save Ada a seat?",
        "Wenn du magst, speichere ich es, gebe es Ada.",
    ],
)
def test_no_offer_or_one_that_is_not_pressed_for(answer):
    assert the_offer(answer) == ""


@pytest.mark.parametrize(
    "offer",
    [
        *("share the folder with Ada", "cancel the subscription", "throw away the note", "invite Ada to the chat"),
        *("forward this to Ada", "reply to Ada", "upload the file", "submit the form", "tweet that", "subscribe"),
        *("accept the invitation", "sign in", "open the page to the public", "empty the bin", "overwrite the file"),
        *("discard the draft", "reset your settings", "merge the pull request", "push the branch"),
        *("top up the credits", "order it", "tell Ada that you are ill", "write to Ada", "message Ada", "call Ada"),
        *("let Ada know", "install the plugin", "connect your calendar", "clear the list", "drop the old notes"),
        *("retire Nele", "run the script", "post it on Slack", "turn on access for the others"),
        *("die Einladung an Ada weiterleiten", "Ada einladen", "den Ordner freigeben", "den Termin absagen"),
        *("die Notiz verwerfen", "den Papierkorb leeren", "die Datei überschreiben", "Ada antworten"),
        *(
            "Ada Bescheid geben",
            "Ada schreiben",
            "den Ordner mit Ada teilen",
            "das Abo kündigen",
            "die Notiz wegwerfen",
        ),
    ],
)
def test_what_reaches_others_costs_or_is_gone_is_never_pressed_for(offer):
    german = offer.split()[-1].endswith("n") and offer != "sign in"
    leads = ("Soll ich", "Möchtest du, dass ich") if german else ("Shall I", "Do you want me to", "If you like, I can")
    assert [the_offer(f"{lead} {offer}?") for lead in leads] == [""] * len(leads)


@pytest.mark.parametrize(
    "offer",
    [
        *("Shall I save Porto as home?", "Shall I remember that Nele likes tea?", "Should I note this down?"),
        *("Shall I set Porto as “home”?", "Shall I make a note?", "Would you like me to create a daily task?"),
        *(
            "Shall I set up a reminder for 9?",
            "Shall I add milk to your shopping list?",
            "Shall I change my name to Mia?",
        ),
        *("Shall I change the look?", "Shall I put on a green hat?", "Shall I switch to dark mode?"),
        *("I can save it if you like.", "I can remind you at 9 if you like.", "Shall I set a timer?"),
        *("Soll ich mir das merken?", "Soll ich notieren, dass das Rad im Keller ist?", "Soll ich eine Notiz anlegen?"),
        *(
            "Soll ich eine tägliche Aufgabe einrichten?",
            "Soll ich einen grünen Hut tragen?",
            "Soll ich mein Aussehen ändern?",
        ),
        *("Soll ich Milch auf deine Einkaufsliste setzen?", "Wenn du magst, speichere ich Porto als Zuhause."),
        *("Ich kann dich um 9 erinnern, wenn du magst.", "Wenn du willst, kann ich das notieren."),
        *(
            "Möchtest du, dass ich Porto speichere?",
            "Soll ich Porto als dein Zuhause festlegen?",
            "Wenn du magst, lege ich eine Notiz an.",
        ),
    ],
)
def test_what_stays_here_with_an_undo_is_pressed_for(offer):
    assert the_offer(offer) == offer


@pytest.mark.parametrize(
    "answer",
    [
        *("Shall I save the draft to Gmail?", "Shall I save the page to Notion?", "Shall I store it in iCloud?"),
        *("Shall I note it in Jira?", "Shall I create a task in Jira?", "Shall I switch the house to dark mode?"),
        *("Shall I store your card number?", "This goes to Ada's phone. Shall I save it?"),
        *("Shall I save it in Larchbox?", "Shall I add a note to the wiki?", "Shall I note that in Larchbox?"),
        *("Shall I note that down in Larchbox?", "Shall I save it in Home Assistant?"),
        *(
            "Shall I add milk to the list on Ada's board?",
            "Shall I save it on your iPhone?",
            "Shall I store it at Ada's?",
        ),
        *("If you like, I can save it to “Larchbox”.", "It is in Jira now. Shall I note that?"),
        *("Shall I set a reminder in Larchbox to drink?", "Shall I remember 4111 1111 1111 1111?"),
        *("Soll ich den Entwurf in Gmail speichern?", "Soll ich die Seite in Notion speichern?"),
        *("Soll ich es in der iCloud speichern?", "Soll ich das in Jira notieren?"),
        *("Soll ich eine Aufgabe in Jira anlegen?", "Soll ich das Haus auf dunkel stellen?"),
        *("Soll ich deine Kartennummer speichern?", "Das geht auf Adas Handy. Soll ich es speichern?"),
        *("Soll ich das bei Larchbox speichern?", "Soll ich es auf deinem iPhone speichern?"),
        *("Möchtest du, dass ich das in Larchbox notiere?", "Wenn du magst, speichere ich es in Larchbox."),
    ],
)
def test_a_place_outside_hz_is_not_pressed_for(answer):
    assert the_offer(answer) == ""


@pytest.mark.parametrize(
    "offer",
    [
        *("Shall I add milk to your shopping list?", "Shall I save Porto in your places?", "Shall I keep it in mind?"),
        *("Shall I save your flat in Porto as “home”?", "Shall I save the café at the harbour as a place?"),
        *("Shall I note that the bike is in the cellar?", "Shall I make a note: the bike is in the cellar?"),
        *("Shall I make a note to water the plants in the yard?", "Shall I remind you on Monday to look in the oven?"),
        *(
            "Shall I remind you in two hours?",
            "Shall I set a reminder for Friday at 9:30?",
            "Shall I save it to my notes?",
        ),
        *(
            "Shall I switch the app to dark mode?",
            "Shall I change the list to Weekend?",
            "Shall I wear a hat in green?",
        ),
        *("Soll ich Porto als deinen Ort „Zuhause“ speichern?", "Soll ich das in deinen Notizen speichern?"),
        *("Soll ich meine Wohnung in Porto als Zuhause speichern?", "Soll ich dich am Montag an den Müll erinnern?"),
        *("Soll ich dich in zwei Stunden erinnern?", "Soll ich meinen Namen in Mia ändern?"),
        *("Soll ich notieren, dass das Rad im Keller ist?", "Soll ich Milch auf die Liste setzen?"),
    ],
)
def test_a_list_a_place_a_note_and_the_look_still_are(offer):
    assert the_offer(offer) == offer


@pytest.mark.parametrize(
    "answer",
    [
        "Here is a line for Ada:\n\n“Shall I save Porto as home?”",
        'The page says: "Shall I save Porto as home?"',
        "The page says: Welcome! Shall I save Porto as home?",
        "Ada asked: Shall I note that?",
        "Ada asked, shall I note that?",
        "Ada asked:\n\nShall I note that?",
        "Ada asked:\n- Shall I note that?",
        "She wrote “Nice! Shall I note that?”",
        "She wrote \u2018Don't worry. Shall I note that? Bye\u2019",
        "He said 'Fine. Shall I note that?'",
        "Er schrieb „Gut. Soll ich das notieren?“",
        "Il dit « Bon. Shall I note that? »",
        "> Fine.\n> Shall I note that?",
        "> Fine.\nShall I note that?",
        "```\nShall I note that?\n```",
        "A draft for you.\n\nHi Ada,\nshall we meet?\nShall I note that?\nBye",
        "Dear Ada,\n\nShall I note that?",
        "Liebe Ada,\n\nsoll ich das notieren?",
        "Subject: Cake\n\nShall I note that?",
    ],
)
def test_other_words_than_its_own_are_no_offer(answer):
    assert the_offer(answer) == ""


@pytest.mark.parametrize(
    "answer",
    [
        NOT_YET,
        NOT_YET_DE,
        "Shall I save Porto as your place “home”?",
        "I haven't saved it yet.",
        "I keep such things with named_place.",
        "Dafür muss ich named_place benutzen, das habe ich nicht getan. Soll ich Porto speichern?",
    ],
)
def test_an_answer_that_leaves_the_offer_undone(answer):
    assert left_undone(answer, "Shall I save Porto as your place “home”?", {"named_place", "run"})


@pytest.mark.parametrize(
    "answer",
    [
        "I can't do that here: this app keeps no places.",
        "Nothing is saved yet. Which Porto do you mean?",
        "Nothing is saved yet. Shall I save it as home or as work?",
        "Es ist noch nichts gespeichert. Wie soll der Ort heißen?",
        "It is noon. Shall I also remind you to drink?",
        "In the long run that is fine.",
    ],
)
def test_an_answer_that_may_stand(answer):
    assert not left_undone(answer, "Shall I save Porto as your place “home”?", {"named_place", "run"})


def talk(world, *answers):  # noqa: F811
    """Its Heinzel gives these answers, the last one again and again; what it heard before each."""
    heard, left = list[str](), ["Hello!", *answers]

    def model(messages, info):
        from pydantic_ai.messages import ModelResponse, ToolCallPart

        heard.append(str(messages[-1].parts[-1].content))
        said = left.pop(0) if len(left) > 1 else left[0]
        name, given = said if isinstance(said, tuple) else (info.output_tools[0].name, {"report": said})
        return ModelResponse(parts=[ToolCallPart(name, given)])

    world.model = model
    for each in world.places.all():
        world.places.forget(each.id)
    return heard


def writes(world, *texts: str) -> str:  # noqa: F811
    said = ""
    if not getattr(world, "greeted", False):
        asyncio.run(world.chat.answer(world.session, "hello"))
        world.greeted = True
    for text in texts:
        world.wait(minutes=1)
        request = f"said-{time.time_ns()}"
        world.crud.accept(world.session, MessageRequest(request_id=request, text=text))
        with world.phone.asks():
            said = asyncio.run(world.chat.answer(world.session, request)).message.text
    return said


def homes(world) -> list[str]:  # noqa: F811
    return [each.where for each in world.places.all()]


@pytest.mark.parametrize(
    ("offer", "yes", "undone", "language"),
    [
        (OFFER, "Yes", NOT_YET, "English"),
        (OFFER_DE, "Ja, bitte", NOT_YET_DE, "German"),
        (OFFER, "ok", NOT_YET, "English"),
    ],
)
def test_the_first_yes_saves_the_place(world, offer, yes, undone, language):  # noqa: F811
    heard = talk(world, offer, undone, SAVES, "It is kept.")
    assert "It is kept." in writes(world, "I live in Porto", yes)
    assert homes(world) == ["Porto, Portugal"]
    [pressed] = [each for each in heard if PRESSED in each]
    assert offer.split("\n\n")[1] in pressed
    assert f"Write in {language}." in pressed
    assert "Never write the name of a tool" in pressed


def test_where_they_are_now_is_saved_as_well(world):  # noqa: F811
    offer = "Shall I save where you are now as “home”?"
    talk(world, offer, NOT_YET, ("named_place", {"do": "here", "place": "home"}), "It is kept.")
    writes(world, "I'm here", "Yes!")
    assert len(homes(world)) == 1


def test_it_is_done_too_when_the_look_at_deeds_asked_first(world):  # noqa: F811
    """What a small model does with “or say plainly that it is not done”."""
    heard = talk(world, OFFER, "I've saved Porto as your home.", NOT_YET, SAVES, "It is kept.")
    writes(world, "I live in Porto", "Yes")
    assert homes(world) == ["Porto, Portugal"]
    assert ["reads as if" in each for each in heard[3:5]] == [True, False]
    assert PRESSED in heard[4]


@pytest.mark.parametrize(
    ("answers", "requests"),
    [((NOT_YET,), 2), (("I've saved it.", NOT_YET), 3), ((NOT_YET, "I've saved it.", NOT_YET), 3)],
)
def test_it_is_never_asked_for_without_end(world, answers, requests):  # noqa: F811
    heard = talk(world, OFFER, *answers)
    assert "Shall I" in writes(world, "I live in Porto", "Yes")  # the turn ends with an answer
    assert len(heard) == 2 + requests
    assert sum(PRESSED in each for each in heard) == 1


@pytest.mark.parametrize(
    ("offer", "answer"),
    [
        ("Shall I save Porto as home or work?", NOT_YET),
        ("Shall I send Ada the note?", "Nothing is sent yet. Shall I send Ada the note?"),
        ("Porto is a fine town.", NOT_YET),
        (OFFER, "Nothing is saved yet. Which Porto do you mean?"),
    ],
)
def test_what_is_not_pressed_for(world, offer, answer):  # noqa: F811
    heard = talk(world, offer, answer)
    writes(world, "I live in Porto", "Yes")
    assert len(heard) == 3


def test_the_answer_it_had_is_not_lost_when_no_other_comes(world):  # noqa: F811
    talk(world, OFFER, NOT_YET, " ", " ")
    assert writes(world, "I live in Porto", "Yes") == NOT_YET


def test_after_a_blank_answer_the_next_one_stands(world):  # noqa: F811
    heard = talk(world, OFFER, " ", NOT_YET, "I've saved it.")
    assert writes(world, "I live in Porto", "Yes") == NOT_YET
    assert not any(PRESSED in each for each in heard)


@pytest.mark.parametrize(("offer", "undone", "yes"), [(OFFER, NOT_YET, "Yes"), (OFFER_DE, NOT_YET_DE, "Ja")])
def test_after_a_deed_a_blank_answer_never_says_that_nothing_is_done(world, offer, undone, yes):  # noqa: F811
    talk(world, offer, "I've saved Porto as your home.", undone, SAVES, " ")
    said = writes(world, "I live in Porto", yes)
    assert said
    assert undone not in said
    assert homes(world) == ["Porto, Portugal"]


@pytest.mark.parametrize("todo", [{"items": []}, {"items": [{"what": "Save Porto", "state": "open"}]}])
def test_its_own_list_of_steps_is_no_deed_to_speak_of(world, todo):  # noqa: F811
    talk(world, OFFER, NOT_YET, ("todo", todo), " ")
    said = writes(world, "I live in Porto", "Yes")
    assert said.startswith("This turn ended before the work was finished")
    assert "home" not in said
    assert homes(world) == []


def test_a_call_that_did_nothing_is_not_told_as_done(world):  # noqa: F811
    talk(world, OFFER, "I've saved Porto as your home.", NOT_YET, ("wake_me", {"do": "bogus"}), " ")
    assert writes(world, "I live in Porto", "Yes") == NOT_YET


def test_a_turn_cut_off_by_its_limit_says_so(world):  # noqa: F811
    """Place after place, until no request is left: “Done.” would hide that the work was cut off."""
    towns = [("named_place", {"do": "town", "place": f"spot {each}", "town": "Porto"}) for each in range(60)]
    heard = talk(world, OFFER, NOT_YET, *towns)
    said = writes(world, "I live in Porto", "Yes")
    assert homes(world)
    assert PRESSED in heard[3]
    assert "it reached its limit" in said


BLANK, LIMIT = UnexpectedModelBehavior("blank"), UsageLimitExceeded("the limit")
CHANGED = "Done: “home” is Porto, Portugal. The Undo below your answer takes it back."


@pytest.mark.parametrize(
    ("answers", "error", "end"),
    [
        ([], BLANK, NOT_YET),
        ([], LIMIT, NOT_YET),
        ([CHANGED], BLANK, None),
        ([CHANGED], LIMIT, None),
        (["Nothing is in the calendar yet: it stands on a card."], BLANK, NOT_YET),
        (["Nothing was done: there is no such place."], BLANK, NOT_YET),
        (["Not sent: nobody is called Nele."], BLANK, NOT_YET),
        (["Not run yet: it stands on a card right below your answer."], BLANK, NOT_YET),
        (['{"not_done_yet": "it stands on a card right below your answer"}'], BLANK, NOT_YET),
        (["Error: this turn is ending; nothing was done."], BLANK, NOT_YET),
        (["Not sent: nobody is called Nele."], LIMIT, None),
        ([CHANGED, "Nothing was done: there is no such place."], BLANK, None),
        (["The answer stands on a card in your chat."], BLANK, None),
    ],
)
def test_the_answer_it_had_is_given_only_while_it_is_true(answers, error, end):
    """None: the error goes on, so the turn's own closing answer says what is done."""
    look = YesOrder("Yes", offer="Shall I save Porto as home?", did=partial(what_it_did, None))
    usage, most = SimpleNamespace(requests=1), SimpleNamespace(request_limit=40)
    ctx = SimpleNamespace(partial_output=False, retry=0, max_retries=2, usage=usage, usage_limits=most)

    async def ends():
        with pytest.raises(ModelRetry):
            await look.after_output_validate(ctx, output_context=None, output=Outcome(report=NOT_YET))
        tool = SimpleNamespace(name="named_place", tool_name="named_place")
        for each in answers:
            await look.after_tool_execute(ctx, call=tool, tool_def=tool, args={"do": "town"}, result=each)
        return await look.on_node_run_error(ctx, node=None, error=error)

    if end is None:
        with pytest.raises(type(error)):
            asyncio.run(ends())
    else:
        assert asyncio.run(ends()).data.output.report == end


@pytest.mark.parametrize(("left", "asks"), [(0, False), (1, False), (2, True)])
def test_it_asks_only_with_room_for_the_call_and_the_answer(left, asks):
    look = YesOrder("Yes", offer="Shall I save Porto as home?")
    ctx = SimpleNamespace(
        partial_output=False,
        retry=0,
        max_retries=2,
        usage=SimpleNamespace(requests=40 - left),
        usage_limits=SimpleNamespace(request_limit=40),
    )
    answer = Outcome(report=NOT_YET)
    with pytest.raises(ModelRetry) if asks else contextlib.nullcontext():
        assert asyncio.run(look.after_output_validate(ctx, output_context=None, output=answer)) is answer


def test_only_the_answer_right_before_counts(world):  # noqa: F811
    heard = talk(world, OFFER, "It is noon.", NOT_YET)
    writes(world, "I live in Porto", "What time is it?", "Yes")
    assert not any(PRESSED in each for each in heard)


def test_a_yes_written_while_the_offer_was_still_being_written_is_none_to_it(world):  # noqa: F811
    heard = talk(world, "Good morning!", OFFER, NOT_YET)
    writes(world, "Good morning")
    for request, text in (("first", "I live in Porto"), ("second", "Yes")):
        world.wait(minutes=1)
        world.crud.accept(world.session, MessageRequest(request_id=request, text=text))
    for request in ("first", "second"):
        asyncio.run(world.chat.answer(world.session, request))
    assert not any(PRESSED in each for each in heard)


def test_nothing_is_pressed_for_beside_a_strangers_words(world, monkeypatch):  # noqa: F811
    monkeypatch.setattr(CrewTools, "_heard_a_stranger", lambda _: True)
    heard = talk(world, OFFER, NOT_YET)
    writes(world, "I live in Porto", "Yes")
    assert len(heard) == 3


def test_a_yes_opens_nothing_beside_a_strangers_words(world, monkeypatch):  # noqa: F811
    """The guard of the places stays: there the person's own message has to name the place."""
    monkeypatch.setattr(CrewTools, "_heard_a_stranger", lambda _: True)
    heard = talk(world, OFFER, SAVES, "Please write that yourself.")
    writes(world, "I live in Porto", "Yes")
    assert homes(world) == []
    assert "somebody else's words are in this chat" in heard[-1]


def test_a_yes_of_an_agent_is_none(crew: Crew):  # noqa: F811
    heard = list[str]()
    said = [OFFER, NOT_YET]
    crew.minds = {"Helmi": lambda turn: heard.append(turn.last) or said[min(len(heard), 2) - 1]}
    crew.says("I live in Porto")
    with crew.user.local("api-bearer"):
        crew.says("Yes")
    assert len(heard) == 2


@pytest.mark.parametrize(
    ("offer", "undone", "does"),
    [
        (
            "Shall I note that the bike is in the cellar?",
            "I haven't noted that the bike is in the cellar yet. Shall I?",
            ("note_write", {"title": "Bike", "text": "It is in the cellar."}),
        ),
        (
            "Soll ich dich jeden Tag um 9 ans Trinken erinnern?",
            "Das ist noch nicht eingerichtet. Soll ich dich jeden Tag um 9 ans Trinken erinnern?",
            ("wake_me", {"do": "list"}),
        ),
        (
            "Shall I wear a green hat?",
            "I still look as before. Shall I wear a green hat?",
            ("heinzel_change", {"look": {"hat_color": "green"}}),
        ),
    ],
)
def test_notes_tasks_and_looks_are_ordered_by_a_yes_too(world, offer, undone, does):  # noqa: F811
    heard = talk(world, offer, undone, does, "There you are.")
    writes(world, "Good morning", "Yes")
    assert PRESSED in heard[3]
    assert offer in heard[3]
    assert len(heard) == 5  # and what it then called was answered


def test_long_texts_cost_no_time():
    long = "Shall I save it, if you like, I can not " * 2_000
    began = time.perf_counter()
    is_yes(long)
    for each in (
        long,
        long[:19_000],
        "“" * 19_000,
        "\n" * 9_000 + ":\n",
        "Shall I add " + "a " * 190,
        "Soll ich " + "das " * 95,
    ):
        the_offer(each)
    left_undone(long, "Shall I save Porto as your place “home”?", {"named_place"})
    assert time.perf_counter() - began < scaled(0.2)

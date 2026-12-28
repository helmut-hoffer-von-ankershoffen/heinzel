"""A card marks each value the person never said, whether or not the Heinzel owns up to it (ADR 0193)."""

import asyncio
import time
from dataclasses import make_dataclass
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest
from pydantic_ai.messages import ModelResponse, ToolCallPart
from pydantic_ai.models.function import FunctionModel

from heinzel import CurrentUser, Module, ProposedCall
from heinzel.kernel.session._chat_services import FoundMcpServers
from heinzel.modules.heinzel import _read_before, _thing_tools
from heinzel.modules.heinzel._direct_tools import turn_toolbox
from heinzel.modules.heinzel._engine import TurnLimits
from heinzel.modules.heinzel._interactive_turn import InteractiveTurn
from heinzel.modules.heinzel._job_journal import JobJournal
from heinzel.modules.heinzel._session_crud import SessionCrud
from heinzel.modules.heinzel._session_models import MessageRequest
from heinzel.modules.heinzel._thing_journal import ThingJournal
from heinzel.modules.system.runner.chat._models import ChatAction
from heinzel.modules.system.runner.chat._service import ChatService
from heinzel.services.session._guessed import Heard, calling_with, guesses, hearing
from heinzel.testing._timing import scaled
from tests.unit.modules.card_shows_what_is_sent_test import Post
from tests.unit.modules.heinzel_thing_operations_test import switched_on  # noqa: F401 - a fixture

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]

SAID = "Dentist, Wednesday, 15:15"
CARD = {
    "title": "Dentist",
    "start": "2026-12-30T15:15:00",
    "end": "2026-12-30T16:00:00",
    "location": "Lindenweg 5, Musterstadt",
}
HELPER = {
    "name": "Gustav",
    "role": "Looks after the garden",
    "title": "Water",
    "task": "Say what needs water.",
    "at": ["08:00"],
}


@pytest.mark.parametrize(
    ("said", "field", "value"),
    [
        (SAID, "start", "2026-12-30T15:15:00+01:00"),
        (f"{SAID}, 45 minutes", "end", "2026-12-30T16:00"),
        (f"{SAID}, for an hour", "end", "2026-12-30T16:15"),
        (SAID, "title", "Dentist"),
        ("Zahnarzt am Mittwoch um halb vier", "start", "2026-12-30T15:30"),
        ("morgen um 8 Uhr", "at", ["08:00"]),
        ("only from 8 to 22", "to", "22:00"),
        ("on 30.12. at 3 pm", "start", "2026-12-30T15:00"),
        ("on December 30th at 3", "start", "2026-12-30T15:00"),
        ("lunch at noon on the 30th", "start", "2026-12-30T12:00"),
        ("30 Dec, all day", "start", "2026-12-30T00:00:00"),
        ("write to ada@example.com", "to", ["ada@example.com"]),
        ("ring 030/1234567", "phone", "+49 30 1234567"),
        ("call it Gustav", "name", "Gustav"),
        ("make a card", "event_id", "2026-12-30"),
        ("make a card", "count", 3),
    ],
)
def test_what_was_said_in_other_words_is_no_guess(said, field, value):
    assert not Heard(lambda: [said]).lacks(field, value)


@pytest.mark.parametrize(
    ("said", "field", "value"),
    [
        (SAID, "end", CARD["end"]),
        (SAID, "location", CARD["location"]),
        ("dentist at 15:15", "start", CARD["start"]),
        ("every morning", "at", ["08:00"]),
        ("on 29.12. at 3 pm", "start", "2026-12-30T15:00"),
        ("write to Ada", "to", ["ada@example.com"]),
        ("ring the doctor", "phone", "+49 30 1234567"),
        ("send them the link", "body", "Here: https://example.com/a"),
        ("make a helper", "name", "Gustav"),
        ("make a card", "event", {"start": {"dateTime": "2026-12-30T15:15", "timeZone": "Europe/Berlin"}}),
    ],
)
def test_a_time_a_day_an_address_or_a_name_nobody_said_is_one(said, field, value):
    assert Heard(lambda: [said]).lacks(field, value)


def test_what_was_read_in_the_turn_is_known_and_a_picture_hides_what_it_shows():
    heard = Heard(lambda: [SAID])
    heard.read("Practice: Lindenweg 5, 12345 Musterstadt. Tel. 030 1234567")
    assert not heard.lacks("location", CARD["location"])
    assert heard.lacks("end", CARD["end"])
    heard.read(object())
    assert not heard.lacks("end", CARD["end"])


@pytest.mark.parametrize(
    ("said", "field", "value"),
    [
        (("Dentist, Wednesday, 15:15", "It takes 45 minutes"), "end", "2026-12-30T16:00"),
        (("Lunch at 12", "The dentist, Wednesday, 15:15, takes 45 minutes"), "end", "2026-12-30T16:00"),
    ],
)
def test_a_length_counts_from_the_start_of_the_card_and_from_a_time_beside_it(said, field, value):
    assert not Heard(lambda: said).lacks(field, value, ["2026-12-30T15:15"])


def test_a_long_chat_says_no_more_times_and_days_than_it_names():
    said = [
        "Good morning, what is on today?",
        "Move the call with Mira to 10:30",
        "Lunch with Emil at 12:15",
        "Remind me at 5 to water the plants",
        "Book the room from 14:00 to 15:30",
        "That took 45 minutes",
        "Two hours are enough for the review",
        "Dentist next week",
        "Dinner at half past seven",
    ]
    heard = Heard(lambda: said)
    quarters = [f"{hour:02}:{minute:02}" for hour in range(7, 21) for minute in (0, 15, 30, 45)]
    assert [at for at in quarters if not heard.lacks("end", at)] == [
        *("07:30", "10:30", "12:15", "14:00", "15:30", "17:00", "19:30"),
    ]
    far = (datetime.now().astimezone().date() + timedelta(days=200)).replace(day=1)
    assert all(heard.lacks("start", far.replace(day=day).isoformat()) for day in range(1, 29))


@pytest.mark.parametrize("said", ["We need 30 decorations", "30 decent chairs"])
def test_a_number_before_a_word_that_begins_like_a_month_is_no_day(said):
    assert Heard(lambda: [said]).lacks("start", "2026-12-30")


@pytest.mark.parametrize("page", ["half past " + "1" * 5000, "halb " + "9" * 5000, "1" * 5000 + " minutes"])
def test_no_page_and_no_message_can_switch_the_look_off(page):
    heard = Heard(lambda: [SAID, page])
    heard.read(page)
    with hearing(heard), calling_with(CARD):
        assert guesses(ProposedCall) == {"guessed": ["end", "location"]}


def test_an_answer_that_repeats_what_the_heinzel_asked_for_proves_nothing():
    heard = Heard(lambda: [SAID])
    with hearing(heard) as asked, calling_with({"start": CARD["start"], "end": CARD["end"], "at": "Lindenweg 5"}):
        pass
    heard.read("Nothing from 2026-12-30T15:15:00 to 2026-12-30T16:00:00 at Lindenweg 5. Until 17:30: free.", asked)
    assert heard.lacks("end", CARD["end"])
    assert heard.lacks("location", "Lindenweg 5")
    assert not heard.lacks("start", CARD["start"])
    assert not heard.lacks("end", "2026-12-30T17:30")


@pytest.mark.parametrize("end", ["4:00 PM", "16.00", "16 Uhr"])
def test_a_repeated_time_proves_nothing_however_it_is_written(end):
    heard = Heard(lambda: [SAID])
    heard.read(f"Nothing from 15:15 to {end}.", {"start": CARD["start"], "end": CARD["end"]})
    assert heard.lacks("end", CARD["end"])


@pytest.mark.parametrize(
    ("asked", "answer", "name", "value"),
    [
        ("zahnarzt", "Zahnarztpraxis Wolf, Seestraße 4", "location", "Zahnarztpraxis Wolf, Seestraße 4"),
        ("2026", "The practice is open on 2026-12-28.", "start", "2026-12-28T15:15"),
    ],
)
def test_what_a_search_found_is_known_also_when_it_has_the_word_that_was_looked_for(asked, answer, name, value):
    heard = Heard(lambda: [SAID])
    heard.read(answer, {"query": asked})
    assert not heard.lacks(name, value)


def test_a_day_counted_from_one_nobody_said_stays_a_guess(world):
    with world.user.local("web-session"):
        letter = ThingJournal(world.crud, world.session).take(b"Hello", "a.txt", "chat")
    count = {"day": "2027-06-29", "amount": 1, "unit": "days"}
    card = CARD | {"start": "2027-06-30T15:15:00", "end": ""}
    turn(world, "Dentist at 15:15", ("date_count", count), ("mcp__hz__diary_add", card), files=[letter.file])
    assert "Start" in marked(cards(world)[0])


def test_for_one_card_hz_opens_no_more_than_the_newest_turns(monkeypatch):
    opened = []
    crud = SimpleNamespace(read_body=lambda _session, event: opened.append(event.turn))
    monkeypatch.setattr(
        _read_before.EngineCheckpoint,
        "from_body",
        lambda _body: SimpleNamespace(conversation=SimpleNamespace(messages=[])),
    )
    events = [SimpleNamespace(kind="interactive.checkpoint", turn=f"t{number}") for number in range(5000)]
    assert list(_read_before.read_before(crud, "s", events, None)) == []
    assert opened == [f"t{number}" for number in range(4999, 4799, -1)]


def test_two_hundred_guests_and_much_read_take_a_moment():
    guests = [f"Gast{number} Muster{number}" for number in range(200)]
    heard = Heard(lambda: ["Invite them all"])
    heard.read(" ".join(guests) + " word" * 200_000)
    began = time.process_time()
    assert not heard.lacks("attendees", guests)
    assert time.process_time() - began < scaled(1)


def test_what_was_read_earlier_is_looked_up_only_for_a_value_that_stands_nowhere_else():
    looked = []

    def earlier() -> list[str]:
        looked.append("once")
        return ["Lindenweg 5, 12345 Musterstadt"]

    heard = Heard(lambda: [SAID], earlier)
    assert not heard.lacks("start", CARD["start"])
    assert looked == []
    assert not heard.lacks("location", CARD["location"])
    assert heard.lacks("end", CARD["end"])
    assert looked == ["once"]


@pytest.fixture
def world(make_kernel):
    diary = Module("diary", "Test-only.")

    @diary.operation(read_only=False, audience="everyday")
    def add(title: str, start: str, end: str = "", location: str = "", note: str = "") -> None:
        """Put it into the diary."""

    @diary.operation(read_only=True, audience="everyday")
    def places() -> str:
        """The places it knows."""
        return CARD["location"]

    kernel = make_kernel(builtins=True, diary=diary)
    kernel.bind(FoundMcpServers, Post())
    user, crud = kernel.resolve(CurrentUser), kernel.resolve(SessionCrud)
    with user.local("cli"):
        session = crud.new_chat("create", "Pip").session_id
    return SimpleNamespace(kernel=kernel, user=user, crud=crud, session=session)


def turn(world, text, *calls, request="turn-1", files=()) -> dict[str, object]:
    """One real turn whose AI makes these calls; the tools it was offered."""
    steps, offered = list(calls), {}

    def answer(_messages, info) -> ModelResponse:
        offered.update({tool.name: tool for tool in info.function_tools})
        if steps:
            return ModelResponse([ToolCallPart(*steps.pop(0))])
        return ModelResponse([ToolCallPart(info.output_tools[0].name, {"report": "Done", "summary": "Done"})])

    with world.user.local("web-session"):
        world.crud.accept(world.session, MessageRequest(request_id=request, text=text, attachment_ids=list(files)))
        box = turn_toolbox(world.kernel, world.session, world.user.owner().id, attended=True)
        asyncio.run(
            InteractiveTurn(world.crud).run(
                world.session,
                request,
                FunctionModel(answer),
                limits=TurnLimits(total_tokens=None),
                toolbox=box,
                user_proposal_policy=lambda: True,
            )
        )
    return offered


def a_letter(world) -> str:
    """A file in the chat. After somebody else's words, what would else be done at once waits on a card."""
    with world.user.local("web-session"):
        return ThingJournal(world.crud, world.session).take(b"Hello", "a.txt", "chat").file


def cards(world) -> list[ChatAction]:
    with world.user.local_read("cli"):
        store = world.kernel.resolve(ChatService)._store
        return store.load(store.heinzel_actions(world.session)).actions


def marked(card: ChatAction) -> set[str]:
    return {value.name for value in card.values if value.guessed}


def test_the_card_marks_the_end_and_the_address_the_heinzel_kept_quiet_about(world):
    offered = turn(world, SAID, ("mcp__hz__diary_add", CARD))
    [card] = cards(world)
    assert card.guessed == ["end", "location"]
    assert marked(card) == {"End", "Location"}
    assert "guessed" not in card.arguments
    assert "guessed" not in card.command
    add, places = offered["mcp__hz__diary_add"], offered["mcp__hz__diary_places"]
    assert "`guessed`" in (add.description or "")
    assert "guessed" in add.parameters_json_schema["properties"]
    assert "guessed" not in str(places)


def test_the_heinzel_names_what_hz_does_not_look_for_and_nothing_that_is_not_there(world):
    named = CARD | {"title": "Check-up", "guessed": ["title", "note", "nonsense"]}
    turn(world, SAID, ("mcp__hz__diary_add", named))
    [card] = cards(world)
    assert card.guessed == ["title", "end", "location"]
    assert marked(card) == {"Title", "End", "Location"}


def test_a_time_the_person_named_is_no_guess_also_when_the_heinzel_says_so(world):
    named = CARD | {"start": "2026-12-30T15:15:00+01:00", "guessed": ["start", "end", "title"]}
    turn(world, SAID, ("mcp__hz__diary_add", named))
    assert cards(world)[0].guessed == ["title", "end", "location"]


def test_an_earlier_message_and_what_was_read_in_this_turn_count(world):
    turn(world, "The dentist always takes 45 minutes")
    turn(world, SAID, ("mcp__hz__diary_places", {}), ("mcp__hz__diary_add", CARD), request="turn-2")
    [card] = cards(world)
    assert card.guessed == []
    assert marked(card) == set()


def test_what_was_read_earlier_in_the_chat_counts(world):
    turn(world, "Which places do you know?", ("mcp__hz__diary_places", {}))
    turn(world, SAID, ("mcp__hz__diary_add", CARD), request="turn-2")
    assert cards(world)[0].guessed == ["end"]


@pytest.mark.usefixtures("switched_on")
def test_a_letter_that_came_earlier_counts_also_when_it_no_longer_goes_along(world, monkeypatch):
    monkeypatch.setattr(_thing_tools, "goes_along_for", lambda **_: timedelta(0))
    with world.user.local("web-session"):
        letter = ThingJournal(world.crud, world.session).take(f"We are at {CARD['location']}".encode(), "a.txt", "chat")
    turn(world, "What is this?", files=[letter.file])
    turn(world, SAID, ("mcp__hz__diary_add", CARD), request="turn-2")
    assert cards(world)[0].guessed == ["end"]


def test_what_the_heinzel_made_up_for_an_earlier_card_stays_a_guess(world):
    turn(world, SAID, ("mcp__hz__diary_add", CARD))
    turn(world, "Once more, please", ("mcp__hz__diary_add", CARD), request="turn-2")
    assert [card.guessed for card in cards(world)] == [["end", "location"]] * 2


def test_the_card_of_another_program_s_tool_is_marked_too(world):
    call = {"server": "post", "name": "mcp__post__send", "arguments": {"to": "ada@example.com", "text": "Hello"}}
    turn(world, "Say hello", ("mcp__external__call", call | {"guessed": ["text"]}))
    [card] = cards(world)
    assert card.guessed == ["to", "text"]
    assert card.arguments == call["arguments"]


@pytest.mark.usefixtures("switched_on")
def test_the_card_for_a_new_heinzel_marks_only_when_and_how_it_reaches_the_person(world):
    with_a_letter = [a_letter(world)]
    asked = HELPER | {"tell": "every-time", "today": True, "guessed": ["name", "title", "tell", "today"]}
    offered = turn(
        world, "Make me a helper for the garden", ("heinzel_make", {"heinzels": [asked]}), files=with_a_letter
    )
    with world.user.local("cli"):
        [ask] = JobJournal(world.crud).standing(world.session).asks
    assert ask.guessed == ["at", "tell"]
    assert "`guessed`" in str(offered["heinzel_make"].parameters_json_schema)
    assert "guessed" not in str(offered["heinzel_read"].parameters_json_schema)


@pytest.mark.usefixtures("switched_on")
def test_the_card_for_a_new_heinzel_has_no_mark_where_the_person_said_it(world):
    with_a_letter = [a_letter(world)]
    turn(
        world,
        "Make Gustav, who tells me at 8 what needs water",
        ("heinzel_make", {"heinzels": [HELPER]}),
        files=with_a_letter,
    )
    with world.user.local("cli"):
        [ask] = JobJournal(world.crud).standing(world.session).asks
    assert ask.guessed == []


@pytest.mark.usefixtures("switched_on")
def test_a_change_of_a_heinzel_that_waits_for_a_yes_is_marked_too(world):
    with_a_letter = [a_letter(world)]
    change = {"job_is": "new", "title": "Water", "task": "Say what needs water.", "at": ["06:30"]}
    change |= {"guessed": ["title"]}
    offered = turn(world, "Look into my calendar for what needs water", ("heinzel_change", change), files=with_a_letter)
    with world.user.local("cli"):
        [ask] = JobJournal(world.crud).standing(world.session).asks
    assert ask.guessed == ["at"]
    assert "`guessed`" in str(offered["heinzel_change"].parameters_json_schema)


def test_a_card_from_before_and_a_class_without_the_field_have_no_marks():
    old = {"id": "a1", "tool": "t", "module": "m", "operation": "o", "command": "c", "proposed": "2026-12-01T00:00:00Z"}
    assert ChatAction.model_validate(old).guessed == []
    before = make_dataclass("before", ["arguments"])
    with hearing(Heard(tuple)), calling_with({"end": CARD["end"]}):
        assert guesses(before) == {}
        assert guesses(ProposedCall) == {"guessed": ["end"]}

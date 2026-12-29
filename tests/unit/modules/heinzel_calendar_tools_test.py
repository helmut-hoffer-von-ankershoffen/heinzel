"""What a Heinzel does in its person's calendar in whole turns: at once, on a card, or as a suggestion (ADR 0248)."""

import json
from datetime import UTC, date, timedelta, timezone

import pytest

from heinzel import Config, CurrentUser, EventChange, HeinzelError
from heinzel.kernel import McpChatSessions
from heinzel.modules.heinzel import _calendar_tools
from heinzel.modules.heinzel._calendar_hands import kept, repeats_said
from heinzel.modules.heinzel._calendar_operations import inner
from heinzel.modules.heinzel._data_journal import press, question_id
from heinzel.modules.heinzel._hands_journal import HandsJournal
from heinzel.modules.heinzel._hands_words import bare_line, day_said
from heinzel.modules.system.runner.chat._service import ChatService
from heinzel.spec._outcomes import UnknownOutcomeError
from tests._calendar_world import CalendarWorld, at, calendar_module, next_monday
from tests.unit.modules.heinzel_between_support import elsewhere
from tests.unit.modules.heinzel_note_tools_test import Chats

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]

LOOK = ("mcp__hz__org_coming", {"days": 14})
"""A look at the entries themselves: their titles may come from anybody."""
ASK = "Find two hours for the tax papers next week and put them in."


class Calendars(Chats):
    """A Heinzel whose person has a full week and lets it read their calendar."""

    def __init__(self, kernel, world: CalendarWorld) -> None:
        super().__init__(kernel)
        self.world = world
        self.helmi = self.new("Helmi")

    def allow(self) -> None:
        self.say(self.helmi, "When am I free?", ("calendar_free", free()))
        turn = next(each.turn for each in self.events(self.helmi) if each.kind == "data.asked")
        with self.user.local("web-session"):
            pressed = press(self.crud, self.helmi, question_id(turn, "calendar"), "always")
        assert pressed is not None
        self.answer(self.helmi, pressed.request_id)  # the app lets the Heinzel answer the press at once

    def do(self, text: str, *steps: tuple[str, dict]) -> str:
        return self.say(self.helmi, text, *steps)

    @property
    def heard_back(self) -> str:
        return json.dumps(self.back, ensure_ascii=False)

    def cards(self):
        """The cards that wait for a press."""
        with self.user.local("web-session"):
            chats = self.kernel.resolve(McpChatSessions).heinzel_actions_chats(self.helmi)
            return [each for chat in chats for each in chat.actions if each.status == "pending"]

    def press(self, card: str, seen: str | None = None):
        """What becomes of a card when its person presses the button on it."""
        with self.user.local("web-session"):
            [chat] = self.kernel.resolve(McpChatSessions).heinzel_actions_chats(self.helmi)
            ended = self.kernel.resolve(ChatService).confirm(chat.id, card, seen=seen)
        return next(each for each in ended.actions if each.id == card)

    def confirm(self):
        waiting = self.cards()[-1]
        return self.press(waiting.id, waiting.shown)

    def hands(self):
        return HandsJournal(self.crud).of(self.helmi)

    def run(self, name: str, **arguments):
        with self.user.local("cli"):
            return self.kernel.invoke(inner(self.kernel, name), **arguments)


def free(**more) -> dict:
    monday = next_monday()
    return {"minutes": 120, "first_day": f"{monday}", "last_day": f"{monday + timedelta(days=6)}", **more}


def local(day: int, clock: str) -> str:
    return f"{at(day, clock):%Y-%m-%dT%H:%M}"


def put(title: str, day: int, start: str, end: str = "", **more) -> tuple[str, dict]:
    return "calendar_put", {"title": title, "start": local(day, start), "end": end and local(day, end), **more}


@pytest.fixture
def world() -> CalendarWorld:
    return CalendarWorld()


@pytest.fixture
def chat(make_kernel, world):
    config = Config(files=(), data={"capabilities": {"calendar": "world"}, "org": {"timezone": "Europe/Berlin"}})
    kernel = make_kernel(builtins=True, config=config, world=calendar_module(world))
    with kernel.resolve(CurrentUser).local("cli"):
        yield Calendars(kernel, world)


@pytest.fixture
def allowed(chat) -> Calendars:
    chat.allow()
    return chat


def test_without_a_yes_nothing_is_read(chat):
    chat.do("When am I free?", ("calendar_free", free()))
    assert "Not read for this message: hz now asks the person" in chat.heard_back
    assert not chat.world.calls


def test_two_hours_are_found_in_a_full_week_and_put_in_at_once(allowed):
    said = allowed.do(ASK, ("calendar_free", free()), put("Tax papers", 0, "16:00", "18:00"))
    found = allowed.back[0]
    assert found["sure"]
    assert [each["start"][:16] for each in found["times"]] == [local(0, "16:00"), local(4, "16:00")]
    (made,) = allowed.world.titled("Tax papers")
    assert (made.start, made.end) == (at(0, "16:00"), at(0, "18:00"))
    assert said.startswith("In your calendar: “Tax papers”, Mon ")
    assert "16:00 to 18:00.\n\nAll is well." in said
    assert "One more entry" not in said
    assert not allowed.cards()
    assert [each.state for each in allowed.hands()] == ["done"]


def test_a_german_talk_gets_a_german_line(allowed):
    said = allowed.do("Setz die Steuer bitte am Montag um 17 Uhr in den Kalender.", put("Steuer", 0, "17:00"))
    assert said.startswith("In deinem Kalender: „Steuer“, Mo ")


def test_the_same_call_twice_makes_one_entry(allowed):
    allowed.do(ASK, put("Tax papers", 0, "16:00"), put("Tax papers", 0, "16:00"))
    assert len(allowed.world.titled("Tax papers")) == 1


def test_an_entry_on_top_of_another_is_said(allowed):
    said = allowed.do("Put a call with the bank on Tuesday at 10.", put("Call the bank", 1, "10:00"))
    assert "One more entry is at that time." in said
    assert "Dentist" not in allowed.heard_back


def test_guests_get_nothing_before_the_press(allowed):
    said = allowed.do("Invite Nele to tea on Friday at 5.", put("Tea", 4, "17:00", guests=["nele@example.com"]))
    assert said == "All is well."
    assert not allowed.world.calls
    assert not allowed.world.mails
    (card,) = allowed.cards()
    assert card.operation == "calendar-put"
    done = allowed.confirm()
    assert done.status == "done", done.result
    assert allowed.world.mails == [("invited", "nele@example.com")]
    assert [each.state for each in allowed.hands()] == ["done"]


def test_what_is_moved_stays_as_long_as_it_was(allowed):
    said = allowed.do(
        "Move the dentist to Friday at 8.", ("calendar_change", {"entry": "dentist", "start": local(4, "08:00")})
    )
    (moved,) = allowed.world.titled("Dentist")
    assert (moved.start, moved.end) == (at(4, "08:00"), at(4, "09:00"))
    assert moved.location == "Birch Street 4"
    assert said.startswith("Moved: “Dentist” is Fri ")
    assert "Before: Tue " in said


def test_an_entry_with_guests_waits_on_a_card_and_says_who_is_told(allowed):
    allowed.do(
        "Move lunch with Nele to one.", ("calendar_change", {"entry": "lunch with Nele", "start": local(3, "13:00")})
    )
    assert not allowed.world.calls
    (card,) = allowed.cards()
    assert card.arguments["guests_told"] == 1
    assert card.arguments["entry"].startswith("Lunch with Nele, Thu ")
    assert allowed.confirm().status == "done"
    assert allowed.world.mails == [("told", "nele@example.com")]


def test_a_card_that_waited_too_long_changes_nothing(allowed):
    allowed.do("Cancel lunch with Nele.", ("calendar_cancel", {"entry": "lunch with Nele"}))
    lunch = allowed.world.titled("Lunch with Nele")[0]
    allowed.world.keep("main", lunch.model_copy(update={"start": at(3, "12:00")}))
    done = allowed.confirm()
    assert done.status == "failed"
    assert "changed since" in done.result
    assert allowed.world.titled("Lunch with Nele")
    assert "may get a new invitation" in done.arguments["undo"]


def test_somebody_elses_entry_is_left_alone(allowed):
    allowed.do("Move the interview to Friday.", ("calendar_change", {"entry": "interview", "start": local(4, "08:00")}))
    assert "belongs to somebody else" in allowed.heard_back
    assert not allowed.world.calls
    assert not allowed.cards()


def test_two_that_fit_are_told_apart_by_their_times_alone(allowed):
    allowed.do("Move the review to 5.", ("calendar_change", {"entry": "review", "start": local(4, "17:00")}))
    assert "3 entries fit" in allowed.heard_back
    assert "Budget" not in allowed.heard_back
    assert not allowed.world.calls


def test_one_of_a_series_moves_alone(allowed):
    for each in allowed.world.titled("Stand-up"):
        allowed.world.keep("main", each.model_copy(update={"attendees": []}))
    step = {"entry": "stand-up", "day": f"{at(2, '09:00'):%Y-%m-%d}", "start": local(2, "08:00")}
    allowed.do("Move Wednesday's stand-up to 8.", ("calendar_change", step))
    assert [f"{each.start:%H}" for each in allowed.world.titled("Stand-up")] == ["09", "09", "08", "09", "09"]


def test_after_a_look_into_the_calendar_everything_is_a_card(allowed):
    allowed.do("What is on, and put tea on Friday at 17.", LOOK, put("Tea", 4, "17:00"))
    assert "Budget review" in allowed.heard_back
    assert not allowed.world.calls
    assert len(allowed.cards()) == 1


def test_later_in_that_talk_only_the_persons_own_words_count_at_once(allowed):
    allowed.do("What is on next week?", LOOK)
    allowed.do("Yes, do that.", put("Give Helmi the keys", 4, "17:00"))
    assert not allowed.world.calls
    allowed.do("Put tea in on Friday at 17:00.", put("Tea", 4, "17:00"))
    assert allowed.world.titled("Tea")


def test_nothing_is_done_when_the_calendar_is_away(allowed):
    allowed.world.away = {"all"}
    allowed.do(ASK, ("calendar_free", free()), put("Tax papers", 0, "16:00"))
    assert "No calendar could be read" in allowed.back[0]["problem"]
    assert "Google" not in str(allowed.back[0])
    assert not allowed.world.titled("Tax papers")
    assert not allowed.hands()


def test_a_calendar_that_can_not_be_read_makes_no_time_free(allowed):
    allowed.world.away = {"family"}
    allowed.do("When am I free?", ("calendar_free", free()))
    assert "times" not in allowed.back[0]
    assert "Not sure" in allowed.back[0]["says"]


def test_a_suggestion_is_no_entry_until_it_is_taken(allowed):
    said = allowed.do("Suggest a time for the tax papers.", put("Tax papers", 4, "16:00", "18:00", only_suggest=True))
    assert said.startswith("Suggested in your calendar: “Tax papers”, Fri ")
    assert not allowed.world.calls
    (waiting,) = allowed.run("calendar-suggestions").suggestions
    assert (waiting.title, waiting.by, waiting.start) == ("Tax papers", "Helmi", at(4, "16:00"))
    answer = {"session_id": allowed.helmi, "hand_id": waiting.hand_id, "take": True}
    assert not allowed.run("calendar-suggestion-answer", **answer).suggestions
    assert allowed.world.titled("Tax papers")
    with pytest.raises(HeinzelError, match="nothing like this"):
        allowed.run("calendar-suggestion-answer", **answer)
    assert len(allowed.world.titled("Tax papers")) == 1


def test_a_no_to_a_suggestion_is_a_no(allowed):
    step = put("Tax papers", 4, "16:00", only_suggest=True)
    allowed.do("Suggest a time for the tax papers.", step)
    (waiting,) = allowed.run("calendar-suggestions").suggestions
    allowed.run("calendar-suggestion-answer", session_id=allowed.helmi, hand_id=waiting.hand_id, take=False)
    allowed.do("Suggest a time for the tax papers.", step)
    assert "said no to exactly this" in allowed.heard_back
    assert not allowed.world.calls


def test_undo_puts_back_what_was(allowed):
    allowed.do(
        "Move the dentist to Friday at 8.", ("calendar_change", {"entry": "dentist", "start": local(4, "08:00")})
    )
    allowed.do("Cancel the dentist.", ("calendar_cancel", {"entry": "dentist"}))
    assert not allowed.world.titled("Dentist")
    cancelled, moved = allowed.hands()
    allowed.run("hand-undo", session_id=allowed.helmi, hand_id=cancelled.hand_id)
    assert allowed.world.titled("Dentist")[0].start == at(4, "08:00")
    allowed.run("hand-undo", session_id=allowed.helmi, hand_id=moved.hand_id)
    assert allowed.world.titled("Dentist")[0].start == at(1, "10:00")
    assert not allowed.world.mails


def test_undo_never_runs_over_what_somebody_changed_since(allowed):
    allowed.do(ASK, put("Tax papers", 0, "16:00"))
    made = allowed.world.titled("Tax papers")[0]
    allowed.world.keep("main", made.model_copy(update={"title": "Tax papers and rent"}))
    with pytest.raises(HeinzelError, match="changed since"):
        allowed.run("hand-undo", session_id=allowed.helmi, hand_id=allowed.hands()[0].hand_id)
    assert allowed.world.titled("Tax papers and rent")


def test_take_it_all_back_is_one_sentence(allowed):
    allowed.do(ASK, put("Tax papers", 0, "16:00"), put("Tax papers, part two", 4, "16:00"))
    said = allowed.do("Take all of that back.", ("take_back", {"what": "all"}))
    assert said.count("Taken back:") == 2
    assert not allowed.world.titled("Tax papers")
    assert {each.state for each in allowed.hands()} == {"undone"}


@pytest.mark.parametrize(
    ("start", "end", "all_day", "until"),
    [("2027-06-07", "", True, "2027-06-08"), ("2027-06-07", "2027-06-09", True, "2027-06-10")],
)
def test_whole_days_end_with_the_last_one(allowed, start, end, all_day, until):
    allowed.do("Holiday from 7 June.", ("calendar_put", {"title": "Holiday", "start": start, "end": end}))
    (made,) = allowed.world.titled("Holiday")
    assert (made.all_day, f"{made.end:%Y-%m-%d}") == (all_day, until)


def test_an_hour_that_summer_time_skips_is_refused_and_another_zone_is_worked_out(allowed):
    allowed.do("Put it at 2:30.", ("calendar_put", {"title": "Night", "start": "2027-03-28T02:30"}))
    assert "there is no 02:30" in allowed.heard_back
    step = {"title": "Call Tokyo", "start": "2027-03-29T18:00", "timezone": "Asia/Tokyo"}
    said = allowed.do("Call Tokyo on 29 March at 18:00 their time.", ("calendar_put", step))
    assert "11:00 to 12:00" in said


def test_a_series_is_put_as_one(allowed):
    said = allowed.do("Choir every Monday at 19.", put("Choir", 0, "19:00", repeat="FREQ=WEEKLY;COUNT=6"))
    assert "It repeats." in said
    assert allowed.world.titled("Choir")[0].series
    allowed.do("Choir every now and then.", put("Choir", 0, "20:00", repeat="sometimes"))
    assert "is a rule such as" in allowed.heard_back


def test_a_series_with_guests_keeps_its_zone_over_the_card(allowed):
    step = put("Choir", 0, "19:00", guests=["nele@example.com"], repeat="FREQ=WEEKLY;COUNT=6")
    allowed.do("Choir with Nele every Monday at 19.", step)
    assert allowed.cards()[-1].arguments["when"].endswith(", Europe/Berlin, every week, 6 times)")
    done = allowed.confirm()
    assert done.status == "done", done.result
    assert allowed.world.titled("Choir")[0].start == at(0, "19:00")


def test_a_sentence_in_the_chat_takes_nothing_back_that_mails_somebody(allowed):
    allowed.do("Invite Nele to tea on Friday at 5.", put("Tea", 4, "17:00", guests=["nele@example.com"]))
    allowed.confirm()
    allowed.do("Tax papers on Monday at 16.", put("Tax papers", 0, "16:00"))
    said = allowed.do("Take all of that back.", ("take_back", {"what": "all"}))
    assert allowed.world.mails == [("invited", "nele@example.com")]
    assert allowed.world.titled("Tea")
    assert not allowed.world.titled("Tax papers")
    assert "Its guests get a mail about that, so press Undo below that answer: In your calendar: “Tea”" in said
    assert "1 could not be taken back" in allowed.heard_back
    assert "Tea" not in allowed.heard_back


def test_undo_says_beforehand_that_guests_get_a_mail(allowed):
    allowed.do("Invite Nele to tea on Friday at 5.", put("Tea", 4, "17:00", guests=["nele@example.com"]))
    allowed.confirm()
    allowed.do("Tax papers on Monday at 16.", put("Tax papers", 0, "16:00"))
    papers, tea = allowed.run("hands", session_id=allowed.helmi).hands
    assert (papers.said, tea.said) == (True, False)  # the answer before the press says nothing of it
    assert (papers.undo, tea.undo) == ("", "Undo sends its guests a mail, too.")
    allowed.run("hand-undo", session_id=allowed.helmi, hand_id=tea.hand_id)
    assert allowed.world.mails[-1] == ("off", "nele@example.com")


def test_a_suggestion_to_move_says_how_many_guests_get_a_mail(allowed):
    step = {"entry": "lunch with Nele", "start": local(3, "13:00"), "only_suggest": True}
    allowed.do("Suggest a later time for lunch with Nele.", ("calendar_change", step))
    allowed.do("Suggest a time for the tax papers.", put("Tax papers", 4, "16:00", only_suggest=True))
    lunch, papers = allowed.run("calendar-suggestions").suggestions
    assert (lunch.title, lunch.guests_told, papers.guests_told) == ("Lunch with Nele", 1, 0)
    assert not allowed.world.mails
    allowed.run("calendar-suggestion-answer", session_id=allowed.helmi, hand_id=lunch.hand_id, take=True)
    assert allowed.world.mails == [("told", "nele@example.com")]


@pytest.mark.parametrize(
    ("rule", "words"),
    [
        ("FREQ=DAILY", "every day"),
        ("FREQ=WEEKLY;INTERVAL=2;COUNT=6", "every 2 weeks, 6 times"),
        ("FREQ=MONTHLY;UNTIL=20271231", "every month, until 31 December 2027"),
        ("FREQ=YEARLY;UNTIL=20271399", ""),
        ("FREQ=WEEKLY;BYDAY=MO,TH", ""),
        ("", ""),
    ],
)
def test_a_rule_is_said_in_words_or_stands_as_it_is(rule, words):
    assert repeats_said(rule) == words


LONG = "<b>Agenda</b> " + "x" * 2500 + " LAST LINE"


@pytest.fixture
def older(monkeypatch, make_kernel, world) -> Calendars:
    """With the published connector, which can't bring a cancelled entry back as itself."""
    monkeypatch.delattr(CalendarWorld, "restore_event")
    config = Config(files=(), data={"capabilities": {"calendar": "world"}, "org": {"timezone": "Europe/Berlin"}})
    kernel = make_kernel(builtins=True, config=config, world=calendar_module(world))
    with kernel.resolve(CurrentUser).local("cli"):
        chat = Calendars(kernel, world)
        chat.allow()
        yield chat


def noted(allowed, raw: str, **more):
    """The dentist, with notes of which hz sees only a part."""
    entry = allowed.world.titled("Dentist")[0]
    allowed.world.notes[entry.id] = raw
    allowed.world.keep("main", entry.model_copy(update=more))
    return entry.id


@pytest.mark.parametrize(
    ("raw", "seen"),
    [
        (LONG, {"description": "Agenda " + "x" * 1993}),
        ("Secret notes", {"private": True, "withheld": ["description"], "description": None}),
        ("", {}),
    ],
    ids=["long", "private", "none"],
)
def test_what_is_added_to_the_notes_leaves_what_hz_can_not_see(allowed, raw, seen):
    ref = noted(allowed, raw, **seen)
    desk = {"session_id": allowed.helmi, "expected_event": ref}
    entry = allowed.run("calendar-named", which="dentist")
    line = f"Dentist, {entry.stands.start:%a} {entry.stands.start.day} {entry.stands.start:%B}, 10:00 to 11:00"
    link = "Plan: https://drive.example.com/file1"
    allowed.run("calendar-change", **desk, entry=line, expected_state=entry.stands, add_notes=link)
    assert allowed.world.notes[ref] == f"{raw}\n{link}".strip()
    allowed.run("hand-undo", session_id=allowed.helmi, hand_id=allowed.hands()[0].hand_id)
    assert allowed.world.notes[ref] == raw


@pytest.mark.parametrize(
    "seen",
    [{"description": "x" * 2000}, {"private": True, "withheld": ["description"]}],
    ids=["long", "private"],
)
def test_new_notes_never_go_over_what_hz_can_not_see(allowed, seen):
    ref = noted(allowed, LONG, **seen)
    allowed.do("New notes for the dentist: bring the card.", ("calendar_change", {"entry": "dentist", "notes": "card"}))
    assert "can't see all of this entry's notes" in allowed.heard_back
    assert allowed.world.notes[ref] == LONG
    assert not allowed.cards()


def test_new_notes_are_taken_back_to_the_old_ones(allowed):
    ref = noted(allowed, "Bring the card", description="Bring the card")
    step = ("calendar_change", {"entry": "dentist", "notes": "  - ask about the bill"})
    allowed.do("New notes for the dentist: - ask about the bill", step)
    assert allowed.world.notes[ref] == "  - ask about the bill"
    allowed.do("Take that back.", ("take_back", {}))
    assert allowed.world.notes[ref] == "Bring the card"


def test_a_connector_that_can_not_keep_the_rest_of_the_notes_changes_none(allowed, monkeypatch):
    def older(world, event, change: EventChange, *, series=False, all_day=None):
        pytest.fail("it would have written over them")

    monkeypatch.setattr(CalendarWorld, "update_event", older)
    allowed.do("New notes for the dentist: card", ("calendar_change", {"entry": "dentist", "notes": "card"}))
    assert "too old to change notes" in allowed.heard_back


def test_an_entry_of_another_calendar_is_named_as_such(allowed):
    step = ("calendar_change", {"entry": "football", "start": local(4, "16:00")})
    allowed.do("Move the football to 16.", step)
    assert "in another of your person's calendars" in allowed.heard_back
    assert "Family" not in allowed.heard_back
    assert not allowed.cards()


def suggest_tax(allowed, **more):
    allowed.do("Suggest a time for the tax papers.", put("Tax papers", 4, "16:00", "18:00", only_suggest=True, **more))
    return allowed.run("calendar-suggestions").suggestions[0]


def answer(allowed, one, *, take: bool):
    return allowed.run("calendar-suggestion-answer", session_id=one.session_id, hand_id=one.hand_id, take=take)


def test_a_suggestion_the_calendar_answered_too_late_is_never_put_in_twice(allowed, monkeypatch):
    one, create = suggest_tax(allowed), CalendarWorld.create_event

    def late(world, event, *, repeat=None):
        create(world, event, repeat=repeat)
        msg = "gws did not answer within 30 seconds; it may have happened: look in Google before trying again."
        raise HeinzelError(msg)

    monkeypatch.setattr(CalendarWorld, "create_event", late)
    with pytest.raises(UnknownOutcomeError, match="Look there first"):
        answer(allowed, one, take=True)
    (left,) = allowed.run("calendar-suggestions").suggestions
    assert left.unsure
    with pytest.raises(HeinzelError, match="nothing like this"):
        answer(allowed, left, take=True)
    assert len(allowed.world.titled("Tax papers")) == 1
    assert not answer(allowed, left, take=False).suggestions


def test_a_suggestion_the_calendar_refused_still_waits(allowed):
    one = suggest_tax(allowed)
    allowed.world.away = {"all"}
    with pytest.raises(HeinzelError, match="could not be reached"):
        answer(allowed, one, take=True)
    allowed.world.away = set()
    (again,) = allowed.run("calendar-suggestions").suggestions
    assert not again.unsure
    answer(allowed, again, take=True)
    assert len(allowed.world.titled("Tax papers")) == 1


def test_a_taken_suggestion_has_its_undo_below_the_answer_that_made_it(allowed):
    step = {"entry": "Lunch with Nele", "start": local(4, "13:00"), "only_suggest": True}
    allowed.do("Suggest another day for the lunch with Nele.", ("calendar_change", step))
    answer(allowed, allowed.run("calendar-suggestions").suggestions[0], take=True)
    with allowed.user.local("web-session"):
        messages = allowed.crud.snapshot(allowed.helmi).messages
    (done,) = [each for each in allowed.run("hands", session_id=allowed.helmi).hands if each.state == "done"]
    assert done.turn in {each.turn_id for each in messages if each.reached_out}
    assert "press Undo below that answer" in allowed.do("Take that back.", ("take_back", {}))
    allowed.run("hand-undo", session_id=allowed.helmi, hand_id=done.hand_id)
    assert allowed.world.titled("Lunch with Nele")[0].start == at(3, "12:30")


@pytest.mark.parametrize(
    ("said", "step"),
    [
        ("Cancel the gym next week.", ("calendar_cancel", {"entry": "gym", "whole_series": True})),
        ("Move the gym to Friday at 8.", ("calendar_change", {"entry": "gym", "whole_series": True, "start": 0})),
        ("Put tea in on Friday at 17.", put("Tea", 4, "17:00", repeat="FREQ=WEEKLY")),
        ("Put tea in on Friday at 17.", put("Tea", 4, "17:00", "23:00")),
        ("Put tea in on Friday at 17.", put("Tea", 2, "17:00")),
        ("Put tea in on Friday at 17.", put("Tea", 4, "17:45")),
        ("Put tea in at 5.", put("Tea", 4, "17:00")),
    ],
)
def test_after_a_strangers_words_what_a_sentence_does_not_say_waits_on_a_card(allowed, said, step):
    for day in (1, 8, 15):
        allowed.world.add("Gym", at(day, "07:00"), 60, series="gym")
    if step[1].get("start") == 0:
        step[1]["start"] = local(4, "08:00")
    allowed.do("What is on next week?", LOOK)
    allowed.do(said, step)
    assert not allowed.world.calls
    assert len(allowed.cards()) == 1


def test_the_day_is_named_by_its_weekday_or_as_today_or_tomorrow():
    monday = date(2027, 1, 4)
    assert day_said("Tee am Freitag, bitte", date(2027, 1, 8), monday)
    assert day_said("Tea tomorrow", date(2027, 1, 5), monday)
    assert not day_said("Tea on Friday", date(2027, 1, 7), monday)
    assert not day_said("Tea on Friday", date(2027, 1, 22), monday), "that Friday is weeks away"
    assert not day_said("Do so this month", monday, date(2027, 1, 3))


@pytest.mark.parametrize(
    ("raw", "seen"),
    [
        ("Secret notes", {"private": True, "withheld": ["description"]}),
        (LONG, {"description": "Agenda " + "x" * 1993}),
        ("<b>Bring</b> the card", {"description": "Bring the card"}),
        ("", {"conference_url": "https://meet.example.com/larch"}),
        ("", {"free": True}),
        ("", {"location": "x" * 400}),
        ("", {"location": "x" * 300}),
    ],
    ids=["private", "long", "formatted", "call", "free", "longplace", "cutplace"],
)
def test_undo_cancel_older_connector(older, raw, seen):
    noted(older, raw, **seen)
    older.do("Cancel the dentist.", ("calendar_cancel", {"entry": "dentist"}))
    assert not older.world.calls
    (card,) = older.cards()
    assert card.arguments["undo"].startswith("Undo can't bring it back")
    assert "calendar's own trash" in card.arguments["undo"]
    assert older.confirm().status == "done"
    (hand,) = older.run("hands", session_id=older.helmi).hands
    assert hand.undo == card.arguments["undo"]
    said = older.do("Take that back.", ("take_back", {}))
    assert "It lies in the calendar's own trash for some time" in said
    assert "Taken back:" not in said
    assert not older.world.titled("Dentist"), "a poorer one was put in"
    assert older.world.calls == ["cancel"]


def test_an_older_connector_puts_a_plain_entry_in_again_and_the_card_says_so(older):
    was = older.world.titled("Dentist")[0]
    older.do("Cancel the dentist.", ("calendar_cancel", {"entry": "dentist"}))
    assert older.cards()[0].arguments["undo"].startswith("Undo puts in a new entry with the same title, time and place")
    older.confirm()
    assert "Taken back:" in older.do("Take that back.", ("take_back", {}))
    (now,) = older.world.titled("Dentist")
    assert (now.start, now.end, now.location) == (was.start, was.end, was.location)


def test_after_a_strangers_words_nothing_is_cancelled_or_emptied_without_a_press(allowed):
    allowed.do("What is on next week?", LOOK)
    allowed.do("Is the dentist on Tuesday?", ("calendar_cancel", {"entry": "dentist"}))
    allowed.do("Where is the dentist on Tuesday?", ("calendar_change", {"entry": "dentist", "place": ""}))
    assert not allowed.world.calls
    assert len(allowed.cards()) == 2


@pytest.mark.parametrize(
    ("message", "new"),
    [("Is the dentist in Porto?", {"place": "Porto"}), ("Is the dentist called Larch?", {"title": "Larch"})],
    ids=["place", "title"],
)
def test_a_question_after_a_strangers_words_replaces_no_place_and_no_title(allowed, message, new):
    assert allowed.world.titled("Dentist")[0].location
    allowed.do("What is on next week?", LOOK)
    allowed.do(message, ("calendar_change", {"entry": "dentist", **new}))
    assert not allowed.world.calls
    assert len(allowed.cards()) == 1


@pytest.mark.parametrize(
    ("message", "step"),
    [
        ("Is the dentist on Friday at 17?", ("calendar_change", {"entry": "dentist", "start": 17})),
        ("Is the dentist on Friday at 17", ("calendar_change", {"entry": "dentist", "start": 17})),
        (
            "Hm, I wonder. Is there a dentist on Friday at 17? Thanks.",
            ("calendar_put", {"title": "Dentist", "start": 17}),
        ),
        ("Steht der Dentist am Freitag um 17 Uhr drin?", ("calendar_change", {"entry": "Dentist", "start": 17})),
        ("Don't move the dentist to Friday at 17.", ("calendar_change", {"entry": "dentist", "start": 17})),
    ],
    ids=["move", "nomark", "put", "german", "no"],
)
def test_a_question_after_a_strangers_words_moves_and_puts_nothing(allowed, message, step):
    allowed.do("What is on next week?", LOOK)
    allowed.do(message, (step[0], step[1] | {"start": local(4, "17:00")}))
    assert not allowed.world.calls
    assert len(allowed.cards()) == 1


@pytest.mark.parametrize("message", ["Move the dentist to Friday at 17.", "Can you move the dentist to Friday at 17?"])
def test_an_order_after_a_strangers_words_still_moves_at_once(allowed, message):
    allowed.do("What is on next week?", LOOK)
    allowed.do(message, ("calendar_change", {"entry": "dentist", "start": local(4, "17:00")}))
    assert allowed.world.titled("Dentist")[0].start == at(4, "17:00")
    assert not allowed.cards()


LINES = {
    "place": ("location", "Room 1 " + "x" * 392 + "END", "Porto"),
    "link": ("location", "https://meet.example.com/j?" + "a=b&" * 90, "Porto"),
    "cut": ("location", "x" * 300, "Porto"),
    "title": ("title", "Dentist " + "y" * 391 + "END", "Larch"),
    "new": ("location", "Birch Street 4", "x" * 300),
}


@pytest.mark.parametrize(("name", "old", "new"), LINES.values(), ids=LINES)
def test_a_line_undo_could_not_bring_back_whole_is_not_replaced(allowed, name, old, new):
    was = allowed.world.titled("Dentist")[0].model_copy(update={name: old})
    allowed.world.keep("main", was)
    field = "title" if name == "title" else "place"
    allowed.do(f"Make that {new}.", ("calendar_change", {"entry": "dentist", field: new}))
    assert "Undo could not bring it back whole" in allowed.heard_back
    assert not allowed.world.calls
    assert not allowed.cards()
    # The operation behind a card says no, too.
    shown = kept(was)
    with pytest.raises(HeinzelError, match="Undo could not bring it back whole"):
        allowed.run(
            "calendar-change",
            session_id=allowed.helmi,
            entry=bare_line(shown),
            expected_event=was.id,
            expected_state=shown,
            **{f"new_{field}": new},
        )
    assert not allowed.world.calls


def test_an_entry_with_a_long_place_is_still_moved_and_moved_back(allowed):
    was = allowed.world.titled("Dentist")[0].model_copy(update={"location": "x" * 400})
    allowed.world.keep("main", was)
    allowed.do(
        "Move the dentist to Friday at 17.", ("calendar_change", {"entry": "dentist", "start": local(4, "17:00")})
    )
    assert allowed.world.titled("Dentist")[0].start == at(4, "17:00")
    assert "Taken back:" in allowed.do("Take that back.", ("take_back", {}))
    (now,) = allowed.world.titled("Dentist")
    assert (now.start, now.location) == (was.start, was.location)


def test_a_place_goes_in_at_once_where_none_was(allowed):
    was = allowed.world.titled("Dentist")[0]
    allowed.world.keep("main", was.model_copy(update={"location": None}))
    allowed.do("What is on next week?", LOOK)
    allowed.do("The dentist is in Porto.", ("calendar_change", {"entry": "dentist", "place": "Porto"}))
    assert allowed.world.titled("Dentist")[0].location == "Porto"


def test_another_month(allowed):
    allowed.do("What is on next week?", LOOK)
    day = at(4, "17:00")
    later = next(each for n in range(20, 90) if (each := day + timedelta(days=n)).day == day.day)
    step = ("calendar_put", {"title": "Tea", "start": f"{later:%Y-%m-%dT%H:%M}"})
    allowed.do(f"Put tea in on {day.day} {day:%B} at 17.", step)
    allowed.do(f"Put tea in on the {day.day} at 17.", step)
    assert not allowed.world.calls
    assert len(allowed.cards()) == 2
    allowed.do(f"Put tea in on {day.day} {day:%B} at 17.", put("Tea", 4, "17:00"))
    assert allowed.world.titled("Tea")


@pytest.mark.parametrize(
    ("message", "day", "named"),
    [
        ("Tea on 8 January at 17", date(2027, 1, 8), True),
        ("Tea on 8 January at 17", date(2027, 3, 8), False),
        ("Tea on 8 January at 17", date(2027, 1, 17), False),
        ("Tea on 8 January at 17", date(2028, 1, 8), False),
        ("Tea on 8 January 2028", date(2028, 1, 8), True),
        ("Tee am 8. M\u00e4rz um 17 Uhr", date(2027, 3, 8), True),
        ("Tea on March 8th, 17:00", date(2027, 3, 8), True),
        ("Tee am 8.3. um 17 Uhr", date(2027, 3, 8), True),
        ("Tee am 8.3.28", date(2028, 3, 8), True),
        ("Tea on 2027-03-08", date(2027, 3, 8), True),
        ("Tea on 3/8 at 17", date(2027, 3, 8), False),
        ("Tea on Friday 22 January", date(2027, 1, 8), False),
        ("Tea on the 8th at 17", date(2027, 1, 8), True),
        ("Tea on the 8th at 17", date(2027, 2, 8), False),
        ("Tea at 17", date(2027, 1, 17), False),
        ("Tea at 17:00", date(2027, 1, 17), False),
        ("Tea on the 17th at 17", date(2027, 1, 17), True),
        ("Tea in 2027", date(2027, 1, 20), False),
        ("Tea on the 3rd", date(2027, 1, 3), False),
        ("May I have tea on the 8th", date(2027, 1, 8), True),
    ],
)
def test_a_day_is_named_with_its_month_or_by_the_next_such_number(message, day, named):
    assert day_said(message, day, date(2027, 1, 4), 17) is named


@pytest.mark.parametrize(("name", "field"), [("location", "place"), ("title", "title")])
def test_no_card_that_can_only_fail(allowed, name, field):
    """A line that Undo could not bring back whole is refused before a card, for the press could only fail."""
    was = allowed.world.titled("Dentist")[0]
    allowed.world.keep("main", was.model_copy(update={name: "Dentist " + "x" * 392}))
    allowed.do("What is on next week?", LOOK)
    allowed.do("Make the dentist Porto.", ("calendar_change", {"entry": "dentist", field: "Porto"}))
    assert not allowed.cards()
    assert not allowed.world.calls
    assert "Undo could not bring it back whole" in allowed.heard_back


def test_a_wish_written_at_another_computer_waits_on_a_card(allowed, monkeypatch):
    accept = allowed.crud.accept

    def from_there(*about):
        with elsewhere(allowed.user):
            return accept(*about)

    monkeypatch.setattr(allowed.crud, "accept", from_there)
    allowed.do("Put in the tax papers, Monday at 16.", put("Tax papers", 0, "16:00", "18:00"))
    assert len(allowed.cards()) == 1, allowed.heard_back
    assert not allowed.world.calls


def test_a_time_is_meant_on_the_clock_of_the_person_and_the_card_says_both(allowed, monkeypatch):
    """A person who travels has another clock than their calendar (ADR 0251)."""
    here = at(0, "16:00").utcoffset()
    zone = timezone(here - timedelta(hours=1))
    monkeypatch.setattr(_calendar_tools, "person_zone", lambda: zone)
    allowed.do("Put in the tax papers, Monday at 16.", put("Tax papers", 0, "16:00", "18:00"))
    assert not allowed.world.calls, "the two clocks differ, so the person sees both first"
    [card] = allowed.cards()
    assert "17:00 to 19:00" in card.arguments["when"]
    assert "Mon 16:00 on your clock" in card.arguments["when"]
    assert allowed.confirm().status == "done"
    (made,) = allowed.world.titled("Tax papers")
    assert made.start.astimezone(UTC) == at(0, "17:00").astimezone(UTC)

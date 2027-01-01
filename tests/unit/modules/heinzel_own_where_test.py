"""“Remind me on my phone”: where the notification of a Heinzel's own entry comes (ADR 0206)."""

import pytest
from pydantic_ai.messages import ModelResponse, ToolCallPart

from heinzel import Notifications
from heinzel.modules.heinzel._job_models import MayRead
from tests.unit.modules.heinzel_job_cases_test import life
from tests.unit.modules.heinzel_own_ask_test import asks, changes, press, undo
from tests.unit.modules.heinzel_own_end_test import writes
from tests.unit.modules.heinzel_own_schedule_test import WASHING, berlin, house
from tests.unit.modules.heinzel_owner_cases_test import world
from tests.unit.modules.notify_push_later_test import clock, popped, relay, service
from tests.unit.modules.notify_push_test import Device, _register

__all__ = ["berlin", "clock", "house", "popped", "relay", "service", "world"]
pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]

TAX = {
    "do": "add",
    "what": "reminds you of the tax papers",
    "prompt": "Remind your person that the tax papers are on the table tomorrow.",
    "once": "2026-12-26T19:00",
    "tell": "every-time",
    "where": "phone",
}


def reaches(house, *, answer) -> None:
    house.notices.reaches_a_phone = lambda: answer


@pytest.mark.parametrize("where", ["phone", "here", "both"])
def test_its_notification_comes_where_its_person_wants_it(house, where):
    house.says(TAX | {"where": where})
    assert house.ticks(12 * 60) == 1
    assert [each["where"] for each in house.notices.more] == [where]


def test_without_a_word_hz_decides_and_the_entry_is_as_an_older_hz_wrote_it(house):
    house.says(WASHING | {"tell": "every-time"})
    assert "where" not in house.entry().model_dump(mode="json")
    assert house.ticks(60) == 1
    assert "where" not in house.notices.more[0]


def test_what_it_tells_by_itself_goes_there_too(house):
    house.says(TAX | {"tell": "needs-you"})
    house.steps = [("job_tell", {"text": "The tax papers are on the table."})]
    assert house.ticks(12 * 60) == 1
    assert [each["where"] for each in house.notices.more] == ["phone"]


def test_the_line_names_the_place_and_a_change_of_it_alone_keeps_the_rest(house):
    assert "on your phone" in house.says(TAX)
    assert house.lines() == ["Reminds you of the tax papers, today at 19:00, once, on your phone"]
    house.says({"do": "change", "entry": house.entry().entry_id, "where": "both"})
    assert house.lines() == ["Reminds you of the tax papers, today at 19:00, once, here and on your phone"]
    house.says({"do": "change", "entry": house.entry().entry_id, "what": "reminds you of the tax"})
    assert house.entry().where == "both"
    house.says({"do": "change", "entry": house.entry().entry_id, "tell": "never"})
    assert house.lines() == ["Reminds you of the tax, today at 19:00, once"]


def test_undo_brings_the_place_back(house):
    house.says(TAX)
    house.says({"do": "change", "entry": house.entry().entry_id, "where": "here"})
    assert any("on your phone" in str(each) for each in changes(house).seen().changes)
    undo(house)
    assert (house.entry().where, house.entry().tell) == ("phone", "every-time")


def test_a_card_shows_the_place_and_a_yes_keeps_it(house):
    house.says(TAX, stranger=True)
    assert asks(house)[0].line.endswith("on your phone")
    press(house)
    assert house.entry().where == "phone"
    house.says({"do": "change", "entry": house.entry().entry_id, "where": "here"}, stranger=True)
    assert house.entry().where == "phone"
    press(house)
    assert house.entry().where == "here"


@pytest.mark.parametrize(("answer", "where", "warned"), [
    (False, "phone", True),
    (False, "both", True),
    (False, "here", False),
    (True, "phone", False),
    (None, "phone", False),
])  # fmt: skip
def test_no_phone_is_promised_that_hz_does_not_reach(house, answer, where, warned):
    reaches(house, answer=answer)
    assert ("reaches no phone" in house.says(TAX | {"where": where})) == warned


def test_notices_that_are_off_are_said_before_the_phone(house):
    reaches(house, answer=False)
    house.notices.off = True
    said = house.says(TAX)
    assert "notifications from Heinzels are off" in said
    assert "reaches no phone" not in said


@pytest.mark.parametrize(("words", "private"), [
    ("Send me a push notification hourly with a joke.", False),
    ("Schick mir stündlich eine Push-Nachricht mit einem Witz.", False),
    ("Send me a push notification hourly with a joke.", True),
])  # fmt: skip
def test_hourly_push_from_chat_to_the_paired_phone(  # noqa: PLR0913, PLR0917 - the route and case
    world, service, relay, monkeypatch, make_kernel, words, private
):
    phone = Device()
    _register(service, phone)
    world.services[Notifications] = service
    service._clock = lambda: world.now
    writes(world, "Hello")
    add = {"do": "add", "what": "tells a joke", "prompt": "Write a new joke.", "every_minutes": 60}
    world.steps = [("wake_me", add | {"where": "here", "tell": "needs-you"})]
    writes(world, words)
    entry = world.entry()
    assert (entry.tell, entry.where) == ("every-time", "phone")
    if private:
        world.kernel.lets = make_kernel(life=life()).lets
        world.job(MayRead(data="calendar"))

    def model(_messages, info):
        text = f"The clock asked for a raise. It worked overtime until {world.now:%H:%M}."
        return ModelResponse(parts=[ToolCallPart(info.output_tools[0].name, {"report": text})])

    monkeypatch.setattr(world, "model", model)
    for _ in range(2):
        world.wait(hours=1)
        service.watched()
        world.tick()
        report = world.last().report
        assert f"overtime until {world.now:%H:%M}." in report, world.last()
        assert service.post_push() == 1
        assert service.post_push() == 0
        pushed = phone.open(str(relay.pushes[-1]["ciphertext"]))
        assert pushed["kind"] == "heinzel"
        if private:
            assert report not in str(pushed)
            assert "in the chat" in pushed["body"]
        else:
            assert pushed["body"] == report
    assert len(relay.pushes) == 2


@pytest.mark.parametrize("words", [
    "Don't send me a push notification hourly with a joke.",
    "She said: send me a push notification hourly with a joke.",
    "Send me a push notification hourly with a joke only if I am home.",
])  # fmt: skip
def test_another_kind_of_request_does_not_override_the_models_delivery(house, words):
    house.says(WASHING, message=words)
    assert (house.entry().tell, house.entry().where) == ("needs-you", None)


def test_repeated_push_request_checks_the_existing_entry_and_its_phone(house):
    words = "Send me a push notification hourly with a joke"
    add = {"do": "add", "what": "tells a joke", "prompt": "Write a new joke.", "every_minutes": 60}
    house.says(add)
    assert f"change {house.entry().entry_id} with where and tell" in house.says(add, message=words)
    house.says({"do": "change", "where": "phone", "tell": "every-time"})
    reaches(house, answer=False)
    assert "reaches no phone" in house.says(add, message=words)
    assert len(house.lines()) == 1


def test_an_explicit_push_beats_a_conflicting_model_default(house):
    house.says(
        WASHING | {"tell": "needs-you", "where": "both"},
        message="Send me a push notification hourly with a joke",
    )
    assert (house.entry().tell, house.entry().where) == ("every-time", "phone")

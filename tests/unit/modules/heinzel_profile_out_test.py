"""The private profile stays in hz: a search, an address, a call or a message that repeats it does not go out."""

import json
from functools import partial

import pytest

from heinzel.kernel._browser import BrowserBridge
from heinzel.kernel.session._chat_services import FoundMcpServers
from heinzel.modules.heinzel import _search, _search_ways, _web_fetch
from heinzel.modules.heinzel._data_journal import turns_that_heard_a_stranger, turns_that_read
from heinzel.modules.heinzel._message_models import Address
from heinzel.modules.heinzel._message_road import MessageRoad
from heinzel.modules.heinzel._note_book import NoteBook
from heinzel.modules.heinzel._note_models import NoteBy
from heinzel.modules.heinzel._page_fetch import Brought
from heinzel.modules.heinzel._person_profile import person_profile, write_profile
from heinzel.modules.heinzel._profile_out import repeats_profile
from heinzel.services.session._stays_private import NOT_SENT
from tests._fake_browser import FakeDesktop
from tests.unit.modules import heinzel_data_rights_test, heinzel_message_test, heinzel_note_tools_test
from tests.unit.modules.heinzel_search_test import Web

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]

LINE = "I never eat nuts, and I ride a red bicycle to work."
PROFILE = f"Short answers.\n\n{LINE}\nWrite to me at Larch@Example.org or call +49 (0)30 555-0142."
chats = heinzel_note_tools_test.chats
crew = heinzel_message_test.crew
chat, kernel, person = (getattr(heinzel_data_rights_test, name) for name in ("chat", "kernel", "person"))
ran, during = heinzel_data_rights_test.ran, heinzel_data_rights_test.during


def save(kernel):
    write_profile(NoteBook(kernel), NoteBy(), PROFILE, person_profile(kernel).version)


@pytest.mark.parametrize(
    ("said", "typed", "repeats"),
    [
        ("who rides a RED bicycle, to work?", "", False),
        ("and I ride a red bicycle!", "", True),
        ("AND i ride... a red\nbicycle", "", True),
        ("https://larch.org/?q=and+I+ride+a+red+bicycle", "", True),
        ("https://larch.org/and%20I%20ride%20a%20red%20bicycle", "", True),
        ("and I ride a red bicycle", "Say that I ride, and I ride a red bicycle", False),
        ("https://larch.org/?m=larch%40example.org", "", True),
        ("larch@example.org", "My mail is larch@example.org", False),
        ("call 030 5550142", "", True),
        ("call 49305550142", "", True),
        ("call 030 5550142", "It is 030 555 0142", False),
        ("the year 2026", "", False),
        ("weather in Bremen", "", False),
    ],
)
def test_six_words_in_a_row_a_mail_or_a_long_number_repeat_it(said, typed, repeats):
    assert repeats_profile(PROFILE, said, typed) is repeats


@pytest.fixture
def web(monkeypatch):
    made = Web()
    made.opened = []

    def bring(address, *_, **__):
        made.opened.append(address)
        return Brought(address, media="text/plain", body=b"A page")

    monkeypatch.setattr(_search_ways, "plugin_search", lambda *_: made)
    monkeypatch.setattr(_search, "TurnSearch", partial(_search.TurnSearch, see=made.see))
    monkeypatch.setattr(_web_fetch, "bring", bring)
    return made


def test_a_search_and_an_address_with_it_do_not_go_out(chats, web):
    save(chats.kernel)
    helmi = chats.new("Helmi")
    chats.say(
        helmi,
        "Look something up",
        ("web_search", {"words": "I never eat nuts, and I ride"}),
        ("web_fetch", {"address": "https://larch.org/?q=larch@example.org"}),
    )
    assert [NOT_SENT.rstrip(".") in json.dumps(each) for each in chats.back] == [True, True]
    assert (web.asked, web.opened) == ([], [])
    assert not turns_that_read(chats.events(helmi))
    assert not turns_that_heard_a_stranger(chats.events(helmi))
    chats.say(helmi, "Look something up", ("web_search", {"words": "who eats nuts"}))
    assert web.asked == ["who eats nuts"]


def test_what_the_person_typed_here_goes_out(chats, web):
    save(chats.kernel)
    words = "I never eat nuts, and I ride"
    chats.say(chats.new("Helmi"), f"Search for: {words}", ("web_search", {"words": words}))
    assert web.asked == [words]


def test_no_tool_that_goes_out_without_a_card_carries_it(chat, kernel, ran):
    desktop = FakeDesktop()
    kernel.bind(BrowserBridge, desktop)
    kernel.bind(FoundMcpServers, servers := heinzel_data_rights_test.Servers())
    turn = chat.begin("now")
    turn.rights.repeats = lambda _: True
    ended = heinzel_data_rights_test.outward(turn, desktop)
    assert {name for name, said in ended.items() if NOT_SENT not in said} == set()
    assert (ran, servers.called, desktop.commands) == ([], [], [])
    assert turn.turn not in turns_that_read(chat.events)
    turn.rights.repeats = lambda said: LINE in said
    turn.call("errands_lookup", words="rain")
    assert ran == ["lookup"]


class Road(MessageRoad):
    """One Heinzel in a workspace that shares everything, and one in another."""

    birch = Address(heinzel=f"hz-{'7' * 26}", name="Bodo", workspace="ws-1", workspace_name="birch")
    work = Address(heinzel=f"hz-{'8' * 26}", name="Wilma", workspace="ws-2", workspace_name="work")

    def there(self):
        return [self.birch, self.work]

    def crew(self):
        return [self.birch]


@pytest.mark.parametrize(("to", "goes"), [("Nele", True), ("Bodo on birch", True), ("Wilma on work", False)])
def test_a_message_carries_it_only_where_everything_is_shared(crew, monkeypatch, to, goes):
    monkeypatch.setattr(heinzel_message_test._message_tools, "WAIT", heinzel_message_test.timedelta(seconds=0.1))
    crew.services[MessageRoad] = Road()
    crew.make("Nele")
    save(crew.kernel)
    crew.minds = {
        "Helmi": heinzel_message_test.asks(to, f"Know this: {LINE}"),
        "Nele": lambda _: "I read it.",
    }
    said = crew.says("Tell them about me.")
    assert (NOT_SENT.rstrip(".") in said) is not goes
    assert bool(crew.all()) is goes

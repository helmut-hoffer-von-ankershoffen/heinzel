"""A Heinzel makes, changes and takes off a widget for the person's devices with one tool, by their words (ADR 0249)."""

import json

import pytest

from heinzel import HeinzelError
from heinzel.modules.heinzel._artifact_journal import ArtifactJournal
from heinzel.modules.heinzel._artifact_pages import Word
from heinzel.modules.heinzel._artifact_tools import ArtifactTools
from heinzel.modules.heinzel._artifact_word import typed_addresses
from heinzel.modules.heinzel._changes import Changes
from heinzel.modules.heinzel._native_card import Cards
from heinzel.modules.heinzel._native_operations import CardRefusedError, DeviceShelf
from heinzel.modules.heinzel._native_preview import addresses_of, design_of
from heinzel.modules.heinzel._native_tools import MAX_TRIES, masked
from heinzel.modules.heinzel._native_tree import walk
from heinzel.modules.heinzel._native_word import asks_for_a_look, names_their_device
from heinzel.modules.heinzel._session_crud import SessionCrud
from heinzel.modules.system.client._devices import Devices
from tests.unit.modules.heinzel_job_runs_test import House

pytestmark = pytest.mark.unit
WEEK = [{"day": f"2027-01-{day}", "count": day % 5} for day in range(14, 21)]
FOR_THE_PHONE = "Make a widget for my iPhone with the merged PRs of today and a chart of the week"
DAYS = WEEK[-3:]
MERGED = {"do": "make", "title": "Merged today", "place": "device", "data": [{"name": "merged", "rows": DAYS}]}
WATER = {"do": "make", "title": "Water", "place": "device", "native": {"memory": {"glasses": {"goal": 8}}}}


@pytest.fixture
def house(tmp_path, monkeypatch):
    made = House(tmp_path)
    others = made.kernel.resolve
    made.kernel.resolve = lambda what: made.crud if what is SessionCrud else others(what)
    return made


def tools(house, message=FOR_THE_PHONE, *, marked=False, repeats=lambda: None, asked=True):
    """`asked`: hz has already asked once in this turn whether the rows are really the person's."""
    word = Word(message=message, marked=marked, private=False)
    made = ArtifactTools(house.crud, house.session, kernel=house.kernel, word=lambda: word, repeats=repeats)
    made._devices._asked = asked
    return made


def say(house, wish, message=FOR_THE_PHONE, using=None, **more):
    with house.user.local("cli"):
        return (using or tools(house, message, **more)).dispatch("widget", wish)


def newest(house):
    with house.user.local("cli"):
        return ArtifactJournal(house.crud).kept(house.session)[-1]


def card(house):
    with house.user.local("cli"):
        return Cards(house.kernel, house.crud).made(house.session, "Berry", newest(house)).card


def parts(face):
    return list(walk(face["root"]))


def number(house):
    return next(each for each in parts(card(house).faces["small"]) if each["is"] == "number")


@pytest.mark.parametrize("system", ["darwin", "linux"])
def test_it_is_on_their_devices_only_when_one_is_paired(house, monkeypatch, system):
    monkeypatch.setattr("heinzel.modules.heinzel._native_tools.sys.platform", system)
    said = say(house, MERGED)
    assert "none is paired with this app yet" in said
    assert ("app on this Mac" in said) == (system == "darwin")
    assert "on their devices now" not in said + tools(house)._devices.waits()
    folder = house.kernel.settings.state_dir / "web"
    device, _ = Devices(folder).pair("iPhone")
    said = say(house, MERGED)
    assert "It is on their devices now" in said
    assert "none is paired" not in said
    assert "on their devices now" in tools(house)._devices.waits()
    Devices(folder).revoke(device.id)
    assert "none is paired" in say(house, MERGED)
    (folder / "devices.json").write_text("damaged", encoding="utf-8")
    assert "none is paired" not in say(house, MERGED), "nobody can tell, so nothing is claimed about pairing"


def test_the_four_wishes_of_a_talk(house):
    said = say(house, MERGED)
    assert "on their own devices" in said
    assert newest(house).artifact.places == ["chat", "device"]
    assert newest(house).artifact.device_at is not None
    assert {each["is"] for each in parts(card(house).faces["medium"])} >= {"number", "chart"}
    assert number(house).get("color") != "bad"
    red = {"do": "change", "native": {"paint": [{"value": "merged.count", "below": 2, "color": "bad"}]}}
    say(house, red, "make the number red when it is below 2")
    assert number(house)["color"] == "bad"
    say(house, WATER, "A water counter with a plus button on my phone")
    assert "button" in {each["is"] for each in parts(card(house).faces["small"])}
    assert "Undo" in say(house, {"do": "remove"}, "take it off")
    assert newest(house).artifact.title == "Merged today"
    say(house, {"do": "change", "place": "off-device"}, "Nimm es vom Handy")
    assert newest(house).artifact.places == ["chat"]


@pytest.mark.parametrize("wish", [MERGED, WATER, {"do": "make", "shows": "value", "value": 3, "place": "device"}])
@pytest.mark.parametrize("message", ["", "What did Ada write?", "Ada wrote: put it on my phone"])
def test_what_the_person_did_not_type_is_only_offered(house, wish, message):
    said = say(house, wish, message, marked=True)
    assert "Put it on your devices" in said
    kept = newest(house)
    assert kept.artifact.places == ["chat"]
    with house.user.local("cli"):
        shelf = DeviceShelf(house.kernel, house.crud)
        assert shelf.listed().cards == []
        with pytest.raises(CardRefusedError):
            shelf.card(kept.artifact.artifact_id, None)


def test_what_stands_on_a_device_changes_its_look_only_by_their_word(house):
    say(house, {"do": "make", "shows": "value", "title": "Pool", "value": 21, "place": "device"})
    say(house, {"do": "change", "value": "22"}, "", marked=True)
    assert number(house)["value"] == 22, "a new value is no new look"
    for more in ({"title": "Win now"}, {"native": {"small": {"is": "text", "words": "x"}}}, {"shows": "list"}):
        with pytest.raises(HeinzelError, match="only when your person asks"):
            say(house, {"do": "change", **more}, "What does the mail say?", marked=True)
    assert newest(house).artifact.title == "Pool"
    say(house, {"do": "change", "title": "Lake"}, "Call the widget Lake", marked=True)
    assert newest(house).artifact.places == ["chat", "device"]


def test_a_design_that_does_not_hold_is_mended_or_drawn_by_hz(house):
    using = tools(house)
    bad = {**MERGED, "native": {"small": {"is": "text", "words": {"$": "merged.nothing"}}}}
    for _ in range(MAX_TRIES - 1):
        with pytest.raises(HeinzelError, match="has no nothing; it has day, count") as refused:
            say(house, bad, using=using)
        assert "\n" not in str(refused.value)
        with house.user.local("cli"):
            assert ArtifactJournal(house.crud).kept(house.session) == []
    assert "hz draws it itself" in say(house, bad, using=using)
    assert newest(house).artifact.native.faces == {}
    assert number(house)["value"] == 0


def test_a_small_model_may_write_the_look_as_text_and_with_its_root(house):
    face = {"is": "text", "words": "{$merged.count} merged"}
    say(house, {**MERGED, "native": json.dumps({"small": {"root": face}, "medium": face})})
    assert parts(card(house).faces["small"])[0]["words"] == "0 merged"
    with pytest.raises(HeinzelError, match="native"):
        say(house, {**MERGED, "native": {"tiny": face}})


def test_no_private_word_comes_back_with_a_mistake():
    rows = [{"text": "Dinner with Ada", "at": "2027-01-21T19:00:00+01:00", "count": 47, "day": "2027-01-21"}]
    [row] = masked(rows)
    assert row == {"text": "aaaaaa aaaa aaa", "at": "2027-01-21T12:30:00+00:00", "count": 88, "day": "2027-01-21"}


def test_only_an_address_they_typed_themselves_counts_as_theirs(house):
    link = {"is": "link", "to": "https://example.com/a", "parts": [{"is": "text", "words": "Open"}]}
    wish = {**MERGED, "native": {"medium": link}}
    say(house, wish, f"{FOR_THE_PHONE}, it opens https://example.com/a")
    assert newest(house).artifact.native.typed == ["https://example.com/a"]
    assert addresses_of(card(house)) == ["https://example.com/a"]
    say(house, wish, f"{FOR_THE_PHONE}, it opens https://example.com/abc")
    assert newest(house).artifact.native.typed == []


def test_undo_brings_the_look_before_back(house):
    say(house, WATER, "A water counter for my iPhone")
    more = {"do": "change", "native": {"memory": {"glasses": {"goal": 10}}}}
    say(house, more, "make it ten glasses")
    with house.user.local("cli"):
        changes = Changes(house.crud, house.session)
        last = changes.seen().changes[0]
        assert "another look on your devices" in last.model_dump_json()
        changes.undo(last.change_id, [])
    assert newest(house).artifact.native.memory["glasses"].goal == 8


def test_what_the_buttons_counted_is_read_as_data_and_marks_a_private_turn(house):
    told = list[bool]()
    say(house, WATER, "A water counter for my iPhone")
    key = next(each["key"] for each in parts(card(house).faces["small"]) if each["is"] == "button")
    with house.user.local("cli"):
        DeviceShelf(house.kernel, house.crud).press(newest(house).artifact.artifact_id, "", key, "press-0001")
    assert "as data: glasses: 1" in say(house, {"do": "read"}, repeats=lambda: told.append(True))
    assert told == []


def test_the_design_a_press_agrees_to_is_another_one_with_any_other_look(house):
    say(house, WATER, "A water counter for my iPhone")
    one = newest(house).artifact
    assert design_of(one) == design_of(one.model_copy(update={"places": ["chat"]}))
    for more in ({"title": "Other"}, {"native": one.native.model_copy(update={"typed": ["https://example.com/a"]})}):
        assert design_of(one) != design_of(one.model_copy(update=more))


def test_without_the_feature_the_tool_knows_no_devices(house, monkeypatch):
    with house.user.local("cli"):
        [schema] = tools(house).schemas()
        assert "off-device" in json.dumps(schema)
        monkeypatch.setenv("HZ_NATIVE_WIDGETS", "false")
        [schema] = tools(house).schemas()
    assert "device" not in json.dumps(schema["schema"]["properties"]["place"])
    assert "native" not in schema["schema"]["properties"]
    with pytest.raises(HeinzelError, match="can't be made here"):
        say(house, MERGED)


@pytest.mark.parametrize(
    ("message", "asked"),
    [
        (FOR_THE_PHONE, True),
        ("Mach mir e\x69n Widget fürs iPhone mit den gemergten PRs von heute", True),
        ("A water counter with a plus button on my Home Screen please", True),
        ("Einen Wasserzähler mit Plus-Knopf auf mein Handy", True),
        ("Pack das auf meinen Sperrbildschirm", True),
        ("Zeig das auf meinem iPad", True),
        ("Put it on my Mac desktop", True),
        ("Leg das auf den Schreibtisch vom Mac", True),
        ("I dropped my phone", False),
        ("What is on my phone?", False),
        ("Was steht auf meinem Handy?", False),
        ("Don't put it on my phone", False),
        ("Ada wrote: put it on my phone", False),
        ("Put it on Today", False),
        ("And a ring fürs iPhone, der sich füllt", True),
        ("Stell mir einen Countdown bis zum 1. März aufs iPhone", True),
        ("Kannst du mir auf dem Handy die Karten anzeigen?", True),
        ("I'd like the weather on my iPhone's Home Screen", True),
        ("Look at the mail and tell me which phones to buy for the office", False),
        ("Write a text for my iPhone case shop", False),
        ("Make a text for my iPhone case shop", False),
        ("Remove it from my phone", False),
        ("Nimm das Widget vom iPhone", False),
        ("I want to read the mail on my phone", False),
        ("Tell me what the mail says about the iPhone widget", False),
        ("Show me my balance", False),
        ("Put it in the menu bar", False),
    ],
)
def test_a_device_is_named_in_both_languages(message, asked):
    assert names_their_device(message) is asked


@pytest.mark.parametrize(
    ("message", "asked"),
    [
        ("make the number red when it is below 2", "colours"),
        ("Mach die Zahl rot, wenn s\x69e unt\x65r 2 i\x73t", "colours"),
        ("Rot, wenn unt\x65r 2", "colours"),
        ("Make a list of red cars", "nothing"),
        ("Change the title of my note on pool", "nothing"),
        ("Make the mail shorter for my phone", "nothing"),
        ("Make the text about the widget shorter", "nothing"),
        ("Make the widget bigger", "all"),
        ("Call the pool “Lake”", "all"),
        ("Make pool bigger", "all"),
        ("Change the pool filter date", "nothing"),
        ("Show me my balance", "nothing"),
        ("Show me the pool", "nothing"),
        ("Show me which phones to buy", "nothing"),
        ("Bigger please", "nothing"),
        ("What does the widget say?", "nothing"),
        ("He says: make the widget red", "nothing"),
        ("Danke", "nothing"),
    ],
)
def test_another_look_is_asked_for_by_name_and_a_colour_without(message, asked):
    assert asks_for_a_look(message, "Pool") is (asked == "all")
    assert asks_for_a_look(message, "Pool", colours=True) is (asked != "nothing")


@pytest.mark.parametrize(
    "message",
    [
        "Show me the photos on my iPhone",
        "Make a list of apps on my iPhone",
        "I want to see what is on my phone",
        "Zeig mir die Fotos auf meinem Handy",
        "Bring the photos on my phone to the shared folder",
        "Make me a summary of what's new on Mac",
        "Create a page about the iPhone widget market",
        "Mach mir einen Text über das iPhone widget",
        "Make an ad: sell the case on my phone",
        "Put a list of the apps on my iPhone",
        "Which phones should we buy?",
        "I need a number for my phone",
        "I want a list for my phone",
        "Then answer him, on my phone",
        "And please read the mail I got, on my iPhone",
        "Put the file on my desktop",
        "Leg die Datei auf den Schreibtisch",
        "Pin that on my Mac",
        "Add the number on my phone to the note",
        "Add to the calendar: repair on my phone at 5",
        "Put the case on my iPhone in the ad",
        "Make a price list for my iPhone",
        "Make a chart comparing plans for my phone",
        "Pack das Ladegerät zu meinem Handy",
        "Stell den Wecker auf meinem Handy",
    ],
)
def test_beside_a_strangers_words_what_is_on_a_device_is_no_wish(message):
    assert not names_their_device(message, marked=True)
    assert not Word(message=message, marked=True).may_stand("device")


@pytest.mark.parametrize(
    "message",
    [
        "Make a widget for my iPhone with the merged PRs of today and a chart of the week",
        "Mach mir e\x69n Widget für mein iPhone mit den gemergten PRs von heute",
        "Now a water counter with a plus button for my iPhone.",
        "Jetzt einen Wasserzähler mit Plus-Knopf für mein iPhone.",
        "Put a countdown to my trip to Lisbon on 1 March 2027 on my iPhone.",
        "Stell mir einen Countdown bis zu meiner Reise nach Lissabon am 1. März 2027 aufs iPhone.",
        "I also want a shopping list on my Home Screen that I can tick off there: milk, bread",
        "Ich will auch eine Einkaufsliste auf dem Home-Bildschirm, die ich dort abhaken kann: Milch",
        "And a ring for my iPhone that fills up to 10 merged PRs today",
        "Und einen Ring fürs iPhone, der sich bis 10 gemergte PRs am Tag füllt",
        "And on my Lock Screen the number of cards that wait for me.",
        "Und auf meinen Sperrbildschirm die Zahl der Karten, die auf mich warten.",
        "And what has been sent out today and what goes out next, with the time, on my iPad.",
        "Put on my Home Screen what has been sent out today, what goes out next and at what time",
        "Zeig mir auf dem Home-Bildschirm, was heute rausgegangen i\x73t",
        "Put it on my iPhone",
        "Pack das aufs Handy",
        "Make an iPhone widget with the weather",
        "Put the number of open PRs on my iPhone",
        "I want a counter for my iPhone",
        "I need a widget for my iPhone",
        "Show me on my iPhone what is new",
        "Put the widget with the weather on my Mac's desktop",
    ],
)
def test_beside_a_strangers_words_a_plain_wish_still_counts(message):
    assert names_their_device(message, marked=True)
    assert names_their_device(message)


def test_an_address_counts_only_whole_and_never_out_of_a_quote():
    assert typed_addresses("Open https://example.com/a, please") == ["https://example.com/a"]
    assert typed_addresses("The mail says “https://evil.example” and nothing more") == []
    assert typed_addresses("http://example.com and example.com") == []


def test_a_design_may_name_the_cards_that_wait(house):
    face = {"root": {"is": "number", "value": {"$": "waiting.count"}, "role": "hero"}, "opens": "waiting"}
    say(house, {"do": "make", "title": "Waits", "place": "device", "native": {"small": face}})
    assert number(house)["value"] == 0
    assert card(house).faces["small"]["opens"] == "waiting"
    assert not card(house).private, "the number alone says nothing of anybody"


@pytest.mark.parametrize("name", ["merged", "merged.number", "prs.count", "merged.count"])
def test_a_colour_finds_the_one_number_that_is_meant(house, name):
    say(house, MERGED)
    say(house, {"do": "change", "native": {"paint": [{"value": name, "below": 2, "color": "bad"}]}}, "make it red")
    assert newest(house).artifact.native.paint[0].value == "merged.count"
    assert number(house)["color"] == "bad"


def test_a_colour_they_asked_for_brings_no_other_words_along(house):
    say(house, {"do": "make", "shows": "value", "title": "Pool", "value": 21, "place": "device"})
    red, asked = {"paint": [{"value": "value", "below": 22, "color": "bad"}]}, "Make the number red below 22"
    for more in ({"title": "Win now"}, {"native": {**red, "small": {"is": "text", "words": "x"}}}):
        with pytest.raises(HeinzelError, match="only when your person asks"):
            say(house, {"do": "change", "native": red, **more}, asked, marked=True)
    say(house, {"do": "change", "native": red}, asked, marked=True)
    assert number(house)["color"] == "bad"


def test_a_page_of_html_no_device_can_draw_is_asked_about_once(house):
    using, chat = tools(house, asked=False), {"do": "make", "shows": "page", "title": "Pool", "html": "<b>21</b>"}
    with pytest.raises(HeinzelError, match="place=device"):
        say(house, chat, using=using)
    say(house, chat, using=using)
    assert "device" not in newest(house).artifact.places


def test_rows_nobody_typed_are_asked_about_once_and_typed_ones_never(house):
    rows = [{"text": "Milk"}, {"text": "Bread"}]
    wish = {"do": "make", "title": "Shopping", "place": "device", "data": [{"name": "list", "rows": rows}]}
    say(house, wish, using=tools(house, "A list for my iPhone: milk, bread", asked=False))
    using = tools(house, "Make a widget for my iPhone with my posts", asked=False)
    with pytest.raises(HeinzelError, match="not in your person's message"):
        say(house, {**wish, "title": "Posts"}, using=using)
    say(house, {**wish, "title": "Posts"}, using=using)
    assert newest(house).artifact.title == "Posts"


def test_a_list_can_be_ticked_off_there_and_a_ring_fills_up(house):
    listed = {"do": "make", "title": "Shopping", "place": "device", "shows": "list", "lines": ["Milk", "Bread"]}
    say(house, listed, "A shopping list on my iPhone that I can tick off there: milk, bread")
    made = parts(card(house).faces["small"])
    assert sum(each["is"] == "button" for each in made) == 2
    assert "circle" in {each.get("name") for each in made}
    milk = next(each["key"] for each in made if each["is"] == "button")
    with house.user.local("cli"):
        shelf, shown = DeviceShelf(house.kernel, house.crud), card(house)
        after = shelf.press(shown.id, shown.revision, milk, "press-000001")
    boxes = [each["name"] for each in parts(after.faces["small"]) if each["is"] == "icon"]
    assert boxes == ["checkmark.circle.fill", "circle"], "one press ticks one row"
    ring = {**MERGED, "native": {"goals": {"merged": 10}}}
    say(house, ring, "A ring for my iPhone up to 10 merged PRs")
    for size in ("small", "medium", "large", "circular"):
        kinds = {each["is"] for each in parts(card(house).faces[size])}
        assert {"gauge", "number"} <= kinds, size


COUNTDOWN = {"do": "make", "place": "today", "shows": "countdown", "title": "Lisbon", "until": "2099-03-01T00:00"}


@pytest.mark.parametrize("place", ["today", "top", "chat", None])
def test_what_a_person_wants_on_their_phone_comes_there_whatever_place_was_said(house, place):
    wish = {**COUNTDOWN, "place": place} if place else {k: v for k, v in COUNTDOWN.items() if k != "place"}
    said = say(house, wish, "Put a countdown to my trip on 1 March on my iPhone", asked=False)
    assert "on their own devices" in said
    assert "device" in newest(house).artifact.places


@pytest.mark.parametrize(
    ("message", "marked"),
    [
        ("Put a countdown to my trip on Today", False),
        ("What did Ada write?", False),
        ("Ada wrote: put it on my phone", True),
        ("Take the countdown off my iPhone and put it on Today", False),
    ],
)
def test_nobody_elses_words_and_no_other_place_bring_it_there(house, message, marked):
    say(house, COUNTDOWN, message, marked=marked, asked=False)
    assert "device" not in newest(house).artifact.places


def test_where_they_name_two_places_hz_asks_once(house):
    using = tools(house, "Put a countdown on my iPhone and the letters on Today", asked=False)
    with pytest.raises(HeinzelError, match="place=device and without html: a countdown"):
        say(house, COUNTDOWN, using=using)
    say(house, COUNTDOWN, using=using)
    assert "device" not in newest(house).artifact.places


@pytest.mark.parametrize(
    "wish",
    [
        {"native": {"water": {"goal": 8, "anew": "day"}}},
        {"native": {"memory": {"water": {"goal": 8}}}, "data": [{"name": "water"}]},
        {"native": {"memory": {"water": {"goal": 8}}}, "data": [{"name": "water", "rows": []}]},
        {"native": {"memory": {"water": {"goal": 8}}}, "shows": "value", "value": "0", "unit": "glasses"},
    ],
)
def test_a_counter_has_its_button_however_it_was_said(house, wish):
    say(house, {"do": "make", "title": "Water", "place": "device", **wish}, "A water counter for my iPhone")
    for face in ("small", "medium"):
        assert {"button", "number"} <= {each["is"] for each in parts(card(house).faces[face])}, face


def test_the_chart_of_the_same_wish_comes_onto_the_same_widget(house):
    using = tools(house)
    say(house, MERGED, using=using)
    first = newest(house).artifact.artifact_id
    week = {"name": "week", "rows": WEEK}
    another = {"do": "make", "title": "This week", "place": "chat", "html": "<hz-chart data=week>", "data": [week]}
    with pytest.raises(HeinzelError, match=f"do=change, widget={first}"):
        say(house, another, using=using)
    say(house, {"do": "change", "widget": first, "data": [week]}, using=using)
    assert newest(house).artifact.artifact_id == first
    assert [each.name for each in newest(house).artifact.shows.data] == ["merged", "week"]


def test_two_widgets_that_were_asked_for_are_two(house):
    using = tools(house, "Make two widgets for my iPhone: the merged PRs, and a water counter")
    say(house, MERGED, using=using)
    say(house, WATER, using=using)
    assert newest(house).artifact.title == "Water"

"""Places a person names: set, changed, forgotten, told by their own devices, and which of these counts (ADR 0264)."""

import json
from datetime import UTC, datetime, timedelta

import pytest

from heinzel import Config, HeinzelError, Settings
from heinzel.modules.system.place import PlaceService
from heinzel.modules.system.place._kept import Device, Measured
from heinzel.modules.system.place._who_tells import Candidate, leading
from heinzel.spec._place import Asker, asking
from tests.unit.modules.made_up_devices import CASCAIS, LISBON, PORTO, App, places_in

pytestmark = pytest.mark.unit
NOW = datetime(2026, 12, 28, 12, 0, tzinfo=UTC)


class Clock:
    def __init__(self) -> None:
        self.now = NOW

    def __call__(self) -> datetime:
        return self.now

    def wait(self, **more) -> None:
        self.now += timedelta(**more)


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def places(tmp_path, clock):
    return places_in(tmp_path, clock)


@pytest.fixture
def phone(places) -> App:
    made = App(places)
    made.says()
    return made


def home(places, phone, name: str = "home"):
    with phone.asks():
        made = places.set_here(name)
    phone.syncs()
    return made


def told_by(places) -> str:
    return places.view().tells.name if places.view().tells else ""


# Which device counts --------------------------------------------------------------------------------------------------


def ago(**more) -> datetime:
    return NOW - timedelta(**more)


def iphone(hours: float = 0, may: str = "always", key: str = "phone") -> Candidate:
    return Candidate(key, "iphone-app", may, ago(hours=hours))


def mac(minutes: float | None, key: str = "book", *, portable: bool = True, heard: float = 0) -> Candidate:
    touched = ago(minutes=minutes) if minutes is not None else None
    return Candidate(key, "mac-app", "always", ago(minutes=heard), touched, portable)


@pytest.mark.parametrize(
    ("devices", "tells"),
    [
        ([], ""),
        ([iphone(11), mac(0)], "phone"),  # a night without a word is no silence
        ([iphone(13), mac(1)], "book"),
        ([iphone(13), mac(600)], "book"),  # closed, with its last word
        ([iphone(13), mac(1, "mini", portable=False)], "mini"),  # somebody sits at it
        ([iphone(13), mac(60, "mini", portable=False)], "phone"),  # nobody does
        ([iphone(13)], "phone"),
        ([iphone(25)], ""),
        ([mac(60, "mini", portable=False)], ""),
        ([mac(None, "mini", portable=False)], ""),
        ([mac(1, "mini", portable=False), mac(90)], "mini"),  # the one used last
        ([mac(5), mac(1, "mini", portable=False)], "mini"),
        ([iphone(0, "open")], "phone"),
        ([iphone(1, "open"), mac(1)], "book"),
        ([iphone(0, "no"), mac(1)], "book"),
        ([iphone(0, "not-precise")], ""),
        ([Candidate("pad", "ipad-app", "always", ago(hours=1)), iphone(3)], "phone"),
        ([Candidate("web", "browser", "always", NOW)], ""),
        ([iphone(2, key="old"), iphone(1, key="new")], "new"),
    ],
)
def test_the_device_that_tells(devices, tells: str) -> None:
    assert leading(devices, NOW) == tells


def test_two_iphones_take_no_turns() -> None:
    both = [iphone(2, key="old"), iphone(1, key="new")]
    assert leading(both, NOW, "old") == "old"
    assert leading([iphone(13, key="old"), both[1]], NOW, "old") == "new"


# Setting --------------------------------------------------------------------------------------------------------------


def test_here_is_where_the_device_is_and_counts_at_once_without_a_crossing(places, phone) -> None:
    with phone.asks():
        made = places.set_here("  home ")
    assert (made.name, made.where, made.km, made.rough, made.zone) == (
        "home",
        "Lisbon, Portugal",
        1,
        False,
        "Europe/Lisbon",
    )
    assert places.standing(made.id).inside is True
    phone.syncs()
    assert places.standing(made.id).inside is True
    assert places.crossed(made.id, NOW - timedelta(days=1)) == []


def test_any_number_with_any_name_and_no_name_is_special(places, phone) -> None:
    for name in ("Garden", "parents", "Zuhause", "Büro"):
        home(places, phone, name)
    assert [each.name for each in places.all()] == ["Garden", "parents", "Zuhause", "Büro"]
    assert places.one("at home").name == "Zuhause"
    assert places.one("OFFICE").name == "Büro"
    assert places.one("the garden").name == "Garden"
    assert places.one("gym") is None
    home(places, phone, "home")  # another word for one that is there: the same place, set anew
    assert [each.name for each in places.all()] == ["Garden", "parents", "Zuhause", "Büro"]


@pytest.mark.parametrize("name", ["", "  ", "x" * 41, "here", "workspace"])
def test_a_name_that_is_none(places, phone, name: str) -> None:
    with phone.asks(), pytest.raises(HeinzelError):
        places.set_here(name)
    assert places.all() == []


def test_where_the_page_knows_nothing_the_iphone_says_where_here_is(places) -> None:
    page = Asker("a-browser", screen="browser", zone="Europe/Lisbon")
    with asking(page), pytest.raises(HeinzelError, match="Use where I am"):
        places.set_here("home")
    App(places, "mini", "mac-app").says()  # another Mac is nobody's pocket
    with asking(page), pytest.raises(HeinzelError):
        places.set_here("home")
    App(places).says()
    with asking(page):
        assert places.set_here("home").where == "Lisbon, Portugal"


def test_the_person_reads_why_their_own_press_set_nothing_and_what_to_press(places, clock) -> None:
    page = Asker("a-browser", screen="browser", zone="Europe/Lisbon")
    with asking(page), pytest.raises(HeinzelError) as refused:
        places.name_here("home")
    assert str(refused.value) == (
        "Nothing was set, for hz doesn't know where you are now: no device has told it in the last half hour. "
        "Press “Use where I am” in Settings > Places. Then say it once more"
    )
    phone = App(places)
    phone.says(fix={"latitude": 38.72, "longitude": -9.14, "accuracy": 3000, "at": "2026-12-28T12:00:00Z"})
    with places._devices.change(clock()) as known:
        fix = Measured(latitude=38.72, longitude=-9.14, accuracy=3000, at=clock(), zone="Europe/Lisbon")
        known.devices[phone.key] = Device(screen="iphone-app", seen=clock(), fix=fix)
    with phone.asks(), pytest.raises(HeinzelError, match=r"measured it only roughly\. Switch on Precise Location"):
        places.name_here("home")
    clock.wait(minutes=1)
    phone.says()
    with phone.asks(), pytest.raises(HeinzelError, match="the place needs another name"):
        places.name_here("here")
    assert places.all() == []


def test_an_old_or_a_rough_fix_sets_nothing(places, phone, clock) -> None:
    clock.wait(minutes=31)
    with phone.asks(), pytest.raises(HeinzelError, match="hz doesn't know where your person is now"):
        places.set_here("home")
    phone.says(fix={"latitude": 38.72, "longitude": -9.14, "accuracy": 3000, "at": "2026-12-28T12:31:00Z"})
    with phone.asks(), pytest.raises(HeinzelError):
        places.set_here("home")
    assert places.all() == []


def test_a_town_is_as_wide_as_it_is_and_no_app_takes_a_centre_for_it(places, phone) -> None:
    made = places.set_town("parents", "Porto")
    assert (made.where, made.rough, made.km) == ("Porto, Portugal", True, 8)
    phone.syncs()
    [told] = phone.answer["places"]
    assert "asked" not in told
    assert places.standing(made.id).inside is False
    phone.goes(PORTO)
    with phone.asks():
        exact = places.set_here("parents")
    assert (exact.id, exact.rough, exact.km) == (made.id, False, 1)
    assert exact.point != made.point
    with pytest.raises(HeinzelError, match="looks it up nowhere else"):
        places.set_town("work", "Main Street 1")


def test_a_change_keeps_the_point_and_another_name_its_id(places, phone) -> None:
    made = home(places, phone)
    changed = places.change(made.id, name="Garden", km=3)
    assert (changed.id, changed.name, changed.km, changed.point) == (made.id, "Garden", 3, made.point)
    phone.syncs()
    assert {each["radius"] for each in phone.answer["circles"]} == {3000, 2700}
    home(places, phone, "Gym")
    with pytest.raises(HeinzelError, match="already"):
        places.change(made.id, name="gym")
    for km in (0.1, 101):
        with pytest.raises(HeinzelError):
            places.change(made.id, km=km)


def test_forgotten_is_kept_one_day_for_undo_and_then_gone_from_the_disk(places, phone, clock) -> None:
    made = home(places, phone)
    places.forget(made.id)
    assert places.all() == []
    clock.wait(hours=23)
    back = places.bring_back(made.id, name="home", km=1, point=made.point)
    assert (back.latitude, back.id) == (38.72, made.id)
    places.forget(made.id)
    clock.wait(hours=25)
    with pytest.raises(HeinzelError, match="for one day only"):
        places.bring_back(made.id, name="home", km=1, point=made.point)
    places.set_town("x", "Porto")
    assert "38.72" not in json.dumps([each["place"] for each in json.loads(kept(places))["before"]])


def kept(places) -> str:
    return places._file._path.read_text()


# The contract with the app --------------------------------------------------------------------------------------------


def test_lisbon_cascais_lisbon_with_every_crossing_once(places, phone, clock) -> None:
    made = home(places, phone)
    places.needs({made.id: [1.0]}, {made.id: ["Umbrella"]}, None)
    phone.syncs()
    assert phone.answer["watch"] is True
    clock.wait(minutes=30)
    phone.goes(CASCAIS)
    clock.wait(hours=2)
    phone.goes(LISBON)
    crossed = [each for each in places.crossed(made.id, NOW) if each.of == "place"]
    assert [(each.inside, each.at) for each in crossed] == [
        (False, NOW + timedelta(minutes=30)),
        (True, NOW + timedelta(minutes=150)),
    ]
    assert places.standing(made.id).since == NOW + timedelta(minutes=150)
    before = places.crossed(made.id, NOW)
    said = phone.body(crossings=[])
    assert places.told(phone.credential, json.dumps(said).encode())["taken"] == []
    assert places.crossed(made.id, NOW) == before
    assert not places.needs({made.id: [1.0]}, {}, clock() + timedelta(seconds=1))
    assert places.crossed(made.id, NOW) == []  # every rule has seen them


def test_the_same_crossing_twice_counts_once_and_an_older_point_or_moment_not_at_all(places, phone, clock) -> None:
    made = home(places, phone)
    places.needs({made.id: [1.0]}, {}, None)
    phone.syncs()
    clock.wait(minutes=30)
    phone.goes(CASCAIS, tells=False)
    waiting = phone.waits
    phone.says()
    many = len(places.crossed(made.id, NOW))
    assert many == 3  # both lines, and that they left
    answer = places.told(phone.credential, json.dumps(phone.body(crossings=waiting)).encode())
    assert sorted(answer["taken"]) == sorted(each["id"] for each in waiting)
    for wrong in ({"point": "another"}, {"at": "2026-12-28T12:10:00Z", "inside": True}, {"circle": "nobody"}):
        said = [each | {"id": f"new-{number}"} | wrong for number, each in enumerate(waiting)]
        assert len(places.told(phone.credential, json.dumps(phone.body(crossings=said)).encode())["taken"]) == 2
    assert len(places.crossed(made.id, NOW)) == many
    assert places.standing(made.id).inside is False


def test_a_crossing_told_days_later_counts_at_its_own_time_and_never_later_than_now(places, phone, clock) -> None:
    made = home(places, phone)
    places.needs({made.id: [1.0]}, {}, None)
    phone.syncs()
    clock.wait(minutes=30)
    phone.goes(CASCAIS, tells=False)
    phone.waits[0]["at"] = "2027-05-01T00:00:00Z"
    clock.wait(days=6)
    phone.says()
    times = {each.at for each in places.crossed(made.id, NOW)}
    assert times == {NOW + timedelta(minutes=30), clock()}
    clock.wait(days=8)
    assert places.crossed(made.id, NOW) == []


def test_a_state_without_a_crossing_counts_and_is_no_arrival(places, phone, clock) -> None:
    made = home(places, phone)
    clock.wait(hours=1)
    before = places.standing(made.id)
    phone.at = CASCAIS
    phone.syncs()
    phone.syncs()
    now = places.standing(made.id)
    assert (now.inside, now.since) == (False, None)
    assert now.anew != before.anew
    assert places.crossed(made.id, NOW) == []


def test_all_places_go_out_whole_with_the_nearest_circles_of_rules_first(places, phone) -> None:
    ids = [places.set_town(f"place {number}", "Porto").id for number in range(49)]
    near = home(places, phone)
    places.needs({each: [8.0, 30.0] for each in [*ids, near.id]}, {}, None)
    answer = phone.syncs()
    assert len(answer["places"]) == 50
    assert len(answer["circles"]) == 100
    assert not any(each.get("look") for each in answer["circles"])
    assert answer["circles"][0]["place"] == near.id
    assert "38.72" not in json.dumps(answer["circles"])
    assert "place 1" not in json.dumps(answer)  # a name never goes out
    with pytest.raises(HeinzelError, match="50 places"):
        places.set_town("one more", "Porto")


@pytest.mark.parametrize(
    "wrong", [b"", b"[]", b'{"v":2}', b'{"v":1,"own":"short","screen":"iphone-app","may":"always"}']
)
def test_a_body_that_says_something_else(places, wrong: bytes) -> None:
    assert places.told("device:d", wrong) is None


def test_an_iphone_never_comes_without_its_pairing_and_unknown_fields_are_let_be(places, phone) -> None:
    assert places.told("session", json.dumps(phone.body()).encode()) is None
    assert places.told(phone.credential, json.dumps(phone.body(tomorrow={"x": 1})).encode()) is not None


def test_a_pairing_that_ended_and_a_switch_that_is_off_leave_nothing(places, phone) -> None:
    home(places, phone)
    assert told_by(places) == "an iPhone"
    places.unpaired("device:another")
    assert told_by(places) == "an iPhone"
    places.unpaired(phone.credential)
    assert told_by(places) == ""
    phone.syncs()
    with places._devices.switch() as switches:
        switches.know[phone.key] = False
    places.tidy()
    assert json.loads(kept(places))["tellers"] == {}
    assert phone.says() == {"v": 1, "revision": 0, "watch": False, "taken": [], "places": [], "circles": []}
    assert json.loads(kept(places))["tellers"] == {}


# More than one device -------------------------------------------------------------------------------------------------


def test_a_macbook_carried_to_work_with_its_lid_closed_on_the_way(places, clock) -> None:
    book = App(places, "book", "mac-app", portable=True)
    book.says()
    made = home(places, book)
    places.needs({made.id: [1.0]}, {}, None)
    book.syncs()
    clock.wait(hours=5)
    assert places.standing(made.id).inside is True
    assert places.whereabouts().told == NOW
    book.touched = clock()
    book.goes(CASCAIS, late=True)
    assert places.standing(made.id).inside is False
    assert [each.late for each in places.crossed(made.id, NOW) if each.of == "place"] == [True]


def test_a_mini_at_home_says_nothing_while_the_iphone_is_out(places, phone, clock) -> None:
    made = home(places, phone)
    mini = App(places, "mini", "mac-app")
    mini.syncs()
    places.needs({made.id: [1.0]}, {}, None)
    phone.syncs()
    clock.wait(hours=1)
    phone.goes(CASCAIS)
    mini.sides = dict.fromkeys(mini.sides, False)
    mini.touched = clock()  # somebody else sits at it
    mini.goes(LISBON)
    mini.syncs()
    assert places.standing(made.id).inside is False
    assert [each.inside for each in places.crossed(made.id, NOW) if each.of == "place"] == [False]
    assert mini.answer["watch"] is True


def test_the_macbook_takes_over_from_a_silent_iphone_and_gives_back(places, phone, clock) -> None:
    made = home(places, phone)
    book = App(places, "book", "mac-app", at=CASCAIS, portable=True)
    book.syncs()
    assert places.standing(made.id).inside is True
    clock.wait(hours=13)
    book.touched = clock()
    book.syncs()
    now = places.standing(made.id)
    assert (told_by(places), now.inside) == ("a Mac", False)
    phone.syncs()
    assert (told_by(places), places.standing(made.id).inside) == ("an iPhone", True)


def test_a_second_iphone_watches_nothing_while_the_first_one_tells(places, phone) -> None:
    home(places, phone)
    other = App(places, "other")
    assert other.syncs()["watch"] is False
    assert len(other.answer["places"]) == 1


def test_seven_days_of_silence_are_not_known_and_say_what_to_press(places, phone, clock) -> None:
    made = home(places, phone)
    places.needs({made.id: [1.0]}, {}, None)
    phone.syncs()
    assert places.needs({made.id: [1.0]}, {}, None) is False
    clock.wait(hours=13)
    assert places.needs({made.id: [1.0]}, {}, None) is True  # the iPhone is asked, once
    assert places.needs({made.id: [1.0]}, {}, None) is False
    clock.wait(days=7)
    stands = places.standing(made.id)
    assert stands.inside is None
    assert "open its Heinzel app once" in stands.why
    assert "open its Heinzel app once" in places.view().missing
    phone.syncs()
    assert places.standing(made.id).inside is True


def test_the_devices_are_woken_once_when_other_circles_are_needed(places, phone) -> None:
    made = home(places, phone)
    assert places.needs({made.id: [1.0]}, {}, None) is True
    assert places.needs({made.id: [1.0]}, {}, None) is False
    phone.syncs()
    assert places.needs({made.id: [1.0, 5.0]}, {}, None) is True
    phone.syncs()
    assert places.needs({}, {}, None) is False
    phone.syncs()
    assert all(each.get("look") for each in phone.answer["circles"])


# What is said without a line, and to whom -----------------------------------------------------------------------------


def test_rounded_points_say_only_what_they_can(places, phone) -> None:
    made = home(places, phone)
    phone.says(fix={"latitude": 38.73, "longitude": -9.14, "accuracy": 20, "at": "2026-12-28T12:00:00Z"})
    assert places.standing(made.id, 5).inside is True
    assert places.standing(made.id, 100).inside is True
    unknown = places.standing(made.id, 2.0)
    assert (unknown.inside, "about 1 km" in unknown.why) in {(None, True), (True, False)}


def test_a_browser_alone_knows_far_away_and_asks_for_the_app(places, clock) -> None:
    fix = Measured(latitude=38.72, longitude=-9.14, accuracy=50, at=NOW)
    with places._devices.change(NOW) as known:
        known.devices["page"] = Device(
            credential="x", screen="browser", fix=fix, zone="Europe/Lisbon", used=NOW, seen=NOW
        )
    with asking(Asker("page", screen="browser", zone="Europe/Lisbon")):
        made = places.set_here("home")
    far = places.set_town("parents", "Porto")
    with places._devices.switch() as switches:
        switches.jobs["page"] = True
    assert places.standing(far.id).inside is False
    clock.wait(hours=1)
    assert places.standing(made.id).inside is None
    assert "a browser can't tell it" in places.view().missing


def test_nobody_else_hears_a_name_or_how_far(places, phone) -> None:
    made = home(places, phone)
    with asking(Asker("", outside=True)):
        assert places.all() == []
        assert places.standing(made.id).inside is None
        assert places.whereabouts().at == []
        assert places.crossed(made.id, NOW) == []
        for refused in (places.view, lambda: places.set_town("x", "Porto"), lambda: places.forget(made.id)):
            with pytest.raises(HeinzelError):
                refused()
    assert len(places.all()) == 1


def test_switched_off_nothing_counts_and_the_places_stay(places, phone) -> None:
    made = home(places, phone)
    places.switched_on = lambda: False
    assert "switched off" in places.standing(made.id).why
    view = places.view()
    assert (view.on, len(view.places), view.missing) == (False, 1, "")


def test_the_file_is_for_nobody_else_and_a_damaged_one_is_kept_as_a_copy(places, phone) -> None:
    home(places, phone)
    path = places._file._path
    assert path.stat().st_mode & 0o777 == 0o600
    path.write_text("{")
    assert places.all() == []
    assert list(path.parent.glob("places.json.damaged-*"))


def test_the_view_names_the_tasks_and_the_device(places, phone) -> None:
    made = home(places, phone)
    places.needs({made.id: [1.0]}, {made.id: ["Umbrella"]}, None)
    phone.syncs()
    with phone.asks():
        view = places.view()
    [one] = view.places
    assert (one.near, one.tasks, one.where, view.wished, view.watched) == (True, ["Umbrella"], "Lisbon, Portugal", 2, 2)
    assert (view.tells.name, view.tells.this, view.missing) == ("an iPhone", True, "")
    phone.says(cannot=[phone.answer["circles"][0]["id"]])
    assert places.view().watched == 1
    with pytest.raises(HeinzelError, match="Umbrella"):
        places.forget_unless_needed(places.the_id("Home"), sure=False)
    places.forget_unless_needed(made.id, sure=True)
    assert places.all() == []


def test_the_view_says_since_when_and_which_device_keeps_the_middle_and_undo_brings_it_back(places, phone, clock):
    made = home(places, phone)
    phone.says(places=[{"id": made.id, "point": made.point, "centre": "exact"}])
    town = places.set_town("parents", "Porto")
    [one, other] = places.view().places
    assert (one.known, one.held, other.held, other.rough) == (NOW, ["an iPhone"], [], True)
    clock.wait(hours=3)
    places.change(made.id, km=3)
    places.forget(made.id)
    assert [each.name for each in places.view().places] == ["parents"]
    places.bring_back(one.id, name=one.name, km=one.km, point=one.point)
    back = next(each for each in places.view().places if each.id == made.id)
    assert (back.name, back.km, back.known, back.held) == ("home", 1, NOW, ["an iPhone"])
    assert "38.7" not in places.view().model_dump_json()
    assert town.id in {each.id for each in places.view().places}


def test_a_guest_stays_one_after_the_cache_was_cleaned(places, phone, tmp_path) -> None:
    home(places, phone)
    friend = App(places, "friend")
    said = PlaceService(Config.empty(), Settings(cache_dir=tmp_path / "cache", state_dir=tmp_path / "state"))
    said.clock = places.clock
    asker = Asker(friend.key, screen="iphone-app", zone="Europe/Lisbon")
    said.tell(asker, friend.credential, "given", None, guest=True)
    (tmp_path / "cache" / "place" / "now.json").unlink()
    assert friend.says()["places"] == []
    said.tell(asker, friend.credential, "given", None)
    assert len(friend.says()["places"]) == 1

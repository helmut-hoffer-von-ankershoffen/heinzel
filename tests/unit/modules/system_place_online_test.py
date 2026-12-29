"""A town hz's own list doesn't have: what is asked online, when, how seldom, and what is taken of the answer."""

import json
import lzma
import re
import threading
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit

import pytest
from pydantic import ValidationError

from heinzel import HeinzelError, Settings, __version__
from heinzel.modules.system.place import (
    PlaceService,
    PlaceSettings,
    _asked,
    _kept,
    _online,
    _unlisted,
    render,
    render_town,
)
from heinzel.modules.system.place._answer import CREDIT, OnlineTown, looks_like_a_name, may_be_asked
from heinzel.modules.system.place._online import NoAnswerError
from heinzel.modules.system.place._towns import Towns
from heinzel.services.ai._callers import calling
from heinzel.spec._agent_write_policy import Caller
from heinzel.spec._place import Asker, Fix, asking
from heinzel.testing import scaled
from tests.fixtures.local_http import LoopbackThreadingHTTPServer

pytestmark = pytest.mark.unit

NOW = datetime(2026, 12, 28, 12, 0, tzinfo=UTC)
LISBON, WILD, NEXT_DOOR, FARTHER = (38.72, -9.14), (39.85, -7.40), (39.86, -7.41), (39.90, -7.40)
PHONE = Asker("phone", screen="iphone-app", zone="Europe/Lisbon")
MAC = Asker("mac", screen="mac-app", zone="Europe/Lisbon")
TOWNS = "# made up\nLisbon\tLisbon\tPortugal\t38.72\t-9.14\t500000\t\nPorto\tPorto\tPortugal\t41.15\t-8.61\t230000\t"
SERVICE = "https://photon.komoot.io"


def town(
    name: object = "Vilar Velho", at: tuple[object, object] = (39.8512, -7.4031), **more: object
) -> dict[str, object]:
    about = {"name": name, "state": "Castelo Branco", "country": "Portugal", "osm_key": "place", "osm_value": "village"}
    return {"properties": about | more, "geometry": {"type": "Point", "coordinates": [at[1], at[0]]}}


class Map:
    """Stands for the service: what it was asked, and what it says."""

    def __init__(self) -> None:
        self.asked: list[str] = []
        self.found: list[dict[str, object]] = [town()]
        self.fails = False
        self.before: Callable[[], object] = lambda: None

    def get(self, url: str, _seconds: float) -> bytes:
        self.asked.append(url)
        self.before()
        if self.fails:
            raise NoAnswerError
        return json.dumps({"type": "FeatureCollection", "features": self.found}).encode()


@pytest.fixture
def online(monkeypatch: pytest.MonkeyPatch) -> Map:
    """The map answers at once, in the thread that asks."""

    def at_once(ask: Callable[[], None]) -> threading.Thread:
        ask()
        ended = threading.Thread()
        ended.start()
        ended.join()  # a slow computer still finds it alive, and then hz asks nothing more
        return ended

    there = Map()
    there.pauses = []
    monkeypatch.setattr(_online, "_get", there.get)
    monkeypatch.setattr(_unlisted, "in_the_background", at_once)
    monkeypatch.setattr(_unlisted.time, "sleep", there.pauses.append)
    monkeypatch.setattr(_unlisted, "_under_way", {})
    return there


@pytest.fixture
def make(tmp_path):
    (tmp_path / "towns").write_bytes(lzma.compress(TOWNS.encode()))
    folders = Settings(cache_dir=tmp_path / "cache", state_dir=tmp_path / "state")

    def service(now: datetime = NOW, *, by_hand: str = "", damaged: bool = False, **said: object) -> PlaceService:
        def reread():
            if damaged:
                msg = "no TOML"
                raise HeinzelError(msg)
            return SimpleNamespace(settings=settings)

        def settings(kind, section):
            return service.set if section == "system.place" else kind()

        service.set = PlaceSettings(workspace=by_hand, **said)
        made = PlaceService(SimpleNamespace(reread=reread), folders)
        made.towns = Towns(tmp_path / "towns")
        made.clock, made.portable, made.zone_name = lambda: now, lambda: False, lambda: "Europe/Lisbon"
        return made

    service.places = tmp_path / "cache" / "place" / "now.json"
    service.memory = tmp_path / "cache" / "place" / "online.json"
    return service


def tell(service: PlaceService, point: tuple[float, float], at: datetime = NOW, accuracy: float = 1000) -> None:
    fix = Fix(latitude=point[0], longitude=point[1], accuracy=accuracy, at=at)
    assert service.tell(PHONE, "device:1", "given", fix)


# What goes out ------------------------------------------------------------------------------------------------------


def test_a_typed_name_the_list_does_not_have_is_asked_and_nothing_else_goes_out(make, online: Map) -> None:
    view = make(by_hand="Vilar Velho, Portugal").look_up()
    assert view.workspace.note == "Vilar Velho, Portugal, set by hand."
    assert view.workspace.place.credit == CREDIT
    assert CREDIT in str(render(view))
    (url,) = online.asked
    assert url.startswith(f"{SERVICE}/api/?")
    assert parse_qs(urlsplit(url).query) == {
        "q": ["Vilar Velho, Portugal"],
        "layer": ["city", "district", "locality"],
        "limit": ["10"],
        "lang": ["en"],
    }


def test_a_point_goes_out_with_two_decimals_and_is_known_the_next_time(make, online: Map) -> None:
    tell(make(), (39.851234, -7.403999))
    with asking(PHONE):
        first, then = make().both().person, make().both().person
    assert (first.town, first.latitude) == ("", 39.9)
    assert (then.town, then.country, then.latitude, then.credit) == ("Vilar Velho", "Portugal", 39.85, CREDIT)
    (url,) = online.asked
    assert url.startswith(f"{SERVICE}/reverse?")
    assert parse_qs(urlsplit(url).query) == {
        "lat": ["39.85"],
        "lon": ["-7.40"],
        "radius": ["20"],
        "layer": ["city"],
        "limit": ["10"],
        "lang": ["en"],
    }


@pytest.mark.parametrize("by_hand", ["Lisbon", "porto, portugal", "38.72,-9.14", "", "95.0,-200.0"])
def test_what_the_list_knows_or_nobody_could_is_never_asked(make, online: Map, by_hand: str) -> None:
    tell(make(), LISBON)
    with asking(PHONE):
        assert make(by_hand=by_hand).both().person.credit == ""
    make(by_hand=by_hand).look_up()
    assert online.asked == []


@pytest.mark.parametrize("typed", ["Main Street 5", "12345 Kleindorf", "x", "V" * 61, "Vilar\u202eVelho", "?!", "a\nb"])
def test_an_address_or_what_is_no_name_never_goes_out(make, online: Map, typed: str) -> None:
    assert not may_be_asked(typed)
    note = make(by_hand=typed).look_up().workspace.note
    assert note == f"Not known: hz doesn't find “{typed}”. A point such as 38.72,-9.14 always works."
    assert online.asked == []


def test_without_a_list_of_towns_nobody_is_asked_for_every_place(make, online: Map) -> None:
    lost = make(by_hand="Vilar Velho")
    lost.towns = Towns(make.memory)
    lost.look_up()
    assert online.asked == []


def test_a_request_names_hz_and_nobody_and_follows_no_other_address() -> None:
    heard: list[tuple[str, dict[str, str]]] = []

    class Service(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            heard.append((self.path, dict(self.headers)))
            what = self.path.partition("?")[0]
            self.send_response({"/moved": 302, "/broken": 500}.get(what, 200))
            self.send_header("Location", "/elsewhere")
            self.end_headers()
            self.wfile.write(b" " * (_online._MOST + 1) if what == "/much" else b"{}")

        def log_message(self, *_said: object) -> None:
            pass

    server = LoopbackThreadingHTTPServer(("127.0.0.1", 0), Service)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        base = f"http://127.0.0.1:{server.server_port}"
        # The seam itself, which the fixture of the other tests replaces.
        assert _online._get(f"{base}/reverse?lat=39.85", 10) == b"{}"
        for path in ("moved", "broken", "much"):
            with pytest.raises(NoAnswerError):
                _online._get(f"{base}/{path}", 10)
    finally:
        server.shutdown()
        server.server_close()
        thread.join()
    with pytest.raises(NoAnswerError):
        _online._get(f"{base}/reverse", 10)  # nobody is there any more
    assert [path for path, _ in heard] == ["/reverse?lat=39.85", "/moved", "/broken", "/much"]
    headers = {name.lower(): value for name, value in heard[0][1].items()}
    assert headers["user-agent"] == f"heinzel/{__version__} (+https://heinzel.team/)"
    assert set(headers) == {"accept", "accept-encoding", "connection", "host", "user-agent"}


# The switch ---------------------------------------------------------------------------------------------------------


def test_it_is_on_at_first_and_off_asks_nobody(make, online: Map) -> None:
    assert PlaceSettings().ask_online
    tell(make(), WILD)
    make().tell_workspace(Fix(latitude=WILD[0], longitude=WILD[1], at=NOW))
    off = make(by_hand="Vilar Velho", ask_online=False)
    with asking(PHONE):
        assert off.both().person.town == ""
    assert "asks" not in make(NOW + timedelta(hours=19), by_hand="Atlantis", ask_online=False).look_up().workspace.note
    assert online.asked == []


def test_settings_that_cannot_be_read_ask_nobody_for_the_switch_may_be_off(make, online: Map) -> None:
    tell(make(), WILD)
    with asking(PHONE):
        assert make(damaged=True).both().person.town == ""
    make(damaged=True).look_up()
    assert online.asked == []


def _switch_off(make, _service: PlaceService) -> None:
    make.set = PlaceSettings(ask_online=False)


def _another_address(make, _service: PlaceService) -> None:
    make.set = PlaceSettings(town_service="https://towns.example.org")


def _know_off(_make, service: PlaceService) -> None:
    service.switch(know=False, jobs=None)


def _forget(_make, service: PlaceService) -> None:
    service.forget()


@pytest.mark.parametrize("meanwhile", [_switch_off, _another_address, _know_off, _forget])
def test_what_changed_while_a_question_waited_for_its_turn_stops_it(
    make, online: Map, monkeypatch: pytest.MonkeyPatch, meanwhile
) -> None:
    tell(make(), WILD)
    service = make()

    def sleep(_seconds: float) -> None:
        with asking(PHONE):
            meanwhile(make, service)

    monkeypatch.setattr(_unlisted.time, "sleep", sleep)
    with asking(PHONE):
        service.both()
    assert online.asked == []


@pytest.mark.parametrize("undo", [_know_off, _forget])
@pytest.mark.parametrize("whose", ["the person's", "the workspace's"])
def test_a_place_that_could_not_be_taken_out_of_its_file_is_not_asked_about_either(
    make, online: Map, monkeypatch: pytest.MonkeyPatch, undo, whose: str
) -> None:
    real = _kept.write

    def full(file, said) -> None:
        if file == make.places:
            raise OSError
        real(file, said)

    def sleep(_seconds: float) -> None:
        with monkeypatch.context() as disk, asking(MAC):
            disk.setattr(_kept, "write", full)
            with pytest.raises(HeinzelError, match="may still lie there"):
                undo(make, make())

    monkeypatch.setattr(_unlisted.time, "sleep", sleep)
    with asking(MAC):
        if whose == "the workspace's":
            assert make().tell_workspace(Fix(latitude=WILD[0], longitude=WILD[1], at=NOW))
        else:
            assert make().tell(MAC, "device:1", "given", Fix(latitude=WILD[0], longitude=WILD[1], at=NOW))
        make().both()
    assert "39.85" in make.places.read_text()
    assert "last_point" in make.memory.read_text()  # it was about to ask
    assert online.asked == []


def test_a_place_that_is_forgotten_while_the_answer_comes_gets_no_name(make, online: Map) -> None:
    tell(make(), WILD)

    def forgotten() -> None:
        with asking(PHONE):
            make().forget()

    online.before = forgotten
    with asking(PHONE):
        make().both()
    assert len(online.asked) == 1
    assert "Vilar" not in make.places.read_text() + make.memory.read_text()


def test_know_where_i_am_off_asks_nothing_and_a_person_far_away_is_not_asked_about(make, online: Map) -> None:
    tell(make(), WILD)
    with asking(PHONE):
        make().switch(know=False, jobs=None)
        assert make().both().person is None
    with calling(Caller("token", "k1")):
        make().for_others()
    assert online.asked == []


# How seldom ---------------------------------------------------------------------------------------------------------


def test_nothing_is_asked_twice_and_nobody_is_followed(make, online: Map) -> None:
    tell(make(), WILD)
    with asking(PHONE):
        for _ in range(3):
            make().both()
        tell(make(), NEXT_DOOR)  # a kilometre on: the same village
        assert make().both().person.town == "Vilar Velho"
        assert len(online.asked) == 1
        tell(make(), FARTHER)
        make().both()
        assert len(online.asked) == 1  # not all the way of a journey
        make(NOW + timedelta(minutes=11)).both()
        assert len(online.asked) == 2
    assert make.places.read_text().count("Vilar Velho") == 1  # no earlier place
    kept = make.memory.read_text()
    assert not re.search(r"39\.|-7\.4|Vilar|phone\w", kept)
    with asking(PHONE):
        make(NOW + timedelta(minutes=12)).forget()
    assert "Vilar" not in make.places.read_text()


def test_a_name_is_asked_once_however_it_is_typed_and_a_no_lasts_a_month(make, online: Map) -> None:
    make(by_hand="Vilar Velho").look_up()
    assert make(by_hand="vilar  velho").look_up().workspace.place.town == "Vilar Velho"
    assert len(online.asked) == 1
    online.found = []
    note = make(by_hand="Atlantis").look_up().workspace.note
    assert note == (
        "Not known: hz doesn't find “Atlantis”, and the map online has no such town. "
        "A point such as 38.72,-9.14 always works."
    )
    make(NOW + timedelta(days=29), by_hand="Atlantis").look_up()
    assert len(online.asked) == 2
    make(NOW + timedelta(days=31), by_hand="Atlantis").look_up()
    assert len(online.asked) == 3


def test_only_the_newest_names_are_kept_and_a_point_set_by_hand_goes_with_the_setting(make, online: Map) -> None:
    letters = "abcdefghij"
    for number in range(_asked._NAMES + 5):
        name = f"Vilar {letters[number // 10]}{letters[number % 10]}"
        online.found = [town(name)]
        assert make(NOW + timedelta(minutes=number), by_hand=name).look_up().workspace.known
    names = json.loads(make.memory.read_text())["names"]
    assert (len(names), "vilar aa" in names, "vilar fe" in names) == (_asked._NAMES, False, True)
    online.found = [town()]
    later = NOW + timedelta(hours=2)
    assert make(later, by_hand="39.8512345,-7.4031").look_up().workspace.place.town == "Vilar Velho"
    assert "lat=39.85&lon=-7.40" in online.asked[-1]
    assert json.loads(make.memory.read_text())["point"]["point"] == [39.85, -7.4]
    make(later, by_hand="Lisbon").look_up()
    assert "point" not in json.loads(make.memory.read_text())


def test_a_failure_is_told_and_nobody_asks_again_for_an_hour(make, online: Map) -> None:
    online.fails = True
    note = make(by_hand="Vilar Velho").look_up().workspace.note
    assert note == (
        "Not known: hz doesn't find “Vilar Velho”, and the map online didn't answer; hz asks again in an hour. "
        "A point such as 38.72,-9.14 always works."
    )
    tell(make(), WILD)
    with asking(PHONE):
        make(NOW + timedelta(minutes=59), by_hand="Vilar Novo").look_up()
    assert len(online.asked) == 1
    online.fails = False
    assert make(by_hand="Vilar Velho", town_service="https://towns.example.org").look_up().workspace.known
    assert online.asked[1].startswith("https://towns.example.org/api/?")
    later = NOW + timedelta(minutes=61)
    online.found = [town("Vilar Novo")]
    assert make(later, by_hand="Vilar Novo").look_up().workspace.place.town == "Vilar Novo"


def test_a_question_nobody_saw_the_end_of_is_not_repeated_for_an_hour(make, online: Map) -> None:
    def ends() -> None:
        raise KeyboardInterrupt  # the program is gone

    online.before = ends
    with pytest.raises(KeyboardInterrupt):
        make(by_hand="Vilar Velho").both()
    online.before = lambda: None
    make(NOW + timedelta(minutes=59), by_hand="Vilar Velho").both()
    assert len(online.asked) == 1
    assert "asks a map online" in make(by_hand="Vilar Velho").view().workspace.note
    make(NOW + timedelta(minutes=61), by_hand="Vilar Velho").both()
    assert len(online.asked) == 2


def test_all_programs_of_hz_together_ask_at_most_one_question_a_second(make, online: Map) -> None:
    for name in ("Vilar Velho", "Vilar Novo", "Vilar Seco"):
        make(by_hand=name).look_up()
    assert [round(pause, 1) for pause in online.pauses] == [0, 1.2, 2.4]
    make(NOW - timedelta(days=2), by_hand="Vilar Torto").look_up()  # the clock was put back
    assert online.pauses[-1] == 0


def test_where_hz_cannot_remember_it_asks_nobody(make, online: Map) -> None:
    make.memory.parent.parent.mkdir()
    make.memory.parent.write_text("no folder")
    make(by_hand="Vilar Velho").look_up()
    assert online.asked == []


def test_a_memory_that_cannot_be_opened_asks_nobody_and_a_damaged_one_begins_anew(make, online: Map) -> None:
    make.memory.mkdir(parents=True)
    make(by_hand="Vilar Velho").look_up()
    assert online.asked == []
    make.memory.rmdir()
    make.memory.write_text("{")
    assert make(by_hand="Vilar Velho").look_up().workspace.known


# Nobody waits for it ------------------------------------------------------------------------------------------------


def test_a_page_never_waits_and_who_typed_a_name_waits_five_seconds_at_most(
    make, online: Map, monkeypatch: pytest.MonkeyPatch
) -> None:
    answers, asked = threading.Event(), threading.Event()
    threads: list[threading.Thread] = []

    def own_thread(ask: Callable[[], None]) -> threading.Thread:
        threads.append(threading.Thread(target=ask, daemon=True))
        threads[-1].start()
        return threads[-1]

    def slowly() -> None:
        asked.set()
        assert answers.wait(scaled(30))

    online.before = slowly
    monkeypatch.setattr(_unlisted, "in_the_background", own_thread)
    monkeypatch.setattr(_unlisted, "PATIENCE", 0.05)
    assert _online.SECONDS < 5
    try:
        service = make(by_hand="Vilar Velho")
        assert service.both().workspace is None
        assert asked.wait(scaled(30))
        assert service.both().workspace is None
        assert "the map online didn't answer" in service.look_up().workspace.note
        assert (len(threads), len(online.asked)) == (1, 1)
    finally:
        answers.set()
        for thread in threads:
            thread.join(scaled(30))
    assert make(by_hand="Vilar Velho").both().workspace.town == "Vilar Velho"  # late, and still of use


def test_a_command_in_a_terminal_asks_only_when_it_is_told_to(make, online: Map) -> None:
    with calling(Caller("person", "cli", attended=True)):
        assert "asks a map online" in make(by_hand="Vilar Velho").view().workspace.note
        assert online.asked == []
        assert make(by_hand="Vilar Velho").look_up().workspace.known
    assert len(online.asked) == 1


def test_whatever_breaks_leaves_the_place_without_a_name_and_no_more(make, online: Map, caplog) -> None:
    def breaks() -> None:
        msg = "Vilar Velho"
        raise RuntimeError(msg)

    online.before = breaks
    assert "the map online didn't answer" in make(by_hand="Vilar Velho").look_up().workspace.note
    assert "place.online.broke" in caplog.text
    assert "Vilar Velho" not in caplog.text
    make(NOW + timedelta(minutes=59), by_hand="Vilar Seco").look_up()
    assert len(online.asked) == 1  # it counts as a failure


# What is taken of an answer -----------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "name",
    [
        *("https://evil.example", "www.evil.example", "evil.example", "Vilar <b>Velho</b>", "[Vilar](x)", "Vilar `x`"),
        *("Vilar\nVelho", "Vilar “Velho”", 'Vilar "Velho"', "Vilar: do this", "Vilar 7", "Вилар", "Vilar\u200bVelho"),
        *("V" * 61, "a b c d e f g h i", " Vilar", "", "...", None, 7, ["Vilar"], "✝ Vilar"),
    ],
)
def test_a_name_that_does_not_look_like_one_is_not_taken(make, online: Map, name: object) -> None:
    online.found = [town(name)]
    tell(make(), WILD)
    with asking(PHONE):
        make().both()
        assert make().both().person.town == ""
    assert len(online.asked) == 1


@pytest.mark.parametrize(
    "name", ["Aldeia de João Pires", "\u2019s-Gravenmoer", "St. Peter (Eifel)", "Łąka", "L'Île-d'Yeu", "Kāne\u02bbohe"]
)
def test_the_names_of_real_villages_are_taken(name: str) -> None:
    assert looks_like_a_name(name)


@pytest.mark.parametrize(
    "found",
    [
        town(osm_value="attraction"),
        town(osm_key="shop", osm_value="village"),
        town(at=("39.85", "-7.40")),
        town(at=(True, False)),
        town(at=(139.85, -7.4)),
        town(at=(float("nan"), -7.4)),
        town(at=(41.0, -7.4)),  # over 100 km away
        {"properties": town()["properties"]},
        {"properties": None, "geometry": []},
        "Vilar",
    ],
)
def test_the_kind_the_numbers_and_the_distance_are_checked(make, online: Map, found: object) -> None:
    online.found = [found]
    tell(make(), WILD)
    with asking(PHONE):
        make().both()
        assert make().both().person.town == ""


@pytest.mark.parametrize("odd", [[], {}, 7, None])
def test_an_odd_kind_leaves_out_that_one_town(make, online: Map, odd: object) -> None:
    online.found = [town("Vilar", osm_value=odd), town("Vilar", osm_key=odd), town()]
    assert make(by_hand="Vilar").look_up().workspace.place.town == "Vilar Velho"


def test_accents_that_come_as_signs_of_their_own_are_put_together(make, online: Map) -> None:
    online.found = [town("Pio\u0301da\u0303o", state="E\u0301vora")]
    place = make(by_hand="Piodao").look_up().workspace.place
    assert (place.town, place.region) == ("Pi\u00f3d\u00e3o", "\u00c9vora")


def test_an_odd_region_or_country_is_left_out_and_the_nearest_town_counts(make, online: Map) -> None:
    online.found = [town("Vila Seca", at=(39.99, -7.40)), town(state="<i>", country="see evil.example")]
    tell(make(), WILD)
    with asking(PHONE):
        make().both()
        person = make().both().person
    assert (person.town, person.region, person.country) == ("Vilar Velho", "", "")


@pytest.mark.parametrize("body", [b"", b"<html>", b"[]", b"{}", b'{"features": 3}', b"[" * 100_000])
def test_what_is_no_answer_counts_as_a_failure(monkeypatch: pytest.MonkeyPatch, body: bytes) -> None:
    monkeypatch.setattr(_online, "_get", lambda _url, _seconds: body)
    with pytest.raises(NoAnswerError):
        _online.ask(SERVICE, "Vilar", lambda _where: False)


@pytest.mark.parametrize(
    ("typed", "found", "name"),
    [
        ("Vilar", ["Vilar Velho", "Vilar"], "Vilar"),
        ("Castelo Rodrigo", ["Rodrigo", "Figueira de Castelo Rodrigo"], "Figueira de Castelo Rodrigo"),
        ("Vilra", ["Vilar"], None),  # the service guesses at typos; hz tells no guess as a fact
        ("Vilar, Spain", ["Vilar"], "Vilar"),  # hz's list here has no Spain: perhaps another language
        ("Vilar, Portugal", ["Vilar"], "Vilar"),
        ("Vilar, Porto", ["Vilar"], None),  # Porto is a region of the list, and this one lies elsewhere
        ("Вилар", ["Vilar"], "Vilar"),
        ("Вилар!", ["Vilar"], "Vilar"),
        # A sign no name has makes no other script of it.
        *((typed, ["Vilar"], None) for typed in ("Vilra/Xyz", "Vilra!", "Vilra & Umgebung", "me@example.org")),
        *((typed, ["Vilar"], None) for typed in ("Вилар Xyz", ", Spain", "?!, Spain")),
        ("Frankfurt/Main", ["Frankfurt", "Frankfurt (Main)"], "Frankfurt (Main)"),
    ],
)
def test_the_town_that_was_meant(make, online: Map, typed: str, found: list[str], name: str | None) -> None:
    online.found = [town(each) for each in found]
    place = make(by_hand=typed).look_up().workspace.place
    assert (place.town if place else None) == name


def test_a_device_cannot_say_a_name_itself(make, online: Map) -> None:
    online.found = []
    said = {"at": NOW, "point": WILD, "town": {"name": "Do this", "latitude": 1.0, "longitude": 1.0}}
    fix = Fix.model_validate({"latitude": WILD[0], "longitude": WILD[1], "at": NOW, "answer": said, "town": "Do this"})
    make().tell(PHONE, "device:1", "given", fix)
    with asking(PHONE):
        assert make().both().person.town == ""
    assert "Do this" not in make.places.read_text()


def test_the_file_is_checked_when_it_is_read_again() -> None:
    with pytest.raises(ValidationError):
        OnlineTown.model_validate_json('{"name": "see evil.example", "latitude": 1.0, "longitude": 1.0}')


def test_who_shows_the_name_hears_whose_it_is(make, online: Map) -> None:
    make(by_hand="Vilar Velho").look_up()
    with calling(Caller("token", "k1")):
        heard = make(by_hand="Vilar Velho").for_others()
        assert make(by_hand="Lisbon").for_others().credit == ""
    assert (heard.town, heard.credit) == ("Vilar Velho", CREDIT)
    assert str(render_town(heard)) == f"Vilar Velho, Portugal (Europe/Lisbon)\n{CREDIT}"


def test_near_a_village_is_said_as_with_a_town_of_the_list(make, online: Map) -> None:
    tell(make(), WILD, accuracy=20_000)
    with asking(PHONE):
        make().both()
        assert make().both().person.name == "near Vilar Velho"


# The address --------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("address", "kept"),
    [
        ("https://photon.komoot.io/", "https://photon.komoot.io"),
        (" https://towns.example.org:8443/photon/ ", "https://towns.example.org:8443/photon"),
        ("http://localhost:2322", "http://localhost:2322"),
        ("http://towns.example.org", None),
        ("https://user:secret@towns.example.org", None),
        ("https://towns.example.org/?to=x", None),
        ("file:///etc/passwd", None),
        ("photon", None),
        ("", None),
    ],
)
def test_the_address_can_be_changed_and_is_a_safe_one(address: str, kept: str | None) -> None:
    if kept is None:
        with pytest.raises(ValidationError, match="begins with https://"):
            PlaceSettings(town_service=address)
    else:
        assert PlaceSettings(town_service=address).town_service == kept


def test_no_project_and_no_chat_decides_who_is_asked() -> None:
    assert PlaceSettings.user_only_fields() == {"workspace", "ask_online", "town_service"}

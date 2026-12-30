"""Tasks on a trigger at the places a person named, with a made-up phone and the real list of places (ADR 0264)."""

import json
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from heinzel import CallIdentity, WeatherAt
from heinzel.modules.heinzel import _job_operations
from heinzel.modules.heinzel._coming import coming_days
from heinzel.modules.heinzel._data_rights import TurnDataRights
from heinzel.modules.heinzel._job_models import HeinzelJob, JobWhen
from heinzel.modules.heinzel._job_operations import jobs_view
from heinzel.modules.heinzel._rule_memory import Memory
from heinzel.modules.heinzel._rule_runs import watch
from heinzel.modules.heinzel._user_chat import UserChatService
from heinzel.services.core._person_here import PersonHere
from heinzel.spec._named_places import NamedPlaces
from tests._log_said import all_said
from tests.unit.modules.folder_tools import person_here
from tests.unit.modules.heinzel_job_runs_test import ALL
from tests.unit.modules.heinzel_own_schedule_test import berlin
from tests.unit.modules.heinzel_rule_world import World
from tests.unit.modules.made_up_devices import CASCAIS, LISBON, PORTO, App, places_in

__all__ = ["berlin"]
pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]
SINTRA = (38.80, -9.38)
RAIN_OR_SNOW = {"any": [{"of": "weather", "at": "home", "is": each} for each in ("rain", "snow")]}


def near(name: str, *, within: int | None = None, there: bool = True) -> dict:
    return {"of": "near", "at": name, "is": there} | ({"within": within} if within else {})


class Lisbon(World):
    """The world of the rules, with the real places and a phone that its person carries."""

    def __init__(self, tmp_path, monkeypatch) -> None:
        super().__init__(tmp_path, monkeypatch)
        self.places = places_in(tmp_path, lambda: self.now)
        self.services[NamedPlaces] = self.places
        self.phone = App(self.places)
        self.phone.says()

    def set(self, name: str, at=LISBON) -> str:
        self.phone.goes(at)
        with self.phone.asks():
            made = self.places.set_here(name)
        self.phone.syncs()
        return made.id

    def look(self, minutes: float = 1) -> int:
        """What the background service does: look at all rules, tell the places what is needed, begin what waits."""
        self.wait(minutes=minutes)
        with self.as_service():
            watch(self.kernel, self.crud, sleep=lambda _: None, clock=lambda: self.now, looks=1)
            said = self.own.wake(self.session, self.now)
        return int(isinstance(said, dict) and "run" in said)

    def begins(self, *names: str) -> None:
        """The phone hears its circles, and hz has looked at how all stands."""
        assert self.look() == 0
        self.phone.syncs()
        assert self.look() == 0

    def moves(self, to, minutes: float = 30, **more) -> int:
        self.wait(minutes=minutes)
        self.phone.goes(to, **more)
        return self.look()


@pytest.fixture
def world(tmp_path, monkeypatch):
    made = Lisbon(tmp_path, monkeypatch)
    with made.user.local("web-session"):
        yield made


def test_a_notification_when_i_leave_or_arrive_home_or_at_work(world):  # case 0
    world.set("work", CASCAIS)
    world.set("home")
    said = world.trigger({"any": [near("home"), near("work")]}, wake="both")
    assert "at home" in said
    assert "at work" in said
    world.begins()
    assert world.moves(SINTRA) == 1
    assert "stopped being true today at" in world.prompts[-1]
    assert "near at home: no (turned now); near at work: no\n" in world.prompts[-1]
    world.restart()
    assert world.look() == 0
    assert world.moves(CASCAIS) == 1
    assert "became true today at" in world.prompts[-1]
    assert "near at home: no; near at work: yes (turned now)" in world.prompts[-1]
    assert world.look(60) == 0
    assert world.moves(SINTRA) == 1
    assert world.moves(LISBON) == 1
    assert "38.7" not in "".join(world.prompts)


def test_after_a_trigger_on_a_place_a_second_task_and_a_correction_count_at_once(world):
    world.set("home")
    rights = TurnDataRights(world.user, world.crud.repository, world.session, "turn-1", attended=True)
    tool = world.tool(rights=rights, message="log when I come home, and remind me at 9")
    add = {"do": "add", "what": "log", "prompt": "Write the time down."}
    assert "Kept as" in tool.dispatch("wake_me", add | {"rule": {"when": near("home")}})
    assert "Kept as" in tool.dispatch("wake_me", add | {"what": "remind", "at": ["09:00"]})
    [first, _] = world.its.kept(world.session)
    both = {"do": "change", "entry": first.entry.entry_id, "rule": {"when": near("home"), "wake": "both"}}
    assert "card" not in tool.dispatch("wake_me", both)
    assert world.its.kept(world.session)[0].entry.when.rule.wake == "both"
    assert [each.entry.after_reading for each in world.its.kept(world.session)] == [False, False]


def test_an_umbrella_when_i_leave_home_and_it_rains_there(world):  # case 1
    world.set("home")
    world.trigger({"all": [near("home", within=15, there=False), {"of": "weather", "at": "home", "is": "rain"}]})
    world.begins()
    assert world.moves(CASCAIS) == 0
    assert world.moves(LISBON) == 0
    world.sky.is_at(LISBON, "rain")
    assert world.look(20) == 0  # at home
    assert world.moves(CASCAIS) == 1
    world.sky.is_at(LISBON, "clear")
    assert world.look(20) == 0
    world.sky.is_at(LISBON, "rain")
    assert world.look(20) == 0  # gone for long


def test_the_light_when_i_come_home_in_the_dark_on_a_workday(world):  # case 8
    world.set("home")
    workdays = {"of": "weekday", "is": ["mon", "tue", "wed", "thu", "fri"]}
    dark = {"not": {"of": "light", "at": "home", "is": True}}
    world.trigger({"all": [near("home", within=15), dark, workdays]})
    world.begins()
    world.now = datetime(2026, 12, 30, 13, 0, tzinfo=UTC)  # a Wednesday
    world.phone.syncs()
    assert world.moves(CASCAIS) == 0
    assert world.moves(LISBON) == 0  # by day
    assert world.look(8 * 60) == 0  # it gets dark while they are there
    world.phone.goes(CASCAIS)
    assert world.look() == 0
    world.restart()
    assert world.moves(LISBON) == 1


def test_rain_or_snow_when_i_leave_home_or_work(world):  # case 10
    world.set("work", CASCAIS)
    world.set("home")
    left = {"any": [near(name, within=15, there=False) for name in ("home", "work")]}
    world.trigger({"all": [left, RAIN_OR_SNOW]})
    world.begins()
    world.sky.is_at(LISBON, "snow")
    assert world.look(20) == 0
    assert world.moves(SINTRA) == 1
    assert world.moves(CASCAIS) == 0
    assert world.moves(SINTRA) == 1


def test_neither_at_home_nor_at_the_gym_late_and_not_known_wakes_nobody(world):  # case 14
    world.set("Gym", CASCAIS)
    world.set("home")
    late = {"of": "clock", "more": "20:00"}
    workdays = {"of": "weekday", "is": ["mon", "tue", "wed", "thu", "fri"]}
    world.trigger({"all": [{"not": near("home")}, {"not": near("Gym")}, late, workdays]})
    world.begins()
    world.now = datetime(2026, 12, 30, 15, 0, tzinfo=UTC)
    world.phone.syncs()
    assert world.moves(SINTRA) == 0
    assert world.look(6 * 60) == 1
    assert world.look(12 * 60) == 0
    assert world.look(12 * 60) == 0  # Thursday evening, and the phone has said nothing for more than a day
    assert world.places.standing(world.places.one("home").id).inside is None


def test_the_garden_when_it_is_hot_and_dry(world):  # case 19
    world.set("Garden", CASCAIS)
    hot = {"of": "degrees", "at": "Garden", "more": 28, "back": 25}
    world.trigger({"all": [hot, {"not": {"of": "weather", "at": "Garden", "is": "rain"}}]})
    world.begins()
    world.phone.goes(LISBON)
    world.sky.is_at(CASCAIS, "rain", 30)
    assert world.look(20) == 0
    world.sky.is_at(CASCAIS, "clear", 30)
    assert world.look(20) == 1
    world.restart()
    world.places.change(world.places.one("garden").id, name="Allotment")
    assert world.look(20) == 0
    assert "Allotment" in world.shows().text


def test_a_storm_or_frost_where_the_parents_live(world):  # case 20
    world.places.set_town("parents", "Porto")
    said = world.trigger(
        {"any": [{"of": "weather", "at": "parents", "is": "storm"}, {"of": "degrees", "at": "parents", "less": -5}]}
    )
    assert "parents" in said
    world.begins()
    assert all(each.get("look") for each in world.phone.answer["circles"])  # the weather needs no circle
    world.sky.is_at(PORTO, "thunder", 9)
    assert world.look(20) == 1
    assert set(world.sky.asked) == {(41.1, -8.6)} or set(world.sky.asked) == {(41.2, -8.6)}


def test_at_the_gym_or_away_from_home_in_the_evening(world):  # case 21
    world.set("Gym", CASCAIS)
    world.set("home")
    evening = {"all": [{"not": near("home")}, {"of": "clock", "more": "18:00"}]}
    world.trigger({"any": [near("Gym"), evening]}, wake="both")
    world.begins()
    world.now = datetime(2026, 12, 30, 12, 0, tzinfo=UTC)
    world.phone.syncs()
    assert world.moves(CASCAIS) == 1
    assert world.moves(SINTRA) == 1
    assert world.look(5 * 60) == 1  # it is evening, and they are somewhere
    world.restart()
    assert world.moves(LISBON) == 1


# What wakes nobody ----------------------------------------------------------------------------------------------------


def test_setting_moving_and_forgetting_a_place_is_no_coming_home(world):
    world.set("home")
    world.trigger(near("home"), wake="both")
    world.begins()
    world.phone.at = CASCAIS  # the phone was off on the way: it tells how it is, not when that came
    world.phone.syncs()
    assert world.look() == 0
    with world.phone.asks():
        world.places.set_here("home")  # they have moved
    assert world.look() == 0
    world.phone.syncs()
    assert world.look() == 0
    assert world.moves(LISBON) == 1
    made = world.places.one("home")
    world.places.forget(made.id)
    assert world.look() == 0
    assert "not named any more" in str(world.shows())
    world.places.bring_back(made.id, name="home", km=1, point=made.point)
    world.phone.syncs()
    assert world.look() == 0
    assert world.moves(CASCAIS) == 1


def test_the_rain_wakes_also_while_a_phone_has_just_told_how_it_stands(world):
    world.set("home")
    world.trigger({"any": [near("home"), {"of": "weather", "at": "home", "is": "rain"}]})
    world.begins()
    assert world.moves(CASCAIS) == 0
    world.sky.is_at(LISBON, "rain")
    world.phone.says()
    assert world.look(20) == 1


def test_crossings_told_hours_late_wake_once_each_in_their_order(world):
    world.set("home")
    world.trigger(near("home"), wake="both")
    world.begins()
    world.wait(minutes=30)
    world.phone.goes(CASCAIS, tells=False)
    world.wait(hours=2)
    world.phone.goes(LISBON, tells=False, late=True)
    assert world.look(180) == 0
    world.phone.says()
    assert world.look() == 1
    assert "It turned 2 times" in world.prompts[-1]
    assert "at the latest at" in world.prompts[-1]
    assert world.look() == 0


def test_a_band_next_to_nothing_or_around_the_world_leaves_lines_an_app_takes(world):
    made = world.set("home")
    for when in ({"more": 0.3, "back": 0.02}, {"less": 15_000, "back": 40_000}):
        world.trigger({"of": "distance", "at": "home", **when})
    world.look()
    radii = [each["radius"] for each in world.phone.syncs()["circles"]]
    assert (min(radii), max(radii)) == (100, 20_000_000)  # one beyond these, and the app would take none of them
    assert world.places.one("home").id == made


def test_a_distance_hears_its_own_line_and_its_band(world):
    world.set("home")
    world.trigger({"of": "distance", "at": "home", "more": 20, "back": 15}, wake="both")
    world.begins()
    needed = {each["radius"] for each in world.phone.answer["circles"] if not each.get("look")}
    assert needed == {15000, 20000}
    assert world.moves((38.72, -9.35)) == 0  # 18 km
    assert world.moves(CASCAIS) == 1  # 24 km
    assert world.moves((38.72, -9.35)) == 0
    assert world.moves((38.72, -9.20)) == 1


def test_a_phone_that_trembles_at_the_line_wakes_once(world):
    world.set("home")
    world.trigger(near("home"), wake="both")
    world.begins()
    began = world.moves((38.7294, -9.14))  # 1.05 km
    for step in range(10):
        began += world.moves((38.7285 + step % 2 * 0.0009, -9.14), minutes=2)  # 0.95 and 1.05 km
    assert began == 1
    assert world.moves(LISBON) == 1


def test_no_rule_needs_no_circle_and_a_new_one_asks_the_phone(world, monkeypatch):
    woken = []
    monkeypatch.setattr(world.notices, "wake_apps", lambda: woken.append(world.now) or 1, raising=False)
    world.set("home")
    world.look()
    assert woken == []
    world.trigger(near("home"))
    world.look()
    assert len(woken) == 1
    world.look()
    assert len(woken) == 1
    world.phone.syncs()
    assert any(not each.get("look") for each in world.phone.answer["circles"])
    assert world.places.tasks(world.places.one("home").id) == ["does it"]


def test_the_places_are_kept_out_of_every_log(world, caplog):
    caplog.set_level("DEBUG")
    world.set("Garden", CASCAIS)
    world.trigger(near("Garden"), wake="both")
    world.begins()
    world.moves(PORTO)
    logged = all_said(caplog.records)
    assert "38.7" not in logged
    assert "Garden" not in logged


def test_a_night_over_midnight_without_a_word_is_still_at_home(world):
    world.set("home")
    world.trigger({"all": [near("home"), {"of": "weather", "at": "home", "is": "rain"}]})
    world.begins()
    world.wait(hours=11)
    world.sky.is_at(LISBON, "rain")
    assert world.look() == 1
    assert world.services[WeatherAt] is world.sky
    assert world.now - world.phone.places._file.read(world.now).tellers[world.phone.key].heard > timedelta(hours=11)


# What stays, and who hears it -----------------------------------------------------------------------------------------


def kept_of(world) -> str:
    folder = world.kernel.settings.state_dir / "own-rules"
    return "".join(each.read_text() for each in folder.glob("*.json"))


@pytest.mark.parametrize("rests", [False, True])
def test_forgetting_a_place_takes_away_when_they_came_and_went(world, rests):
    world.set("Garden", CASCAIS)
    world.trigger(near("Garden"), wake="both")
    world.begins()
    assert world.moves(LISBON) == 1
    assert world.moves(CASCAIS) == 1
    assert "Garden" in kept_of(world)
    before, made = world.now, world.places.one("Garden")
    if rests:
        world.says({"do": "pause"})
    world.wait(hours=1)
    world.places.forget(made.id)
    assert world.shows().changes == []  # also before hz has looked again
    assert world.look() == 0
    kept = kept_of(world)
    assert "Garden" not in kept
    assert all(each.began > before and not each.changes for each in seen_in(world))
    if not rests:
        world.places.bring_back(made.id, name="Garden", km=1, point=made.point)
        world.phone.syncs()
        assert world.look() == 0
        assert world.shows().changes == []
        assert world.moves(LISBON) == 1


def seen_in(world):
    return Memory(world.kernel, world.session).read().tasks.values()


def test_a_removed_task_leaves_nothing_of_what_it_saw(world):
    world.set("home")
    world.trigger(near("home"), wake="both")
    world.begins()
    assert world.moves(CASCAIS) == 1
    world.says({"do": "drop"})
    world.look()
    assert kept_of(world) == ""


@pytest.mark.parametrize("end", ["the place of the device is forgotten", "the system says no", "the pairing ended"])
def test_a_crossing_goes_with_the_device_that_told_it(world, end):
    world.set("home")
    world.trigger(near("home"), wake="both")
    world.begins()
    world.wait(minutes=30)
    world.phone.goes(CASCAIS)
    assert len(world.places._file.read(world.now).crossings) == 3
    if end == "the system says no":
        world.phone.may = "no"
        world.phone.says()
    elif end == "the pairing ended":
        world.places.unpaired(world.phone.credential)
    else:
        with world.places._devices.switch() as switches:
            switches.forgotten[world.phone.key] = True
        world.places.tidy()
    assert json.loads(world.places._file._path.read_text())["crossings"] == []
    assert world.look() == 0


def test_a_forgotten_place_leaves_the_disk_after_a_day_though_no_rule_and_no_app_asks(world):
    world.set("home")
    world.places.forget(world.places.one("home").id)
    assert "38.72" in world.places._file._path.read_text()
    world.phone.at = PORTO
    world.look(25 * 60)
    assert json.loads(world.places._file._path.read_text())["before"] == []


def test_no_answer_to_an_agent_names_a_place_of_a_job_or_of_an_own_entry(world):
    world.set("Garden", CASCAIS)
    world.trigger(near("Garden"), what="waters the Garden")
    tried = world.entry().when.rule
    world.job(title="Water the Garden", task="In the Garden.", when=JobWhen(rule=tried))
    another = HeinzelJob(job_id="blog", title="x", task="y", when=JobWhen(rule=tried))
    world.journal.ask(world.session, another, by="heinzel")
    world.services |= {UserChatService: world.chat, PersonHere: person_here()}
    whole = jobs_view(world.crud, world.kernel, world.session)
    assert "Garden" in whole.model_dump_json()
    operations = {}
    declares = SimpleNamespace(operation=lambda **_: lambda each: operations.setdefault(each.__name__, each))
    _job_operations._register_jobs(declares)
    with world.user.using(CallIdentity(world.user.owner(), "mcp-stdio", "x", "hz", ALL)):
        told = operations["jobs"](world.crud, world.kernel, world.user, world.session)
    coming = coming_days(world.crud, 7, hears_all=False)
    assert [each.when for each in coming.watching] == ["on a trigger", "on a trigger"]
    assert [each.job.job_id for each in told.jobs] == ["blog"]
    assert told.asks == []
    for said in (told, coming):
        assert "Garden" not in said.model_dump_json()
        assert world.places.one("garden").id not in said.model_dump_json()
    assert "Garden" in coming_days(world.crud, 7).model_dump_json()

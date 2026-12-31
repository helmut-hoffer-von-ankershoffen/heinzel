"""The places its triggers use go with a Heinzel to another own workspace, and nothing else of them (ADR 0267)."""

import json
import re
from datetime import UTC, datetime, timedelta
from typing import ClassVar

import pytest

from heinzel import HeinzelError
from heinzel.modules.heinzel._between_models import Who
from heinzel.modules.heinzel._change_models import Author
from heinzel.modules.heinzel._job_journal import JobJournal
from heinzel.modules.heinzel._job_models import HeinzelJob, JobWhen
from heinzel.modules.heinzel._move_operations import Removals
from heinzel.modules.heinzel._move_places import CarriedPlace, PlacesAsk
from heinzel.modules.heinzel._own_journal import OwnJournal
from heinzel.modules.heinzel._own_models import OwnEntry, OwnWhen
from heinzel.modules.heinzel._place_rules import needed, tell_needed
from heinzel.modules.heinzel._rule_models import Rule
from heinzel.modules.heinzel._rules import Rules, names_of
from heinzel.modules.system.place._towns import Towns
from heinzel.spec._moved_places import MovedPlaces
from heinzel.spec._named_places import NamedPlaces
from tests._log_said import all_said
from tests.unit.modules.heinzel_between_support import Side, Two, invoke, two  # noqa: F401
from tests.unit.modules.heinzel_moves_home_test import PowerOffError, Removal, view
from tests.unit.modules.made_up_devices import CASCAIS, LISBON, PORTO, App

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]
TOWNS = Towns()
"""Read once for all tests, for the list is long."""
POINTS = ("38.72", "-9.14", "41.15", "-8.61", "38.7,", "-9.42")


def places(side: Side) -> NamedPlaces:
    return side.kernel.resolve(NamedPlaces)


def named(side: Side) -> dict[str, tuple[float, float]]:
    with side.user.local("cli"):
        return {each.name: (each.latitude, each.longitude) for each in places(side).all()}


def name_it(side: Side, name: str, at: tuple[float, float]) -> str:
    """The person says that they are there, with their phone."""
    with side.user.local("web-session"):
        phone = App(places(side), at=at)
        phone.says()
        with phone.asks():
            return places(side).set_here(name).id


def near(at: str, **more) -> dict:
    return {"of": "near", "at": at, "is": True, **more}


class Traveller(Removal):
    """Helmi in larch, whose tasks may run on a trigger."""

    def __init__(self, two: Two) -> None:  # noqa: F811
        super().__init__(two)
        for side in (self.larch, self.birch):
            side.removals = Removals(side.kernel, side.sessions, side.between, side.moves)
            for kind in (NamedPlaces, MovedPlaces):
                side.kernel.resolve(kind).clock = lambda: self.now
                side.kernel.resolve(kind).towns = TOWNS
        self.now = datetime.now(UTC)

    def task(self, when: dict, name: str = "home", side: Side | None = None) -> None:
        side = side or self.larch
        with side.user.local("cli"):
            its = OwnWhen(rule=Rule(when=when))
            OwnJournal(side.sessions).save_entry(
                self.helmi, OwnEntry(entry_id=f"own-{name}", what=f"greets at {name}", prompt="Say hello.", when=its)
            )

    def look(self, side: Side) -> bool:
        """One look of the background service; whether a run may begin now."""
        self.now += timedelta(minutes=1)
        now = self.now
        with side.user.local("cli"):
            ready = Rules(side.kernel, side.sessions, self.helmi).look(now)
            tell_needed(side.kernel, needed(side.kernel, side.sessions, [self.helmi], now), None)
        return ready

    def comes_home(self, side: Side, start: tuple[float, float], home: tuple[float, float]) -> bool:
        """The person's phone tells this workspace that they came from `start` to `home`; whether the task wakes."""
        with side.user.local("web-session"):
            self.look(side)
            phone = App(places(side), at=start)
            phone.syncs()
        assert not self.look(side)
        self.now += timedelta(minutes=30)
        with side.user.local("web-session"):
            phone.goes(home)
        return self.look(side)

    def says(self, side: Side, *more) -> str:
        return super().says(side, *more) if more else view(side, self.helmi).says

    @property
    def handed(self) -> list:
        return [each for each in self.two.cable.sent if each.door == "places"]


@pytest.fixture
def helmi(two: Two) -> Traveller:  # noqa: F811
    return Traveller(two)


def on_the_disk(side: Side) -> str:
    """All that stands in the folders of a workspace, but the two lists of the person's own places and devices."""
    roots = {side.state_dir, side.kernel.settings.data_dir}
    return "\n".join(
        each.read_bytes().decode("utf-8", "replace")
        for root in roots
        for each in root.rglob("*")
        if each.is_file() and each.parent.name != "place"
    )


def lacks_the_points(text: str) -> bool:
    # Fractional seconds can begin with either latitude. Mask only the seconds in a complete UTC
    # timestamp, leaving every surrounding byte (including another occurrence of the same digits).
    without_seconds = re.sub(r"(?<=\d{4}-\d\d-\d\dT\d\d:\d\d:)\d\d\.\d{1,6}(?=Z|\+00:00)", "ss", text)
    return not any(each in without_seconds for each in POINTS)


@pytest.mark.parametrize("clock", ["2026-12-31T06:29:41.150003Z", "2026-12-31T06:29:38.721234+00:00"])
def test_a_timestamp_is_not_a_place_and_cannot_hide_one(clock):
    assert lacks_the_points(clock)
    for point in POINTS:
        assert not lacks_the_points(f"{clock} {point} {clock}")


def test_when_i_get_home_works_at_the_new_home(helmi: Traveller):
    home = name_it(helmi.larch, "home", LISBON)
    name_it(helmi.larch, "Garden", CASCAIS)
    helmi.task(near(home))
    helmi.go()
    assert helmi.places() == ["birch"]
    assert named(helmi.birch) == {"home": LISBON}, "only what its triggers use"
    assert named(helmi.larch) == {"home": LISBON, "Garden": CASCAIS}
    assert helmi.comes_home(helmi.birch, PORTO, LISBON)
    assert "home" not in helmi.says(helmi.birch) + helmi.says(helmi.larch), "nothing to tell"


def test_a_place_goes_along_for_a_job_and_for_the_weather_too_but_not_for_a_side_that_never_runs(helmi: Traveller):
    ids = {name: name_it(helmi.larch, name, at) for name, at in {"home": LISBON, "work": PORTO, "sea": CASCAIS}.items()}
    with helmi.larch.user.local("cli"):
        rain = Rule(when={"all": [{"of": "weather", "at": ids["home"], "is": "rain"}, near(ids["work"])]})
        JobJournal(helmi.larch.sessions).save(
            helmi.helmi,
            HeinzelJob(job_id="job-rain", title="Rain", task="Look.", when=JobWhen(rule=rain)),
            Author(birth=True),
        )
        aside = {"rule": {"when": near(ids["sea"])}}
        OwnJournal(helmi.larch.sessions).save_entry(
            helmi.helmi,
            OwnEntry(
                entry_id="own-sea",
                what="swims",
                prompt="Swim.",
                when=OwnWhen.model_validate({"times": ["19:00"], "aside": aside}),
            ),
        )
    helmi.go()
    assert named(helmi.birch) == {"home": LISBON, "work": PORTO}


def test_without_a_place_in_a_trigger_nothing_is_handed_over(helmi: Traveller):
    name_it(helmi.larch, "home", LISBON)
    helmi.task({"of": "weather", "at": "here", "is": "rain"})
    helmi.go()
    assert helmi.places() == ["birch"]
    assert helmi.handed == []
    assert named(helmi.birch) == {}
    assert helmi.says(helmi.larch) == "It lives on birch now"


def test_an_older_hz_takes_the_heinzel_and_never_hears_of_the_places(helmi: Traveller, monkeypatch):
    helmi.task(near(name_it(helmi.larch, "home", LISBON)))
    helmi.task(near(name_it(helmi.larch, "work", PORTO)), "work")
    # Its answer has no such field, and it has no such door: larch hears no more than that here.
    monkeypatch.setattr(helmi.birch.between, "moves", None)
    assert not Who.model_validate({"name": "birch", "state": "joined", "shares": "everything"}).places
    helmi.go()
    assert helmi.places() == ["birch"]
    assert helmi.says(helmi.larch) == (
        "It lives on birch now. “home” and “work” did not go along yet, for birch needs a newer hz for that. "
        "Get it there within a day, or set its tasks that need this anew"
    )
    helmi.two.clock.later(86_400)
    helmi.two.rounds()
    assert helmi.says(helmi.larch) == (
        "It lives on birch now. “home” and “work” did not go along. Set its tasks that need this anew on birch"
    )
    assert helmi.handed == []
    assert named(helmi.birch) == {}
    assert lacks_the_points("".join(f"{each.body!r}" for each in helmi.two.cable.sent))


@pytest.mark.parametrize("called", ["home", "Zuhause"])
def test_a_place_of_that_name_there_stays_and_its_trigger_goes_by_it(helmi: Traveller, called):
    helmi.task(near(name_it(helmi.larch, "home", LISBON)))
    own = name_it(helmi.birch, called, PORTO)
    helmi.go()
    assert named(helmi.birch) == {called: PORTO}
    says = "birch had “home” already, at another point: its tasks go by what birch has"
    assert helmi.says(helmi.larch) == "It lives on birch now", "what birch has is told on birch alone"
    assert helmi.says(helmi.birch) == says
    with helmi.birch.user.local("cli"):
        assert set(names_of(helmi.birch.kernel, helmi.helmi).values()) == {called}
        assert places(helmi.birch).one(own).name == called
    assert not helmi.comes_home(helmi.birch, CASCAIS, LISBON)
    assert helmi.comes_home(helmi.birch, LISBON, PORTO)


def test_the_same_place_there_needs_no_word(helmi: Traveller):
    helmi.task(near(name_it(helmi.larch, "home", LISBON)))
    name_it(helmi.birch, "home", LISBON)
    helmi.go()
    assert named(helmi.birch) == {"home": LISBON}
    assert "home" not in helmi.says(helmi.larch) + helmi.says(helmi.birch)
    assert helmi.comes_home(helmi.birch, PORTO, LISBON)


# What comes to nothing ------------------------------------------------------------------------------------------------


def test_one_that_is_stopped_on_its_way_leaves_no_point_there(helmi: Traveller):
    helmi.task(near(name_it(helmi.larch, "home", LISBON)))
    helmi.go(rounds=0)
    helmi.larch.round()
    helmi.birch.round()
    with helmi.larch.user.local("cli"):
        helmi.larch.removals.stay(helmi.helmi)
    helmi.two.rounds(4)
    assert helmi.places() == ["larch"]
    assert helmi.handed == []
    assert named(helmi.birch) == {}
    assert lacks_the_points(on_the_disk(helmi.birch))


def test_one_that_arrives_damaged_leaves_no_point_there(helmi: Traveller, monkeypatch):
    helmi.task(near(name_it(helmi.larch, "home", LISBON)))
    leaving = type(helmi.moves["larch"].going._goes)
    real = leaving.piece
    monkeypatch.setattr(leaving, "piece", lambda *told: real(*told)[:-3] + b"xyz")
    helmi.go()
    assert helmi.places() == ["larch"]
    assert helmi.handed == []
    assert named(helmi.birch) == {}


def test_one_that_is_taken_back_after_a_cut_leaves_no_point_there(helmi: Traveller):
    helmi.task(near(name_it(helmi.larch, "home", LISBON)))
    real, asked = helmi.two.cable.ask, []

    def ask(address, door, headers, body):
        if door == "move" and json.loads(body)["step"] == "settle":
            asked.append(door)
            helmi.two.off(helmi.birch)
        return real(address, door, headers, body)

    helmi.two.cable.ask = ask
    helmi.go()
    assert asked
    with helmi.larch.user.local("web-session"):
        helmi.larch.between.cut(helmi.larch.connection.id)
        helmi.larch.removals.take_back(helmi.helmi)
    assert helmi.places() == ["larch"]
    assert helmi.handed == []
    assert named(helmi.birch) == {}


@pytest.mark.parametrize("lost", ["the question", "the answer", "power"])
def test_a_word_that_is_lost_right_then_is_said_again(helmi: Traveller, monkeypatch, lost):
    helmi.task(near(name_it(helmi.larch, "home", LISBON)))
    real, done = helmi.two.cable.ask, []

    def ask(address, door, headers, body):
        if door != "places" or done:
            return real(address, door, headers, body)
        done.append(door)
        if lost == "the question":
            helmi.two.off(helmi.birch)
            try:
                return real(address, door, headers, body)
            finally:
                helmi.two.on(helmi.birch)
        helmi.two.cable.loses_answers = int(lost == "the answer")
        answer = real(address, door, headers, body)
        if lost == "power":
            raise PowerOffError
        return answer

    monkeypatch.setattr(helmi.two.cable, "ask", ask)
    if lost == "power":
        with pytest.raises(PowerOffError):
            helmi.go()
    else:
        helmi.go()
    helmi.two.rounds(4)
    assert done
    assert helmi.places() == ["birch"]
    assert named(helmi.birch) == {"home": LISBON}
    assert helmi.says(helmi.larch) == "It lives on birch now"


# There and back -------------------------------------------------------------------------------------------------------


def test_it_moves_back_and_its_trigger_goes_on_at_the_old_home(helmi: Traveller):
    helmi.task(near(name_it(helmi.larch, "home", LISBON)))
    helmi.go()
    helmi.go(helmi.birch)
    assert helmi.places() == ["larch"]
    assert named(helmi.larch) == {"home": LISBON}
    assert helmi.comes_home(helmi.larch, PORTO, LISBON)


def test_moving_back_never_writes_over_a_place_that_moved_meanwhile(helmi: Traveller):
    home = name_it(helmi.larch, "home", LISBON)
    helmi.task(near(home))
    helmi.go()
    assert name_it(helmi.larch, "home", PORTO) == home
    helmi.go(helmi.birch)
    assert named(helmi.larch) == {"home": PORTO}
    assert "larch had “home” already, at another point" in helmi.says(helmi.larch)
    assert helmi.comes_home(helmi.larch, LISBON, PORTO)


def test_a_place_with_another_id_there_is_the_right_one_again_after_the_way_back(helmi: Traveller):
    old = name_it(helmi.larch, "home", LISBON)
    helmi.task(near(old))
    own = name_it(helmi.birch, "home", LISBON)
    helmi.go()
    helmi.task(near(own), "home-again", helmi.birch)  # set there, so it knows the id of there
    helmi.go(helmi.birch)
    assert named(helmi.larch) == {"home": LISBON}
    with helmi.larch.user.local("cli"):
        assert names_of(helmi.larch.kernel, helmi.helmi) == {old: "home", own: "home"}
        assert set(needed(helmi.larch.kernel, helmi.larch.sessions, [helmi.helmi], datetime.now(UTC)).lines) == {old}


# Who may, and what is seen of it --------------------------------------------------------------------------------------


class Asks:
    """Places as another workspace could hand them over."""

    HOME: ClassVar = CarriedPlace(id="place-0000000a", name="home", latitude=38.72, longitude=-9.14, km=1.0)

    @classmethod
    def of(cls, move: str, heinzel: str) -> PlacesAsk:
        return PlacesAsk(move=move, heinzel=heinzel, places=[cls.HOME])


def test_a_place_no_trigger_uses_is_not_taken(helmi: Traveller):
    helmi.go()
    [came] = helmi.moves["birch"].store.all_coming()
    word = helmi.birch.between.moves.take_places(helmi.birch.connection, Asks.of(came.move, helmi.helmi))
    assert word.taken == []
    assert named(helmi.birch) == {}


def test_only_for_one_that_came_by_that_move_and_lives_here(helmi: Traveller):
    helmi.task(near(Asks.HOME.id))
    door = helmi.larch.between.moves
    assert door.take_places(helmi.larch.connection, Asks.of("move-" + "0" * 32, helmi.helmi)).taken == []
    helmi.go(rounds=0)
    helmi.larch.round()
    [one] = helmi.moves["larch"].store.all_leaving()
    there = helmi.birch.between.moves
    assert there.take_places(helmi.birch.connection, Asks.of(one.move, helmi.helmi)).taken == []
    assert named(helmi.birch) == {}
    helmi.two.rounds(4)
    assert helmi.places() == ["birch"]
    helmi.go(helmi.birch)
    assert there.take_places(helmi.birch.connection, Asks.of(one.move, helmi.helmi)).taken == [], "it left again"
    assert named(helmi.birch) == {}


def test_the_point_stands_in_no_log_no_record_and_no_other_file(helmi: Traveller, caplog):
    caplog.set_level("DEBUG")
    helmi.task(near(name_it(helmi.larch, "home", LISBON)))
    helmi.go()
    helmi.go(helmi.birch)
    helmi.go()
    assert named(helmi.birch) == {"home": LISBON}
    assert lacks_the_points(all_said(caplog.records))
    for side in (helmi.larch, helmi.birch):
        assert lacks_the_points(on_the_disk(side))
        assert lacks_the_points("".join(each.model_dump_json() for each in helmi.events(side)))
        assert lacks_the_points(f"{side.told}{side.crate.out}{side.crate.came}")
        assert lacks_the_points((side.state_dir / "place" / "moved.json").read_text() if _has_ids(side) else "")
    others = [each for each in helmi.two.cable.sent if each.door != "places"]
    assert lacks_the_points("".join(f"{each.body!r}{each.answer!r}" for each in others))
    assert lacks_the_points("".join(f"{each.answer!r}" for each in helmi.handed))
    assert "38.72" not in repr(Asks.HOME)


def _has_ids(side: Side) -> bool:
    return (side.state_dir / "place" / "moved.json").exists()


def test_an_agent_hears_nothing_of_the_places(helmi: Traveller):
    helmi.task(near(name_it(helmi.larch, "home", LISBON)))
    helmi.go()
    with helmi.birch.user.local("cli"):
        places(helmi.birch).forget(places(helmi.birch).one("home").id)
    assert "home" in invoke(helmi.birch, "heinzel-move", heinzel=helmi.helmi).says
    with pytest.raises(HeinzelError, match="no agent"):
        invoke(helmi.birch, "heinzel-move", caller="claude", heinzel=helmi.helmi)
    said = [each.why for each in helmi.moves["larch"].store.all_leaving()]
    assert "home" not in "".join(said), "no place is named in the list of moves"

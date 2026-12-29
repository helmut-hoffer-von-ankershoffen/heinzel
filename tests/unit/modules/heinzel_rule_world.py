"""A made-up world for rules: places in Lisbon and Porto, weather that the test makes, and a value of anything.

For every test of a source or of a whole task on a trigger. Nothing here looks at a network, a place or a real clock.
"""

from datetime import UTC, datetime, tzinfo
from importlib import import_module
from pathlib import Path
from zoneinfo import ZoneInfo

from heinzel import HeinzelError, PointWeather, WeatherAt
from heinzel.modules.heinzel import _job_runs, _rule_properties, _rule_sources
from heinzel.modules.heinzel._job_models import JobRun
from heinzel.modules.heinzel._own_journal import OwnJournal
from heinzel.modules.heinzel._rule_runs import RuleRuns
from heinzel.modules.heinzel._rule_sources import Source, Value
from heinzel.modules.heinzel._rule_view import TaskRule, task_rule
from heinzel.modules.heinzel._rules import Known, Rules
from heinzel.services.core._person_here import PersonHere
from heinzel.spec._named_places import Crossed, NamedPlace, NamedPlaces, Standing
from heinzel.spec._place import BothPlaces, Place, Places, kilometres
from tests.unit.modules.heinzel_own_schedule_test import Schedule

LISBON, PORTO = (38.72, -9.14), (41.15, -8.61)
HOME = NamedPlace(id="p-home", name="Home", latitude=LISBON[0], longitude=LISBON[1], zone="Europe/Lisbon")
WORK = NamedPlace(id="p-work", name="work", latitude=PORTO[0], longitude=PORTO[1], zone="Europe/Lisbon")


class Sky(WeatherAt):
    """The weather by point, and what was asked."""

    def __init__(self) -> None:
        self.at_point: dict[tuple[float, float], PointWeather] = {}
        self.asked: list[tuple[float, float]] = []
        self.gone = False

    def at(self, latitude: float, longitude: float) -> PointWeather:
        self.asked.append((latitude, longitude))
        if self.gone:
            msg = "the weather can't be reached"
            raise HeinzelError(msg)
        return self.at_point.get((latitude, longitude), PointWeather(weather="clear", temperature=15))

    def is_at(self, point: tuple[float, float], weather: str = "clear", degrees: float = 15) -> None:
        self.at_point[round(point[0], 1), round(point[1], 1)] = PointWeather(weather=weather, temperature=degrees)


class Map(NamedPlaces):
    """The person's places and where they are; None: no device tells it."""

    def __init__(self) -> None:
        self.places, self.person, self.told = [HOME, WORK], LISBON, list[tuple[str, Crossed]]()

    def all(self) -> list[NamedPlace]:
        return self.places

    def standing(self, place: str, km: float | None = None) -> Standing:
        if self.person is None:
            return Standing(why="no device tells where you are")
        its = next(each for each in self.places if each.id == place)
        far = kilometres((its.latitude, its.longitude), self.person)
        return Standing(inside=far <= (its.km if km is None else km), km=far)

    def crossed(self, place: str, after: datetime) -> list[Crossed]:
        return [each for of, each in self.told if of == place and each.at > after]


class Around(Places):
    """Where the person and this Mac are, for all that has no name."""

    def __init__(self, places: Map) -> None:
        self.map, self.zone = places, "Europe/Lisbon"

    def person(self) -> Place | None:
        if self.map.person is None:
            return None
        return Place(town="Here", latitude=self.map.person[0], longitude=self.map.person[1])

    def workspace(self) -> Place:
        return Place(town="There", latitude=PORTO[0], longitude=PORTO[1])

    def both(self) -> BothPlaces:
        return BothPlaces(person=self.person(), workspace=self.workspace())

    def person_clock(self) -> tzinfo:
        return ZoneInfo(self.zone)

    def workspace_clock(self) -> tzinfo:
        return ZoneInfo("Europe/Berlin")


class Dial(Source):
    """A value of anything, by its name: `{"of": {"file": "todo.md"}, …}` stands for every kind with words."""

    values_now: dict[str, object] = {}  # noqa: RUF012 - one for the whole test, which empties it
    outside = False
    own_work = True
    of_one = True
    least = every = _rule_properties.timedelta(seconds=30)

    def now(self, look, each, keep):
        value = self.values_now.get(str(next(iter(each.spec.values()))))
        if isinstance(value, Exception):
            raise value
        return Value(None, why="there is no such file") if value is None else Value(value, outside=self.outside)

    def subject(self, each, place, language):
        return f"“{next(iter(each.spec.values()))}”"


class World(Schedule):
    """A Heinzel whose tasks run on triggers, in a world that only the test moves."""

    def __init__(self, tmp_path, monkeypatch) -> None:
        super().__init__(tmp_path, monkeypatch)
        self.map, self.sky = Map(), Sky()
        self.around = Around(self.map)
        services = {NamedPlaces: self.map, WeatherAt: self.sky, Places: self.around, PersonHere: PersonHere()}
        own, has = self.kernel.resolve, self.kernel.provides
        self.kernel.resolve = lambda kind: services[kind] if kind in services else own(kind)
        self.kernel.provides = lambda kind: kind in services or has(kind)
        self.services = services
        clock = import_module("heinzel.modules.heinzel._own_journal").datetime
        for path in sorted(Path(_job_runs.__file__).parent.glob("_rule*.py")):
            module = import_module(f"heinzel.modules.heinzel.{path.stem}")
            if vars(module).get("datetime") is datetime:
                monkeypatch.setattr(module, "datetime", clock)
        monkeypatch.setattr(Dial, "values_now", {})
        monkeypatch.setattr(Dial, "outside", False)
        own_kinds, dial = _rule_sources.kind_of, Dial()
        monkeypatch.setattr(
            _rule_sources, "kind_of", lambda kind: dial if kind in _rule_sources.WITH_WORDS else own_kinds(kind)
        )
        monkeypatch.setattr("heinzel.modules.heinzel._rule_properties.runs_low", lambda: False)
        self.restart()

    def restart(self) -> None:
        """hz ends and starts again: only what is on the disk is left."""
        self.known = Known()
        self.own = RuleRuns(self.kernel, self.crud, self.chat)
        self.its = OwnJournal(self.crud)

    def trigger(self, when: dict, *, wake: str = "true", **more) -> str:
        """The Heinzel sets a task on a trigger in a chat; what it hears."""
        said = {"do": "add", "what": "does it", "prompt": "Do it.", "rule": {"when": when, "wake": wake}} | more
        return self.says(said)

    def look(self, minutes: float = 1) -> int:
        """Time goes by, and hz looks as its background service does; how many runs began."""
        self.wait(minutes=minutes)
        with self.as_service():
            if not Rules(self.kernel, self.crud, self.session, self.known).look(self.now):
                return 0
            said = self.own.wake(self.session, self.now)
        return int(isinstance(said, dict) and "run" in said)

    def last_job(self) -> JobRun:
        return self.journal.runs(self.session, "blog")[0]

    def shows(self) -> TaskRule:
        return task_rule(self.kernel, self.crud, self.session, self.entry().entry_id)

    def crosses(self, place: NamedPlace, at: datetime, *, inside: bool, late: bool = False) -> None:
        """A device tells that the person crossed the line around a place."""
        number = len(self.map.told)
        self.map.told.append((place.id, Crossed(id=f"c{number}", km=place.km, inside=inside, at=at, late=late)))


__all__ = ["HOME", "LISBON", "PORTO", "UTC", "WORK", "Dial", "World"]

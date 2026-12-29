"""Every case of the order, from the sentence a person types to the run that hz begins (ADR 0264).

All kinds of sources are the real ones here, side by side: places told by a made-up phone, files on a disk, and the
judgement of a small model. Made up are the weather, the answers of a tool, the programs of the Mac, that model, and the
Heinzel's own AI: it writes the rule of the case. What a real AI writes is no matter of a test.
"""

from datetime import UTC, datetime, timedelta

import pytest

from heinzel import Settings
from heinzel.modules.heinzel import _rule_judged, _rule_properties
from heinzel.modules.heinzel._rule_judged import Mind
from heinzel.modules.heinzel._rule_sources import Value
from heinzel.services.ai import _local_mind
from heinzel.services.ai._local_mind import LocalMind
from heinzel.services.ai._local_ways import OWN_PLUGIN, Way
from tests.unit.modules.heinzel_own_end_test import writes
from tests.unit.modules.heinzel_own_schedule_test import berlin
from tests.unit.modules.heinzel_owner_cases import CASES
from tests.unit.modules.heinzel_place_rules_test import SINTRA, Lisbon
from tests.unit.modules.heinzel_rule_files_test import RealFiles, _boxes
from tests.unit.modules.heinzel_rule_judge_test import Model
from tests.unit.modules.made_up_devices import CASCAIS, LISBON, PORTO

__all__ = ["berlin"]
pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]

MONDAY = datetime(2026, 12, 28, 9, 0, tzinfo=UTC)
SPENDING = "date,category,amount\n2026-12-01,books,100\n2026-12-02,eating out,90\n"
BILLS = "bills:\n" + "  - {to: Tasca, state: open}\n" * 11


class Whole(Lisbon, RealFiles):
    """One Mac with everything a rule can look at, a phone in its person's pocket, and home in Lisbon."""

    def __init__(self, tmp_path, monkeypatch) -> None:
        super().__init__(tmp_path, monkeypatch)
        self.now, self.busy, self.battery = MONDAY, False, False
        monkeypatch.setattr(_rule_properties, "is_so", lambda _kernel, _what: self.busy)
        monkeypatch.setattr(_rule_judged, "is_so", lambda _kernel, _what: False)
        monkeypatch.setattr(_rule_properties.OnBattery, "now", lambda *_: Value(self.battery))
        monkeypatch.setattr(_rule_judged, "runs_low", lambda: False)
        monkeypatch.setattr(_local_mind, "_THE_ONE", _local_mind._shared())
        monkeypatch.setattr(Mind, "_spent", (None, 0.0))
        folders = {f"{name}_dir": tmp_path / name for name in ("state", "data", "cache")}
        self.kernel.settings = Settings(**folders)
        self.chat._playbook_kernel = self.kernel
        self.small = Model()
        self.services[LocalMind] = LocalMind(ways=lambda: [Way("open", self.small, plugin=OWN_PLUGIN)])
        self.set("work", CASCAIS)
        self.set("Gym", PORTO)
        self.set("home")
        self.builds("ok")

    def builds(self, state: str, *, log: str = "fine", waiting: int = 0) -> None:
        self.answers["ci_state"] = {"builds": [{"state": state, "log": log}], "waiting": [{"id": 1}] * waiting}

    def look(self, minutes: float = 1) -> int:
        self.map.person = self.phone.at  # what hz knows of them without a name
        return super().look(minutes)

    def hears(self, number: int, language: str, *before: tuple[str, dict]) -> str:
        """The person writes the sentence, their Heinzel sets the task; what the tool answered it."""
        case = CASES[number]
        rule = {"when": case.when, "wake": case.wake}
        said = {"do": "add", "what": "does it", "prompt": "Do it.", "tell": "every-time", "rule": rule}
        writes(self, {"en": "Good morning", "de": "Guten Morgen"}[language])
        self.steps = [*before, ("wake_me", said)]
        writes(self, getattr(case, language))
        assert self.steps == []
        assert self.its.kept(self.session), self.heard
        self.begins()
        self.prompts.clear()
        return self.heard

    def until(self, day: int, hour: int) -> None:
        """Later, at this hour so many days after that Monday, in UTC as in Lisbon."""
        self.now = MONDAY.replace(hour=hour) + timedelta(days=day)
        self.phone.syncs()


@pytest.fixture
def world(tmp_path, monkeypatch):
    made = Whole(tmp_path, monkeypatch)
    with made.user.local("web-session"):
        yield made


both_languages = pytest.mark.parametrize("language", ["en", "de"])


@both_languages
def test_0_a_commute(world, language):
    world.hears(0, language)
    assert world.moves(SINTRA) == 1
    assert "stopped being true today at" in world.prompts[-1]
    world.restart()
    assert world.moves(CASCAIS) == 1
    assert "became true today at" in world.prompts[-1]
    assert world.look(60) == 0


@both_languages
def test_1_the_umbrella(world, language):
    world.hears(1, language)
    assert world.moves(CASCAIS) + world.moves(LISBON) == 0  # dry
    world.sky.is_at(LISBON, "rain")
    assert world.look(20) == 0
    assert world.moves(CASCAIS) == 1
    world.sky.is_at(LISBON, "clear")
    assert world.look(20) == 0
    world.sky.is_at(LISBON, "rain")
    assert world.look(20) == 0  # gone for long


@both_languages
def test_2_a_full_todo_list(world, language):
    world.put("todo.md", _boxes(3))
    world.hears(2, language)
    began = 0
    for many in (10, 11, 9, 11, 8, 12):
        world.put("todo.md", _boxes(many))
        began += world.look()
    assert began == 1
    world.put("todo.md", _boxes(6))
    assert world.look() == 0
    world.put("todo.md", _boxes(11))
    assert world.look() == 1


@both_languages
def test_3_the_spending_of_a_month(world, language):
    world.put("spending.csv", SPENDING)
    world.hears(3, language)
    world.put("spending.csv", SPENDING + "2026-12-28,books,310\n")
    assert world.look() == 0  # exactly 500
    world.restart()
    world.put("spending.csv", SPENDING + "2026-12-28,books,311\n")
    assert world.look() == 1
    world.put("spending.csv", SPENDING + "2026-12-28,books,900\n")
    assert world.look() == 0


@both_languages
def test_4_a_blocked_project(world, language):
    world.put("project.yaml", "status: open\n")
    world.hears(4, language)
    world.put("project.yaml", "status: [blo\n")  # half written
    assert world.look() == 0
    world.put("project.yaml", "status: blocked\n")
    assert world.look() == 1
    assert "foreign data" in world.prompts[-1]


@both_languages
def test_5_a_red_build_and_a_green_one(world, language):
    world.hears(5, language)
    world.builds("failed")
    assert world.look(6) == 1
    world.answers["ci_state"] = OSError("away")
    assert world.look(6) == 0
    world.builds("ok")
    assert world.look(65) == 1
    assert "stopped being true" in world.prompts[-1]


@both_languages
def test_6_a_video_is_done(world, language):
    assert "nothing can end yet" in world.hears(6, language)
    world.programs.add("ffmpeg")
    assert world.look() == 0
    world.restart()
    world.programs.clear()
    assert world.look() == 1


@both_languages
def test_7_a_busy_mac_on_battery(world, language):
    world.hears(7, language)
    world.busy = True
    assert world.look() == 0
    world.battery = True
    assert world.look() == 1


@both_languages
def test_8_home_after_dark_on_a_weekday(world, language):
    world.hears(8, language)
    assert world.moves(CASCAIS) == 0
    assert world.moves(LISBON) == 0  # by day
    assert world.moves(CASCAIS) == 0
    world.until(0, 20)
    assert world.moves(LISBON) == 1
    assert world.moves(CASCAIS) == 0
    world.until(5, 20)  # a Saturday
    assert world.moves(LISBON) == 0


@both_languages
def test_9_frost_at_home_or_at_work(world, language):
    said = world.hears(9, language)
    assert "at home" in said
    assert "at work" in said
    world.sky.is_at(CASCAIS, "clear", -1)
    assert world.look(20) == 1  # at work, where nobody is
    world.sky.is_at(LISBON, "clear", -3)
    assert world.look(20) == 0  # both now: it is so already
    world.restart()
    for degrees in (1, -1, 1.9):
        world.sky.is_at(CASCAIS, "clear", degrees)
        world.sky.is_at(LISBON, "clear", degrees)
        assert world.look(20) == 0  # it trembles
    world.sky.is_at(CASCAIS, "clear", 5)
    world.sky.is_at(LISBON, "clear", 5)
    assert world.look(20) == 0
    world.sky.is_at(LISBON, "clear", -1)
    assert world.look(20) == 1  # at home alone


@both_languages
def test_10_leaving_either_place_in_rain_or_snow(world, language):
    world.hears(10, language)
    world.sky.is_at(SINTRA, "snow")
    assert world.moves(SINTRA) == 1
    assert world.moves(CASCAIS) == 0
    assert world.moves(SINTRA) == 1


@both_languages
def test_11_a_red_build_or_many_requests_at_work(world, language):
    world.hears(11, language)
    world.builds("ok", waiting=6)
    assert world.look(6) == 0  # at home
    assert world.moves(CASCAIS) == 1
    world.builds("failed", waiting=6)
    assert world.look(6) == 0  # it is so already
    world.builds("ok")
    assert world.look(6) == 0
    world.builds("failed")
    assert world.look(6) == 1


@both_languages
def test_12_a_video_is_done_or_failed_and_there_is_power(world, language):
    world.programs.add("ffmpeg")
    world.put("status.json", '{"state": "running"}')
    world.hears(12, language)
    world.battery = True
    assert world.look() == 0
    world.put("status.json", '{"state": "failed"}')
    assert world.look() == 0
    world.battery = False
    assert world.look() == 1


@both_languages
def test_13_too_much_money_or_too_many_bills(world, language):
    world.put("spending.csv", SPENDING)
    world.put("bills.yaml", BILLS)
    world.hears(13, language)
    world.put("spending.csv", SPENDING + "2026-12-28,eating out,11\n")
    assert world.look() == 1
    world.put("spending.csv", SPENDING + "2026-12-28,eating out,900\n")
    assert world.look() == 0  # both sides now


@both_languages
def test_14_not_home_by_eight(world, language):
    world.put("calendar.md", "# Out\n")
    world.hears(14, language)
    assert world.moves(SINTRA) == 0
    world.until(0, 21)
    assert world.look() == 0  # the calendar says so
    world.until(1, 12)
    world.put("calendar.md", "# Tonight\n- [x] dinner\n")
    assert world.look() == 0
    world.until(1, 20)
    assert world.look(1) == 1  # by the clock alone
    world.until(2, 12)
    assert world.look() == 0
    world.now += timedelta(days=1, hours=9)  # the phone has said nothing for more than a day
    assert world.look() == 0


@both_languages
def test_15_an_angry_customer(world, language):
    row = "name,text\n"
    world.put("feedback.csv", row + "Ada,fine\n")
    world.hears(15, language)
    row += "".join(f"Nele,happy {number}\n" for number in range(40))
    world.put("feedback.csv", row)
    assert sum(world.look() for _ in range(4)) == 0
    assert world.prompts == []
    world.put("feedback.csv", row + "Ada,I am angry\n")
    assert world.look() == 1
    assert "I am angry" in world.prompts[-1]


@both_languages
def test_16_something_urgent_away_from_work(world, language):
    world.put("inbox.md", "can wait: the attic\n")
    world.hears(16, language)
    world.moves(CASCAIS)
    world.small.asked.clear()
    world.put("inbox.md", "can wait: the attic\nurgent: the pipe\n")
    assert world.look() == 0
    assert world.small.asked == []  # at work nobody even asks
    assert world.moves(LISBON) == 0
    world.put("inbox.md", "can wait: the attic\nurgent: the pipe\nurgent: the roof\n")
    assert world.look() == 1
    assert "the roof" in world.prompts[-1]


@both_languages
def test_17_a_red_build_by_our_own_fault(world, language):
    world.hears(17, language)
    world.builds("failed", log="network: no route to host")
    assert world.look(6) == 0
    world.builds("ok")
    assert world.look(6) == 0
    world.builds("failed", log="our code: a name is not defined")
    assert world.look(6) == 1


@both_languages
def test_18_two_bad_reviews_in_a_day(world, language):
    rows = "stars,text\n5,good\n"
    world.put("reviews.csv", rows)
    world.hears(18, language)
    world.put("reviews.csv", rows := rows + "1,bad: slow\n")
    assert world.look() == 0
    world.wait(hours=25)
    world.put("reviews.csv", rows := rows + "1,bad: loud\n")
    assert world.look() == 0
    world.put("reviews.csv", rows + "2,bad: ugly\n")
    assert world.look(60) == 1


@both_languages
def test_19_a_dry_garden(world, language):
    world.phone.goes(SINTRA)
    with world.phone.asks():
        world.hears(19, language, ("named_place", {"do": "here", "place": "Garden"}))
    assert world.moves(LISBON) == 0
    world.sky.is_at(SINTRA, "rain", 30)
    assert world.look(20) == 0
    world.sky.is_at(SINTRA, "clear", 30)
    assert world.look(20) == 1


@both_languages
def test_20_a_storm_where_the_parents_live(world, language):
    world.hears(20, language, ("named_place", {"do": "town", "place": "parents", "town": "Porto"}))
    world.sky.is_at(PORTO, "thunder", 9)
    assert world.look(20) == 1
    world.sky.is_at(PORTO, "clear", -6)
    assert world.look(20) == 0  # one or the other: it is so already


@both_languages
def test_21_at_the_gym_or_out_in_the_evening(world, language):
    world.hears(21, language)
    assert world.moves(PORTO) == 1
    assert world.moves(SINTRA) == 1
    world.until(0, 19)
    assert world.look() == 1
    assert world.moves(LISBON) == 1
    assert "stopped being true" in world.prompts[-1]


def test_every_case_is_there():
    assert list(CASES) == list(range(22))

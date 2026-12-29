"""Two places and two clocks: whose device counts, how old a place may be, and who hears it (ADR 0251)."""

import json
import lzma
import runpy
import stat
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest

from heinzel import HeinzelError, Settings
from heinzel.modules.system.place import PlaceService, PlaceSettings, _kept, _towns, render, render_town
from heinzel.modules.system.place._towns import Towns
from heinzel.services.ai._callers import calling
from heinzel.spec._agent_write_policy import Caller
from heinzel.spec._place import Asker, Fix, Places, asker_of, asking, device_key, kilometres

pytestmark = pytest.mark.unit

NOW = datetime(2026, 12, 28, 12, 0, tzinfo=UTC)
LISBON, MADRID, PORTO = (38.72, -9.14), (40.42, -3.70), (41.15, -8.61)
PHONE = Asker("phone", screen="iphone-app", zone="Europe/Lisbon")
MAC = Asker("mac", screen="mac-app", zone="Europe/Madrid")
PAGE = Asker("page", screen="browser", zone="America/New_York")
TOWNS = """# made up for tests
Lisbon\tLisbon\tPortugal\t38.72\t-9.14\t500000\t
Porto\tPorto\tPortugal\t41.15\t-8.61\t230000\t
Madrid\tMadrid\tSpain\t40.42\t-3.70\t3200000\t
Vallecas\tMadrid\tSpain\t40.38\t-3.62\t300000\tMadrid
Évora\tÉvora\tPortugal\t38.57\t-7.91\t50000\t"""


def fix(point: tuple[float, float], at: datetime = NOW, accuracy: float = 1000) -> Fix:
    return Fix(latitude=point[0], longitude=point[1], accuracy=accuracy, at=at)


@pytest.fixture
def make(tmp_path):
    (tmp_path / "towns").write_bytes(lzma.compress(TOWNS.encode()))
    folders = Settings(cache_dir=tmp_path / "cache", state_dir=tmp_path / "state")

    def service(
        now: datetime = NOW,
        *,
        by_hand: str = "",
        battery: bool = False,
        profile: str | None = None,
        damaged: bool = False,
    ) -> PlaceService:
        def settings(kind, section):
            return PlaceSettings(workspace=by_hand) if section == "system.place" else kind(timezone=profile)

        def reread():
            if damaged:
                msg = "no TOML"
                raise HeinzelError(msg)
            return config

        config = SimpleNamespace(settings=settings, reread=reread)
        made = PlaceService(config, folders)
        made.towns = Towns(tmp_path / "towns")
        made.clock, made.portable, made.zone_name = lambda: now, lambda: battery, lambda: "Europe/Madrid"
        return made

    service.file = tmp_path / "cache" / "place" / "now.json"
    service.switches = tmp_path / "state" / "place" / "switches.json"
    return service


def test_apart_together_and_one_of_them_unknown(make) -> None:
    make().tell(PHONE, "device:1", "given", fix(LISBON))
    with asking(PHONE):
        assert make().both().person.town == "Lisbon"
        assert make().both().workspace is None
        make().tell_workspace(fix(MADRID))
        both = make().both()
        assert (both.person.town, both.workspace.town, both.together) == ("Lisbon", "Madrid", False)
        assert (both.person.on, both.workspace.on) == ("an iPhone", "a Mac")
        make().tell_workspace(fix((38.80, -9.20)))
        assert make().both().together


@pytest.mark.parametrize(("far", "together"), [(0.17, True), (0.19, False)])  # 19 and 21 km
def test_up_to_twenty_kilometres_are_one_place(make, far: float, together: bool) -> None:
    there = (LISBON[0] + far, LISBON[1])
    assert (kilometres(LISBON, there) <= 20) is together
    make().tell(PHONE, "device:1", "given", fix(LISBON))
    make().tell_workspace(fix(there))
    with asking(PHONE):
        assert make().both().together is together


@pytest.mark.parametrize(
    ("point", "accuracy", "name"),
    [
        ((40.38, -3.62), 1000, "Vallecas, Madrid"),
        ((38.60, -7.90), 5000, "Évora"),
        ((38.60, -7.90), 25_000, "near Évora"),
        ((48.0, 2.0), 1000, ""),
    ],
)
def test_the_town_is_named_as_exactly_as_it_was_measured(make, point, accuracy: float, name: str) -> None:
    make().tell(PHONE, "device:1", "given", fix(point, accuracy=accuracy))
    with asking(PHONE):
        assert make().both().person.name == name


def test_what_was_measured_too_roughly_is_not_known(make) -> None:
    make().tell(PHONE, "device:1", "given", fix(LISBON, accuracy=50_000))
    with asking(PHONE):
        both = make().both()
    assert both.person is None
    assert both.why == "this iPhone could only measure it very roughly"


def test_a_plugin_gets_the_middle_of_the_town_or_one_decimal(make) -> None:
    make().tell(PHONE, "device:1", "given", fix((38.7512, -9.1987)))
    with asking(PHONE):
        assert (make().person().latitude, make().person().longitude) == LISBON
        nameless = make()
        nameless.towns = Towns(make.file)  # no list
        assert (nameless.person().latitude, nameless.person().longitude, nameless.person().town) == (38.8, -9.2, "")
        assert not nameless.view().towns


@pytest.mark.parametrize(
    ("later", "age"),
    [
        ({"minutes": 30}, "now"),
        ({"minutes": 31}, "earlier"),
        ({"hours": 18}, "earlier"),
        ({"hours": 18, "minutes": 1}, "last"),
    ],
)
def test_an_old_place_is_told_with_its_time_and_then_only_as_the_last_one(
    make, later: dict[str, int], age: str
) -> None:
    make().tell(PHONE, "device:1", "given", fix(LISBON))
    with asking(PHONE):
        both = make(NOW + timedelta(**later)).both()
    assert (both.person or both.last).age == age
    assert (both.person is None) is (age == "last")


def test_a_place_is_only_the_last_one_once_the_zone_of_the_device_changed(make) -> None:
    make().tell(PHONE, "device:1", "given", fix(LISBON))
    landed = Asker("phone", screen="iphone-app", zone="America/New_York")
    make(NOW + timedelta(minutes=5)).heard(landed, "device:1", touched=True)
    with asking(landed):
        both = make(NOW + timedelta(minutes=5)).both()
    assert both.person is None
    assert both.last.town == "Lisbon"


def test_a_place_goes_after_seven_days_and_a_device_after_thirty(make) -> None:
    make().tell(PHONE, "device:1", "given", fix(LISBON))
    with asking(PHONE):
        assert make(NOW + timedelta(days=6)).both().last is not None
        assert make(NOW + timedelta(days=7)).both().last is None
        assert len(make(NOW + timedelta(days=29)).view().devices) == 1
        assert make(NOW + timedelta(days=30)).view().devices == []


def test_each_question_has_the_place_of_its_own_device(make) -> None:
    make().tell(PHONE, "icloud", "given", fix(LISBON))
    make().tell(PAGE, "icloud", "given", fix(PORTO))
    with asking(PAGE):
        assert make().both().person.town == "Porto"
    with asking(PHONE):
        assert make().both().person.town == "Lisbon"
    with asking(Asker("new", screen="iphone-app")):
        assert make().both().person is None
    assert device_key("icloud", "a" * 16) != device_key("icloud", "b" * 16)


def test_a_job_follows_the_device_last_touched_not_the_one_that_measured_last_and_never_a_browser(make) -> None:
    make().tell(PHONE, "device:1", "given", fix(LISBON))
    make().heard(PHONE, "device:1", touched=True)
    later = make(NOW + timedelta(minutes=9))
    later.tell(MAC, "session", "given", fix(MADRID))
    later.heard(MAC, "session", touched=False)
    later.tell(PAGE, "session", "given", fix(PORTO))
    later.heard(PAGE, "session", touched=True)
    with asking(Asker()):
        # The browser is in another time zone since, so where the phone was is only the last place known.
        assert (later.both().person, later.both().last.town) == (None, "Lisbon")
        assert str(later.person_clock()) == "America/New_York"
        later.switch(know=None, jobs=False, device="phone")
        assert (later.both().person, later.both().last) == (None, None)
        later.switch(know=None, jobs=True, device="page")
        assert later.both().person.town == "Porto"


@pytest.mark.parametrize(("screen", "jobs"), [("browser", None), ("iphone-app", False)])
def test_the_clock_of_a_job_is_that_of_the_device_used_last_whatever_its_switch_for_jobs_says(
    make, screen, jobs
) -> None:
    device = Asker("hers", screen=screen, zone="Europe/Lisbon")
    make().tell(device, "device:1", "given", fix(LISBON))
    make().heard(device, "device:1", touched=True)
    if jobs is not None:
        with asking(device):
            make().switch(know=None, jobs=jobs)
    with asking(Asker()):
        assert str(make().person_clock()) == "Europe/Lisbon"
        assert (make().both().person, make().both().last) == (None, None)  # the place stays bound to the switch


def test_a_device_that_hides_its_zone_sets_no_clock_and_moves_no_place(make) -> None:
    make().tell(PHONE, "device:1", "given", fix(LISBON))
    make().heard(PHONE, "device:1", touched=True)
    hides = Asker("hides", screen="browser")
    later = make(NOW + timedelta(minutes=9), profile="America/New_York")
    later.heard(hides, "session", touched=True)
    for asker in (Asker(), hides):  # what comes by itself, and a question from that very browser
        with asking(asker):
            assert str(later.person_clock()) == "Europe/Lisbon"
    with asking(Asker()):
        assert later.both().person.town == "Lisbon"


def test_a_place_and_a_clock_of_two_devices_are_one_answer_only_while_they_show_the_same_time(make) -> None:
    make().tell(PHONE, "device:1", "given", fix(LISBON))
    make().heard(PHONE, "device:1", touched=True)
    later = make(NOW + timedelta(minutes=9))
    later.heard(Asker("page", screen="browser", zone="Europe/London"), "session", touched=True)
    with asking(Asker()):
        assert later.both().person.town == "Lisbon"  # another name, the same time
        later.heard(Asker("page", screen="browser", zone="Europe/Madrid"), "session", touched=True)
        assert later.both().last.town == "Lisbon"
        assert later.both().why == "the device used last is in another time zone"
    with asking(PHONE):
        assert later.both().person.town == "Lisbon"


@pytest.mark.parametrize(
    ("word", "why"),
    [
        ("denied", "location is off on this iPhone"),
        ("off", "“Know where I am” is off on this iPhone"),
        ("insecure", "this address is not secure, so the browser gives no place"),
    ],
)
def test_a_no_forgets_the_place_and_says_why(make, word: str, why: str) -> None:
    make().tell(PHONE, "device:1", "given", fix(LISBON))
    make().tell(PHONE, "device:1", word, None)
    with asking(PHONE):
        assert make().both().person is None
        assert make().both().why == why
        assert str(make().person_clock()) == "Europe/Lisbon"  # its clock is still known
    assert "38.7" not in make.file.read_text()


def test_the_switch_survives_a_cleaned_cache_and_takes_no_new_place(make) -> None:
    make().tell(PHONE, "device:1", "given", fix(LISBON))
    with asking(PHONE):
        make().switch(know=False, jobs=None)
        assert make().both().person is None
        make.file.unlink()
        assert make().tell(PHONE, "device:1", "given", fix(LISBON)) is False
        assert make().both().person is None
        assert "38.7" not in make.file.read_text()


def test_switches_that_cannot_be_read_count_as_off_and_are_never_lost_quietly(make) -> None:
    with asking(PHONE):
        make().tell(PHONE, "device:1", "given", fix(LISBON))
        make().switch(know=None, jobs=True)
        make.switches.write_text('{"know": ')
        assert make().both().person is None
        assert make().tell(PHONE, "device:1", "given", fix(LISBON)) is False
        assert make().for_others().town == ""
        make().switch(know=True, jobs=None)  # what was damaged stays beside it; all else is off until it is set
        assert make().tell(PHONE, "device:1", "given", fix(LISBON)) is True
        assert not make().view().tell_others
        assert [each.name for each in make.switches.parent.glob("*.damaged-*")]
        make.switches.unlink()
        make.switches.mkdir()
        with pytest.raises(HeinzelError):
            make().switch(know=False, jobs=None)


def test_the_place_of_a_guest_is_for_their_own_questions_alone(make) -> None:
    make().tell(PHONE, "device:1", "given", fix(LISBON), guest=True)
    make().heard(PHONE, "device:1", touched=True)
    with asking(PHONE):
        assert make().both().person.town == "Lisbon"
    assert make().both().person is None
    assert str(make().person_clock()) != "Europe/Lisbon"


def test_only_the_newest_is_kept_in_files_for_their_owner_alone(make) -> None:
    make().tell(PHONE, "device:secret", "given", fix(PORTO))
    make().tell(PHONE, "device:secret", "given", fix((38.71683, -9.13952)))
    text = make.file.read_text()
    assert "41.15" not in text
    assert "38.716" not in text  # two decimals
    assert "secret" not in text
    assert stat.S_IMODE(make.file.stat().st_mode) == 0o600
    assert not [each for each in make.file.parent.iterdir() if each.name.endswith(".tmp")]


def test_forget_unpairing_and_a_device_hz_does_not_know(make) -> None:
    make().tell(PHONE, "device:1", "given", fix(LISBON))
    make().tell(MAC, "device:2", "given", fix(MADRID))
    make().tell_workspace(fix(MADRID))
    make().unpaired("device:1")
    with asking(MAC):
        assert [each.id for each in make().view().devices] == ["mac"]
        assert make().forget().you.known is False
        assert make().forget("workspace").workspace.known is False
        with pytest.raises(HeinzelError, match="no such device"):
            make().forget("phone")


def nowhere(make) -> bool:
    """Whether no point stands in the file, and nobody hears of one."""
    both = make(battery=True).both()
    return "38.7" not in make.file.read_text() and (both.person, both.last, both.workspace) == (None, None, None)


def test_off_on_the_workspaces_own_mac_takes_both_places_and_the_app_is_not_wanted_any_more(make) -> None:
    with asking(MAC):  # the app and its page have one name at their own hz
        assert make().tell(MAC, "session", "given", fix(LISBON))
        assert make().tell_workspace(fix(LISBON))
        assert make().both().together
        view = make().switch(know=False, jobs=None)
        assert nowhere(make)
        assert "“Know where I am” is off in the Heinzel app on that Mac" in view.workspace.note
        assert make().wants_workspace() is False
        assert make().tell_workspace(fix(LISBON)) is False  # what the app sends next, had it measured already
        assert nowhere(make)
        make.file.unlink()  # a cleaned cache switches nothing on
        assert make().wants_workspace() is False
        make().switch(know=True, jobs=None)
        assert make().wants_workspace() is True
        assert make().tell_workspace(fix(LISBON)) is True
        assert make().workspace().town == "Lisbon"


def test_the_switch_of_another_device_leaves_the_workspace_where_it_is(make) -> None:
    with asking(MAC):
        make().tell_workspace(fix(MADRID))
    make().tell(PHONE, "device:1", "given", fix(LISBON))
    with asking(PHONE):
        make().switch(know=False, jobs=None)
        assert make().both().workspace.town == "Madrid"


def test_what_is_forgotten_stays_away_until_use_where_i_am_is_pressed(make) -> None:
    with asking(MAC):
        make().tell(MAC, "session", "given", fix(LISBON))
        make().tell_workspace(fix(LISBON))
        view = make().forget("workspace")
        assert "“Use where I am” in the Heinzel app on that Mac" in view.workspace.note
        assert make().tell_workspace(fix(LISBON)) is False
        assert make().workspace() is None
        assert make().tell(MAC, "session", "given", fix(LISBON)) is True  # the window came to the front: no press
        assert make().tell_workspace(fix(LISBON)) is False
        assert make().tell(MAC, "session", "given", fix(LISBON), pressed=True) is True
        assert make().tell_workspace(fix(LISBON)) is True
        view = make().forget()  # one's own, and the Mac it was measured on is the workspace's
        assert nowhere(make)
        assert view.you.note == "Not known: it was forgotten; “Use where I am” tells it again."
        assert make().tell(MAC, "session", "given", fix(LISBON)) is False
        assert make().tell_workspace(fix(LISBON)) is False
        assert nowhere(make)
        make().tell(MAC, "session", "given", fix(LISBON), pressed=True)
        assert make().tell_workspace(fix(LISBON)) is True
        assert make().both().together


def test_one_press_brings_the_workspace_back_also_after_a_cleaned_cache(make) -> None:
    with asking(MAC):
        make().tell_workspace(fix(LISBON))
        make().forget("workspace")
        make.file.unlink()
        make().tell(PHONE, "device:1", "given", fix(PORTO), pressed=True)
        assert make().wants_workspace() is False  # another device
        make.file.unlink()
        make().tell(MAC, "session", "given", fix(LISBON), pressed=True)  # before the app has asked again
        assert make().wants_workspace() is True
        assert make().tell_workspace(fix(LISBON)) is True


def test_a_press_on_another_device_does_not_bring_the_workspace_back(make) -> None:
    with asking(MAC):
        make().tell_workspace(fix(MADRID))
        make().forget("workspace")
    make().tell(PHONE, "device:1", "given", fix(LISBON), pressed=True)
    with asking(MAC):
        assert make().wants_workspace() is False


def test_a_switch_that_goes_off_while_a_place_comes_in_wins(make, monkeypatch: pytest.MonkeyPatch) -> None:
    make().tell(PHONE, "device:1", "given", fix(PORTO))
    late = make()
    real = late._files.change

    def change(*said, **more):
        with asking(PHONE):
            make().switch(know=False, jobs=None)
        return real(*said, **more)

    monkeypatch.setattr(late._files, "change", change)
    assert late.tell(PHONE, "device:1", "given", fix(LISBON)) is False
    assert "38.7" not in make.file.read_text()


def test_a_place_that_cannot_be_taken_out_of_its_file_is_an_error_and_is_not_used(make, monkeypatch) -> None:
    real = _kept.write

    def full(file, said) -> None:
        if file.name == "now.json":
            raise OSError
        real(file, said)

    with asking(PHONE):
        for undo in (lambda: make().forget(), lambda: make().switch(know=False, jobs=None)):
            make().tell(PHONE, "device:1", "given", fix(LISBON), pressed=True)
            assert make().both().person is not None
            with monkeypatch.context() as disk:
                disk.setattr(_kept, "write", full)
                with pytest.raises(HeinzelError, match="may still lie there"):
                    undo()
            assert make().both().person is None


def test_a_message_of_an_outside_agent_gives_nobody_the_place_of_the_person(make) -> None:
    make().tell(PHONE, "device:1", "given", fix(LISBON))
    make().heard(PHONE, "device:1", touched=True)
    with asking(asker_of({"sent_by": "local-agent"}, NOW)), calling(Caller("heinzel", "s1", session="s1")):
        assert (make().both().person, make().both().last) == (None, None)
        assert make().both().why == "not told to other programs"
    with asking(asker_of({"sent_by": "heinzel"}, NOW)), calling(Caller("heinzel", "s1", session="s1")):
        assert make().both().person.town == "Lisbon"


def test_the_workspace_measured_beats_by_hand_while_it_is_new(make) -> None:
    make().tell_workspace(fix(MADRID))
    assert make(by_hand="Porto").workspace().town == "Madrid"
    later = NOW + timedelta(hours=19)
    assert make(later, by_hand="Porto, Portugal").workspace().town == "Porto"
    assert make(later, by_hand="41.15,-8.61").workspace().town == "Porto"
    assert make(later, by_hand="Nowhere").workspace().age == "now"  # a Mac without a battery stays where it is
    assert make(later, battery=True).workspace().age == "last"


def test_an_outside_agent_hears_the_town_of_a_mac_that_stays_and_nothing_of_the_person(make) -> None:
    make().tell(PHONE, "device:1", "given", fix(LISBON))
    make().heard(PHONE, "device:1", touched=True)
    make().tell_workspace(fix(MADRID))
    with calling(Caller("token", "k1")):
        both = make().both()
        assert (both.person, both.last, both.workspace.town) == (None, None, "Madrid")
        assert make(battery=True).both().workspace is None  # a MacBook is where its person is
        assert make(battery=True).for_others().town == ""
    assert make(NOW + timedelta(hours=19), battery=True, by_hand="Porto").for_others().town == "Porto"
    make().tell_others(tell=False)
    assert make().for_others().town == ""
    assert "Not known" in str(render_town(make().for_others()))
    with calling(Caller("heinzel", "s1")):
        assert make().both().person.town == "Lisbon"


def test_the_clock_is_the_devices_then_the_profiles_then_the_workspaces(make) -> None:
    assert str(make().person_clock()) == "Europe/Madrid"
    assert str(make(profile="Europe/Lisbon").person_clock()) == "Europe/Lisbon"
    with asking(PHONE):
        assert str(make().person_clock()) == "Europe/Lisbon"
        assert not make().same_time(NOW)
    make().heard(PHONE, "device:1", touched=True)
    with asking(Asker("phone", minutes=0, at=NOW)):
        assert str(make().person_clock()) == "Europe/Lisbon"
    with asking(Asker("phone", minutes=-300, at=NOW)):  # it wrote there, and has moved on since
        assert NOW.astimezone(make().person_clock()).hour == 7


def test_the_same_time_is_judged_at_the_moment_spoken_of(make) -> None:
    berlin = make()
    berlin.zone_name = lambda: "Europe/Berlin"
    with asking(Asker("phone", screen="iphone-app", zone="Africa/Tunis")):
        assert berlin.same_time(NOW)
        assert not berlin.same_time(datetime(2027, 3, 29, 12, tzinfo=ZoneInfo("Europe/Berlin")))


def test_a_damaged_file_or_a_closed_folder_ends_nothing(make) -> None:
    make().tell(PHONE, "device:1", "given", fix(LISBON))
    make.file.write_text('{"devices": ')
    with asking(PHONE):
        assert make(damaged=True).both().person is None
        make.file.unlink()
        make.file.with_suffix(".lock").unlink()
        make.file.parent.rmdir()
        make.file.parent.write_text("no folder")
        assert make().tell(PHONE, "device:1", "given", fix(LISBON))
        assert make().both().person is None


def test_a_place_from_the_future_counts_from_now(make) -> None:
    make().tell(PHONE, "device:1", "given", fix(LISBON, NOW + timedelta(days=3)))
    with asking(PHONE):
        assert make().person().at == NOW


def test_what_the_person_reads(make) -> None:
    make().tell(PHONE, "device:1", "given", fix(LISBON))
    make().tell_workspace(fix(MADRID))
    with asking(PHONE):
        view = make().view()
        words = str(render(view))
    assert view.you.note == "Lisbon, Portugal, from an iPhone, 2026-12-28 12:00."
    assert "Your clock: Mon 12:00 (Europe/Lisbon)" in words
    assert "Its clock: Mon 13:00 (Europe/Madrid)" in words
    assert "phone  an iPhone, this one" in words
    assert "38.7" not in json.dumps([view.you.note, view.workspace.note])


def test_the_type_alone_knows_nothing() -> None:
    nobody = Places()
    for ask in (
        nobody.both,
        nobody.person_clock,
        nobody.workspace_clock,
        lambda: nobody.heard(PHONE, "", touched=True),
        lambda: nobody.tell(PHONE, "", "denied", None),
        lambda: nobody.tell_workspace(None),
        nobody.wants_workspace,
        lambda: nobody.unpaired(""),
    ):
        with pytest.raises(NotImplementedError):
            ask()


@pytest.mark.parametrize("far", ["", "SSH_CONNECTION", "TMUX", "STY"])
def test_a_terminal_of_this_mac_is_at_the_workspace_and_one_far_away_is_not(
    make, monkeypatch: pytest.MonkeyPatch, far: str
) -> None:
    for name in ("SSH_CONNECTION", "SSH_TTY", "TMUX", "STY"):
        monkeypatch.delenv(name, raising=False)
    if far:
        monkeypatch.setenv(far, "1")
    monkeypatch.setattr("sys.stdin.isatty", lambda: True)
    make().tell_workspace(fix(LISBON))
    with calling(Caller("person", "cli", attended=True)):
        both = make().both()
    assert both.together is (not far)
    assert (both.person is not None) is (not far)


def test_a_town_that_is_not_found_is_said_and_a_point_without_a_name_is_known(make) -> None:
    lost = make(by_hand="Atlantis")
    assert (
        lost.view().workspace.note == "Not known: hz doesn't have “Atlantis” in its list and asks a map online. "
        "A point such as 38.72,-9.14 always works."
    )
    assert str(render_town(lost.for_others())).startswith("Not known (")
    sea = make(by_hand="0.0,-30.0").for_others()
    assert (sea.known, sea.town) == (True, "")
    assert str(render_town(sea)).startswith("A place hz has no name for (")


@pytest.mark.parametrize(
    ("words", "name", "country"),
    [
        ("Lissabon", "Lisbon", "Portugal"),
        ("wien", "Vienna", "Austria"),
        ("Zurich", "Zürich", "Switzerland"),
        ("Cologne", "Köln", "Germany"),  # and no village in Italy
        ("Frankfurt", "Frankfurt am Main", "Germany"),
        ("Halle", "Halle (Saale)", "Germany"),  # and not the one in Belgium
        ("Porto, Portugal", "Porto", "Portugal"),
        ("Bath", "Bath", "United Kingdom"),
    ],
)
def test_the_list_hz_ships_knows_a_town_as_people_type_it(words: str, name: str, country: str) -> None:
    towns = Towns()
    assert towns.there
    found = towns.named(words)
    assert (found.name, found.country) == (name, country)
    assert towns.at(found.point, 1000) is not None


def test_a_name_no_town_has_finds_none_and_codes_are_no_names() -> None:
    assert Towns().named("Xyzzy") is None
    assert Towns().named("LHR") is None


def test_more_names_than_hz_remembers_are_still_found(make) -> None:
    towns = make().towns
    for number in range(2 * _towns._KEPT):
        assert towns.named(f"Nowhere {number}") is None
        assert towns.named("lisbon").people == 500_000
        assert len(towns._asked) <= _towns._KEPT


def test_the_list_is_folded_as_hz_folds_what_is_typed_and_no_larger_than_allowed() -> None:
    """The commit hook lets this one file be large; so its own limit is held here."""
    build = runpy.run_path(str(Path(__file__).parents[3] / "scripts/build_towns.py"))
    names = ["Zürich", "São Tomé", "İstanbul", "Łódź", "Straße", "'s-Hertogenbosch", "Đà Nẵng"]
    assert [build["plain"](name) for name in names] == [_towns.plain(name) for name in names]
    assert _towns.LIST.stat().st_size <= build["MOST"]
    others = [name for town in Towns()._all for name in town.others.split("|") if name]
    assert len(others) > 10_000
    assert all(_towns.plain(name) == name for name in others)


def test_the_builder_takes_other_names_of_larger_towns_alone_and_no_codes() -> None:
    build = runpy.run_path(str(Path(__file__).parents[3] / "scripts/build_towns.py"))

    def row(name: str, others: str, people: int, kind: str = "PPL") -> str:
        cells = ["1", name, name, others, "38.72", "-9.14", "P", kind, "PT", "", "14", "", "", "", str(people)]
        return "\t".join(cells)

    cities = "\n".join(
        [
            row("Lisbon", "LIS,Lisboa,Lissabon,lysbwn,Лиссабон,Lisbon", 500_000),
            row("Alfama", "Alfama Velha", 60_000, "PPLX"),
            row("Small", "Klein", 6_000),
        ]
    )
    made = lzma.decompress(build["packed"](cities, "PT.14\tLisbon", "PT\t\t\t\tPortugal")).decode().splitlines()
    assert made[0].startswith("# Towns from GeoNames")
    assert made[1:] == [
        "Alfama\tLisbon\tPortugal\t38.72\t-9.14\t60000\tLisbon\t",
        "Lisbon\tLisbon\tPortugal\t38.72\t-9.14\t500000\t\tlisboa|lissabon",
        "Small\tLisbon\tPortugal\t38.72\t-9.14\t6000\t\t",
    ]

"""The exact words about two places and two clocks, and whose clock a time is on (ADR 0251)."""

from datetime import UTC, date, datetime, timedelta
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest

from heinzel import HeinzelError
from heinzel.modules.heinzel import _two_places
from heinzel.modules.heinzel._crew_words import past, until_when
from heinzel.modules.heinzel._job_times import here_and_now
from heinzel.modules.heinzel._own_models import OwnPause, OwnWhen
from heinzel.modules.heinzel._own_times import moment_of, pause_of, when_of
from heinzel.modules.heinzel._own_tools import moment
from heinzel.modules.heinzel._said_changes import day_or_time, soon
from heinzel.modules.heinzel._said_language import times
from heinzel.modules.heinzel._transcript_tools import _moment
from heinzel.modules.heinzel._turn_talk import moment_said
from heinzel.modules.heinzel._two_places import (
    answering,
    by_whose_clock,
    clock_of,
    line_of,
    places_line,
    said_at,
    with_line,
    workspace_town,
)
from heinzel.spec._place import BothPlaces, Place, Places

pytestmark = pytest.mark.unit

NOW = datetime(2026, 12, 28, 9, 10, tzinfo=UTC)
LISBON, MADRID, BERLIN = ZoneInfo("Europe/Lisbon"), ZoneInfo("Europe/Madrid"), ZoneInfo("Europe/Berlin")


def place(town: str, country: str, **more: object) -> Place:
    return Place(town=town, country=country, latitude=0, longitude=0, at=NOW, **more)


HER = place("Lisbon", "Portugal", on="an iPhone")
MINE = place("Madrid", "Spain")
RUDOLSTADT = place("Rudolstadt", "Germany", on="a Mac")


class Known(Places):
    def __init__(self, yours: ZoneInfo, mine: ZoneInfo, both: BothPlaces | None = None) -> None:
        self.yours, self.mine, self.places = yours, mine, both

    def both(self) -> BothPlaces:
        if self.places is None:
            raise OSError
        return self.places

    def person_clock(self) -> ZoneInfo:
        return self.yours

    def workspace_clock(self) -> ZoneInfo:
        return self.mine


@pytest.fixture(autouse=True)
def forgotten(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(_two_places, "_known", [])


def desk(service: Places | None) -> SimpleNamespace:
    return SimpleNamespace(provides=lambda kind: kind is Places and service is not None, resolve=lambda _kind: service)


@pytest.mark.parametrize(
    ("both", "yours", "mine", "line"),
    [
        (
            BothPlaces(person=HER, workspace=MINE),
            LISBON,
            MADRID,
            (
                "Right now. YOUR PERSON: in Lisbon, Portugal, on an iPhone; their clock: Mon 2026-12-28 09:10. "
                "YOU: on a Mac in Madrid, Spain; your clock: Mon 2026-12-28 10:10."
            ),
        ),
        (
            BothPlaces(person=RUDOLSTADT, workspace=RUDOLSTADT, together=True),
            BERLIN,
            BERLIN,
            "Right now. Your person and you are both in Rudolstadt, Germany. It is Mon 2026-12-28 10:10.",
        ),
        (
            BothPlaces(person=RUDOLSTADT, workspace=RUDOLSTADT, together=True),
            LISBON,
            BERLIN,
            (
                "Right now. Your person and you are both in Rudolstadt, Germany; their clock: Mon 2026-12-28 09:10; "
                "your clock: Mon 2026-12-28 10:10."
            ),
        ),
        (
            BothPlaces(person=HER.model_copy(update={"town": "Porto"}), workspace=place("Lisbon", "Portugal")),
            LISBON,
            ZoneInfo("Europe/London"),  # another name, the same time
            (
                "Right now. YOUR PERSON: in Porto, Portugal, on an iPhone. YOU: on a Mac in Lisbon, Portugal. "
                "It is Mon 2026-12-28 09:10 for both."
            ),
        ),
        (
            BothPlaces(
                person=HER.model_copy(update={"age": "earlier", "at": NOW - timedelta(hours=3)}), workspace=MINE
            ),
            LISBON,
            MADRID,
            (
                "Right now. YOUR PERSON: in Lisbon, Portugal, 3 hours ago, on an iPhone; their clock: "
                "Mon 2026-12-28 09:10. YOU: on a Mac in Madrid, Spain; your clock: Mon 2026-12-28 10:10."
            ),
        ),
        (
            BothPlaces(last=HER.model_copy(update={"at": NOW - timedelta(days=2)}), workspace=MINE),
            LISBON,
            MADRID,
            (
                "Right now. YOUR PERSON: last known in Lisbon, Portugal, on Sat 2026-12-26; where they are now is not "
                "known; their clock: Mon 2026-12-28 09:10. YOU: on a Mac in Madrid, Spain; your clock: "
                "Mon 2026-12-28 10:10."
            ),
        ),
        (
            BothPlaces(why="location is off on this iPhone"),
            LISBON,
            MADRID,
            (
                "Right now. YOUR PERSON: place not known (location is off on this iPhone); their clock: "
                "Mon 2026-12-28 09:10. YOU: on a Mac, place not known; your clock: Mon 2026-12-28 10:10."
            ),
        ),
    ],
)
def test_what_the_ai_hears_word_for_word(both: BothPlaces, yours: ZoneInfo, mine: ZoneInfo, line: str) -> None:
    assert line_of(both, NOW.astimezone(yours), NOW.astimezone(mine)) == line


def test_a_helper_hears_the_clocks_and_no_town() -> None:
    known = desk(Known(LISBON, MADRID, BothPlaces(person=HER, workspace=MINE)))
    line = places_line(known, towns=False)
    assert line.startswith("Right now. YOUR PERSON's clock: ")
    assert "Lisbon" not in line
    assert "Madrid" not in line
    assert "Lisbon" in places_line(known)
    assert places_line(desk(Known(LISBON, LISBON)), towns=False).startswith("Right now. It is ")


def test_an_hz_without_places_or_one_that_fails_says_nothing_of_them() -> None:
    assert places_line(None) == ""
    assert places_line(desk(None)) == ""
    assert places_line(desk(Known(LISBON, MADRID))) == ""
    assert workspace_town() == ""


def test_a_heinzel_lives_where_the_workspace_is_never_where_its_person_is() -> None:
    places_line(desk(Known(LISBON, MADRID, BothPlaces(person=HER, workspace=MINE))))
    assert workspace_town() == "Madrid"


def test_the_line_stands_in_front_of_what_a_job_hears() -> None:
    assert with_line("Where.", "Do it.") == "Where.\nDo it."
    assert with_line("Where.", ["Do it."]) == ["Where.", "Do it."]
    assert with_line("", "Do it.") == "Do it."


def test_a_time_the_person_says_is_on_their_clock() -> None:
    evening = datetime(2026, 12, 28, 23, 30, tzinfo=LISBON)  # in Madrid it is the 29th already
    with answering(desk(Known(LISBON, MADRID)), {}, NOW):
        assert until_when("tomorrow 8:00".replace("8:", "08:"), evening) == datetime(2026, 12, 29, 8, tzinfo=LISBON)
        assert moment("07:00", evening) == datetime(2026, 12, 29, 7, tzinfo=LISBON)
        assert moment("2026-12-30T07:00", evening) == datetime(2026, 12, 30, 7, tzinfo=LISBON)
        assert moment("2026-12-30T07:00+01:00", evening) == datetime(2026, 12, 30, 6, tzinfo=LISBON)
        with pytest.raises(HeinzelError, match="it is 2026-12-28T23:30 now"):
            moment("2026-12-28T08:00", evening)
        assert until_when("monday", evening).date().isoformat() == "2027-01-04"


def test_a_time_the_clock_jumps_over_is_taken_after_the_jump() -> None:
    with answering(desk(Known(BERLIN, LISBON)), {}, NOW):
        there = moment("2027-03-28T02:30", datetime(2027, 3, 27, 12, tzinfo=BERLIN))
    assert f"{there.astimezone(BERLIN):%H:%M}" == "03:30"


def test_whose_time_it_is_stands_there_only_where_the_clocks_differ_then() -> None:
    seven = datetime(2026, 12, 29, 7, tzinfo=LISBON)
    now = datetime(2026, 12, 28, 23, 30, tzinfo=LISBON)
    with answering(desk(Known(LISBON, MADRID)), {}, NOW):
        assert moment_of(seven, now) == "tomorrow at 07:00 your time, 08:00 at mine"
        assert when_of(OwnWhen(once=seven), now) == "tomorrow at 07:00 your time, 08:00 at mine, once"
        assert when_of(OwnWhen(times=["07:00"]), now) == "every day at 07:00, by the clock at mine, 1 h ahead of yours"
        assert clock_of(datetime(2026, 12, 28, 23, 30, tzinfo=LISBON)) == "23:30 your time, 00:30 at mine on Tuesday"
    with answering(desk(Known(ZoneInfo("Africa/Tunis"), BERLIN)), {}, NOW):
        assert clock_of(datetime(2026, 12, 29, 7, tzinfo=BERLIN)) == "07:00"
        assert clock_of(datetime(2027, 3, 29, 7, tzinfo=BERLIN)) == "06:00 your time, 07:00 at mine"


def test_the_time_of_a_message_is_that_of_its_device_or_says_that_it_is_the_workspaces() -> None:
    assert said_at(NOW, {"minutes": 0}) == "Mon 2026-12-28 09:10"
    assert said_at(NOW, {"minutes": -300}) == "Mon 2026-12-28 04:10"
    assert said_at(NOW, {}) == f"{NOW.astimezone():%a %Y-%m-%d %H:%M}*"


def test_a_message_that_waited_hears_the_time_on_its_own_clock() -> None:
    assert here_and_now().endswith(" at the workspace.")
    with answering(desk(Known(LISBON, MADRID)), {}, NOW):
        assert here_and_now() == f"It is {datetime.now(LISBON):%A, %Y-%m-%d, %H:%M} on your person's own clock."


def test_a_day_that_is_left_out_keeps_its_date_where_the_persons_clock_is_behind() -> None:
    now = datetime(2026, 12, 28, 9, tzinfo=LISBON)
    when = OwnWhen(times=["07:00"], not_on=[date(2026, 12, 30)])
    with answering(desk(Known(LISBON, MADRID)), {}, NOW):
        assert when_of(when, now).endswith(", not on 30 December")


def test_an_end_and_a_pause_name_day_and_time_on_one_clock() -> None:
    now = datetime(2026, 12, 28, 9, tzinfo=LISBON)
    late, midnight = datetime(2026, 12, 28, 23, 30, tzinfo=LISBON), datetime(2026, 12, 30, tzinfo=LISBON)
    with answering(desk(Known(LISBON, MADRID)), {}, NOW):
        said = when_of(OwnWhen(every_minutes=60, until=late), now)
        assert said.endswith(" until today at 23:30 your time, 00:30 at mine on Tuesday")
        assert when_of(OwnWhen(times=["07:00"], until=datetime(2026, 12, 30, 23, 59, tzinfo=LISBON)), now).endswith(
            " until 30 December"
        )
        assert pause_of(OwnPause(until=midnight, by="person"), now) == "paused until 30 December"
        assert day_or_time(midnight, now) == "Wednesday"
        assert day_or_time(late, now) == "23:30 your time, 00:30 at mine on Tuesday"


def test_what_comes_next_and_what_repeats_say_whose_time_it_is_also_in_german() -> None:
    now = datetime(2026, 12, 28, 9, tzinfo=LISBON)
    with answering(desk(Known(LISBON, MADRID)), {}, NOW):
        words = soon(datetime(2026, 12, 29, 7, tzinfo=LISBON), now)
        assert words == "tomorrow at 07:00 your time, 08:00 at mine"
        assert times("German", words) == "morgen um 07:00 bei dir, 08:00 bei mir"
        words = by_whose_clock("every day at 08:00", now)
        assert words == "every day at 08:00, by the clock at mine, 1 h ahead of yours"
        assert times("German", words) == "jeden Tag um 08:00, nach der Uhr bei mir, 1 h vor deiner"
        assert by_whose_clock("only when asked", now) == "only when asked"
    with answering(desk(Known(BERLIN, MADRID)), {}, NOW):
        assert soon(datetime(2026, 12, 29, 7, tzinfo=BERLIN), now) == "tomorrow at 07:00"
        assert by_whose_clock("every day at 08:00", now) == "every day at 08:00"


def test_what_was_is_asked_and_told_on_the_persons_clock() -> None:
    evening = datetime(2026, 12, 28, 23, 30, tzinfo=LISBON)  # in Madrid it is the 29th already
    with answering(desk(Known(LISBON, MADRID)), {}, NOW):
        assert past("today", evening) == (datetime(2026, 12, 28, tzinfo=LISBON), evening)
        assert past("yesterday", evening)[1] == datetime(2026, 12, 28, tzinfo=LISBON)
        assert moment_said(evening) == "Mon 2026-12-28 23:30"
        assert _moment("today", evening, end=False) == datetime(2026, 12, 28, tzinfo=LISBON)
        assert _moment("2026-12-28 18:00", evening, end=False) == datetime(2026, 12, 28, 18, tzinfo=LISBON)

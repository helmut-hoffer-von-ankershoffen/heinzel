"""Files on several Macs of one person come out the same everywhere, and nothing anybody wrote is lost (ADR 0246)."""

import random
from dataclasses import replace

import pytest

from heinzel.modules.heinzel._file_versions import Entry, beside, changed_here, settled
from heinzel.modules.heinzel._space_record import STRANGER

pytestmark = pytest.mark.unit


class Mac:
    """What one Mac has, and what was replaced there by somebody who knew it."""

    def __init__(self, name: str) -> None:
        self.name, self.files = name, dict[str, Entry]()

    def write(self, path: str, content: str | None, at: float, mark: int = 0) -> Entry:
        now = Entry(path, {}, content, len(content or ""), at, self.name, f"the {self.name}", mark)
        self.files[path] = changed_here(self.files.get(path), self.name, now)
        return self.files[path]

    def hear(self, other: "Mac") -> None:
        for entry in [*other.files.values()]:
            self.take(entry)

    def take(self, entry: Entry) -> None:
        done = settled(self.files.get(entry.path), entry)
        if done.beside is not None:
            self.take(done.beside)
        self.files[entry.path] = done.here

    def has(self) -> dict[str, str]:
        return {path: each.sha256 for path, each in self.files.items() if each.sha256 is not None}


def all_hear(*macs: Mac, rounds: int = 6) -> None:
    for _ in range(rounds):
        for one in macs:
            for other in macs:
                if one is not other:
                    one.hear(other)


def test_only_one_changed_it_so_the_other_takes_it():
    mini, air = Mac("Mini"), Mac("Air")
    mini.write("a.txt", "1", 1)
    all_hear(mini, air)
    air.write("a.txt", "2", 0)  # with a clock that is far behind
    all_hear(mini, air)
    assert mini.has() == air.has() == {"a.txt": "2"}


def test_both_changed_it_so_both_stay_and_have_the_same_names_everywhere():
    mini, air = Mac("Mini"), Mac("Air")
    mini.write("in/offer.txt", "0", 1)
    all_hear(mini, air)
    air.write("in/offer.txt", "air", 5)
    mini.write("in/offer.txt", "mini", 6)
    all_hear(mini, air)
    assert mini.has() == air.has() == {"in/offer.txt": "air", "in/offer (from the Mini).txt": "mini"}


def test_what_was_set_aside_first_is_not_replaced_by_the_next_and_stays_deleted_once_it_is():
    mini, air = Mac("Mini"), Mac("Air")
    for day in (10, 20):
        air.write("x.txt", f"air{day}", day)
        mini.write("x.txt", f"mini{day}", day + 1)
        all_hear(mini, air)
    assert mini.has() == air.has()
    assert set(mini.has().values()) == {"air20", "mini10", "mini20"}
    late = Mac("Late")
    late.hear(mini)
    [aside] = [path for path, content in mini.has().items() if content == "mini10"]
    mini.write(aside, None, 30)
    all_hear(mini, air, late)
    assert set(mini.has().values()) == set(late.has().values()) == {"air20", "mini20"}


def test_the_same_text_set_aside_again_comes_back_after_it_was_deleted():
    mini, air = Mac("Mini"), Mac("Air")
    for day in (10, 20):
        air.write("x.txt", f"air{day}", day)
        mini.write("x.txt", "the same", day + 1)
        all_hear(mini, air)
        assert mini.has() == air.has() == {"x.txt": f"air{day}", "x (from the Mini).txt": "the same"}
        if day == 10:
            air.write("x (from the Mini).txt", None, 15)
            all_hear(mini, air)
            assert mini.has() == air.has() == {"x.txt": "air10"}


def test_an_undo_is_not_undone_by_a_third_mac():
    a, b, c = Mac("A"), Mac("B"), Mac("C")
    a.write("x", "0", 1)
    all_hear(a, b, c)
    a.write("x", "1", 2)
    b.hear(a)
    c.hear(b)
    a.write("x", "0", 3)
    a.hear(c)
    assert a.has() == {"x": "0"}
    all_hear(a, b, c)
    assert a.has() == b.has() == c.has() == {"x": "0"}


def test_a_deleted_file_does_not_come_back_by_way_of_a_third_mac():
    a, b, c = Mac("A"), Mac("B"), Mac("C")
    b.write("x", "1", 1)
    a.hear(b)
    c.hear(b)
    a.write("x", None, 2)
    a.hear(c)
    assert a.has() == {}
    all_hear(a, b, c)
    assert b.has() == c.has() == {}


def test_a_change_wins_over_a_deletion():
    mini, air = Mac("Mini"), Mac("Air")
    mini.write("x", "1", 1)
    all_hear(mini, air)
    mini.write("x", None, 9)
    air.write("x", "2", 2)
    all_hear(mini, air)
    assert mini.has() == air.has() == {"x": "2"}


def test_one_change_after_the_other_is_no_conflict_also_when_nobody_answered_yet():
    mini, air = Mac("Mini"), Mac("Air")
    air.write("x", "1", 1)
    mini.hear(air)
    air.write("x", "2", 2)
    mini.hear(air)
    assert mini.has() == {"x": "2"}


def test_a_mark_never_gets_smaller():
    mini, air = Mac("Mini"), Mac("Air")
    mini.write("x", "same", 1, mark=0)
    air.write("x", "same", 2, mark=STRANGER)
    all_hear(mini, air)
    assert {each.files["x"].mark for each in (mini, air)} == {STRANGER}
    assert Entry("x", {}, "1", 1, 0.0, "m", "m").mark == STRANGER  # nobody said


def test_a_name_beside_another_is_never_too_long_and_never_the_same_twice():
    one = Entry("in/" + "ü" * 120 + ".txt", {}, "abcdef123", 1, 0.0, "m", "the Mini", 0)
    name = beside(one).removeprefix("in/")
    assert len(name.encode()) <= 200
    assert name.endswith(" (from the Mini).txt")
    assert beside(replace(one, path="x (from the Mini).txt")) == "x (from the Mini) abcdef.txt"


@pytest.mark.parametrize("seed", range(40))
def test_three_macs_come_to_the_same_and_nothing_written_is_lost(seed):
    rnd = random.Random(seed)  # noqa: S311 - a made-up day, the same each time
    macs, known_by_nobody = [Mac("A"), Mac("B"), Mac("C")], set[str]()
    for step in range(60):
        mac = rnd.choice(macs)
        if rnd.random() < 0.55:
            mac.hear(rnd.choice([each for each in macs if each is not mac]))
            continue
        path = rnd.choice([*mac.has(), "x", "y"])
        known_by_nobody.discard(mac.has().get(path, ""))  # whoever writes over it had it before them
        if path in mac.has() and rnd.random() < 0.3:
            mac.write(path, None, rnd.random())
            continue
        content = f"{seed}-{step}"
        mac.write(path, content, rnd.random())  # no clock is right
        known_by_nobody.add(content)
    all_hear(*macs, rounds=12)
    assert macs[0].has() == macs[1].has() == macs[2].has()
    assert known_by_nobody <= set(macs[0].has().values())

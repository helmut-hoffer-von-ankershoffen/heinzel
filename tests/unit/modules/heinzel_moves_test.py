"""A Heinzel never works in two places, whatever is lost or cut off on its way, and it always works in one in the end.

Two workspaces with real files for what they decided, and a stand-in for the Heinzel. Everything that lasts is an act:
before and after each of them the power can go off, and each question or answer can be lost (ADR 0225).
"""

import contextlib
import itertools
import threading
from dataclasses import dataclass, field

import pytest

from heinzel import HeinzelError
from heinzel.modules.heinzel._between_call import TIMEOUT
from heinzel.modules.heinzel._move_models import MoveAsk, MoveWord
from heinzel.modules.heinzel._move_store import MoveStore
from heinzel.modules.heinzel._moves import FRESH, GONE_BY, PATIENCE, ComingIn, Going, NobodyWaitsError

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]

HELMI = "hz-01ARZ3NDEKTSV4RRFFQ69G5FAV"
THERE = "hz-01ARZ3NDEKTSV4RRFFQ69G5FAW"
LINK = "ws-" + "1" * 32
THINGS = b"all that is Helmi" * 9
DAMAGED, LOST = "One of its texts is not what it was", "Nobody answers"
QUIET = 2
"""Rounds in which the tests may still change their mind."""


class PowerOffError(BaseException):
    """The computer goes off here."""


class NobodyError(HeinzelError):
    """Nobody answers, or the answer is lost."""


@dataclass
class World:
    """Both computers: what lasts on them, and where the next cut comes."""

    folder: object
    now: float = 1_000.0
    acts: int = 0
    off_at: int | None = None
    lost_at: int | None = None
    works: dict[str, bool] = field(default_factory=lambda: {"old": True, "new": False})
    busy: int = 0
    lives: str | None = None
    parts: bytes = b""
    made: bool = False
    whole: bool = True
    room: bool = True
    off: bool = False
    loses_here: bool = False
    """The word that it lives there never comes over."""
    starts: int = 0
    stuck: bool = False
    """What it needs to begin can't be written."""
    slow: float = 0
    """Seconds that the first beginning takes until it may work."""

    def act(self) -> None:
        """Something that lasts is about to happen, or has just happened."""
        assert not (self.works["old"] and self.works["new"]), "it works in two places"
        self.acts += 1
        if self.acts == self.off_at:
            raise PowerOffError

    def clock(self) -> float:
        return self.now

    # The old place

    def stand_still(self, heinzel: str, move: str) -> bool:
        if self.busy:
            self.busy -= 1
            return False
        self.act()
        self.works["old"] = False
        self.act()
        return True

    def pack(self, heinzel: str, move: str) -> tuple[str, int]:
        assert not self.works["old"], "packed while it worked"
        return "a" * 64, len(THINGS)

    def piece(self, move: str, at: int, most: int) -> bytes:
        return THINGS[at : at + min(most, 40)]

    def goes_on(self, heinzel: str, move: str) -> None:
        self.act()
        self.works["old"] = True
        self.act()

    def lives_there(self, heinzel: str, move: str, connection: str, there: str) -> str:
        self.act()
        self.lives = there
        self.act()
        return ""

    def unpack(self, move: str) -> None:
        self.act()

    # The new place

    def make(self, move: str, sealed: str, connection: str) -> str:
        assert self.parts == THINGS
        self.act()
        if not self.whole:
            raise HeinzelError(DAMAGED)
        self.made = True
        self.act()
        return THERE

    def begin(self, heinzel: str, move: str, may) -> None:
        self.act()
        if self.stuck:
            raise HeinzelError(LOST)
        self.now, self.slow = self.now + self.slow, 0
        if not self.works["new"] and not may():
            raise NobodyWaitsError
        self.starts += not self.works["new"]
        self.works["new"] = True
        self.act()

    def drop(self, move: str) -> None:
        self.act()
        self.parts = b""

    def add(self, move: str, at: int, piece: bytes) -> None:
        self.act()
        assert at == len(self.parts)
        self.parts += piece
        self.act()


class Old:
    """`Goes` for the stand-in."""

    def __init__(self, world: World) -> None:
        self.stand_still, self.pack, self.piece = world.stand_still, world.pack, world.piece
        self.goes_on, self.lives, self.unpack = world.goes_on, world.lives_there, world.unpack


class New:
    """`Arrives` for the stand-in."""

    def __init__(self, world: World) -> None:
        self.make, self.begin, self.drop, self.add = world.make, world.begin, world.drop, world.add
        self.have, self.room = lambda _: len(world.parts), lambda _: world.room
        self.works = lambda *_: world.works["new"]


class Noted(MoveStore):
    """The real file, where each write is an act."""

    def __init__(self, folder, world: World) -> None:
        super().__init__(folder)
        self.world = world

    def _noted(self, write, *told, **more):
        self.world.act()
        done = write(*told, **more)
        self.world.act()
        return done

    def leave(self, *told):
        return self._noted(super().leave, *told)

    def step(self, *told, **more):
        return self._noted(super().step, *told, **more)

    def want_back(self, *told):
        return self._noted(super().want_back, *told)

    def let_decide(self, *told):
        return self._noted(super().let_decide, *told)

    def come(self, *told):
        return self._noted(super().come, *told)

    def decide(self, *told, **more):
        return self._noted(super().decide, *told, **more)

    def give_up(self, *told):
        return self._noted(super().give_up, *told)

    def started(self, *told):
        return self._noted(super().started, *told)


class Both:
    """The two sides as they are after a start: nothing in memory."""

    def __init__(self, world: World) -> None:
        self.world = world
        self.old = Going(Noted(world.folder / "old", world), Old(world), world.clock)
        self.new = ComingIn(Noted(world.folder / "new", world), New(world), world.clock)

    def _cable(self, answer):
        """A question goes over and its answer comes back, unless it is lost on one of the ways."""

        def ask(asked: MoveAsk) -> MoveWord:
            for way in (lambda: None, lambda: answer(LINK, asked)):
                word = way()
                self.world.acts += 1
                if self.world.off or self.world.acts == self.world.lost_at:
                    raise NobodyError(LOST)
            if self.world.loses_here and word.word == "here":
                raise NobodyError(LOST)
            return word

        return ask

    def round(self) -> None:
        """One visit from each side."""
        self.world.now += 61
        for one in self.old._store.all_leaving():
            try:
                self.old.step(one.move, self._cable(self.new.answer))
            except NobodyError:
                self.old.nobody_there(one.move)
        self.new.go_on()
        with contextlib.suppress(NobodyError):
            self.new.fetch(LINK, self._cable(self.old.bring))


def to_the_end(world: World, rounds: int = 12, *, then=lambda both, number: None) -> Both:
    """Go on until nothing changes, starting both computers again whenever the power goes off."""
    both = Both(world)
    for number in range(rounds):
        try:
            then(both, number)
            both.round()
        except PowerOffError:
            both = Both(world)
            continue
        states = [*both.old._store.all_leaving(), *both.new._store.all_coming()]
        if number > QUIET and all(each.state in {"gone", "stays", "here", "never"} for each in states):
            break
    return both


def start(world: World) -> None:
    Going(MoveStore(world.folder / "old"), Old(world), world.clock).begin(HELMI, LINK, "Helmi", "birch")


def ends(both: Both) -> tuple[str, str]:
    [one] = both.old._store.all_leaving()
    there = both.new._store.coming(one.move)
    return one.state, there.state if there else ""


def in_one_place(world: World) -> bool:
    return world.works["old"] != world.works["new"]


def test_it_moves_and_starts_once_at_the_new_place(tmp_path):
    world = World(tmp_path)
    start(world)
    both = to_the_end(world)
    assert ends(both) == ("gone", "here")
    assert (world.works, world.lives, world.starts) == ({"old": False, "new": True}, THERE, 1)


def acts_of(tmp_path, **how) -> int:
    world = World(tmp_path / "count", **how)
    (tmp_path / "count").mkdir()
    start(world)
    to_the_end(world)
    return world.acts


def stays_at(number: int):
    """The person takes the press back at this round."""

    def then(both: Both, now: int) -> None:
        for one in both.old._store.all_leaving() if now == number else []:
            if not one.over:
                both.old.stay(one.move)

    return then


@pytest.mark.parametrize("cut", ["off_at", "lost_at"])
@pytest.mark.parametrize("back", [None, 0, 1, 2], ids=["it goes", "back at once", "back on the way", "back late"])
@pytest.mark.parametrize("whole", [True, False], ids=["whole", "damaged"])
def test_wherever_it_is_cut_off_it_works_in_one_place(tmp_path, cut, back, whole):
    seen = set()
    for number in itertools.count(1):
        folder = tmp_path / str(number)
        folder.mkdir()
        world = World(folder, whole=whole)
        start(world)
        setattr(world, cut, number)
        both = to_the_end(world, then=stays_at(back))
        assert in_one_place(world), (cut, number, world.works, ends(both))
        old, new = ends(both)
        assert (old, new) in {("gone", "here"), ("stays", "never"), ("stays", "")}, (cut, number)
        assert world.works["new"] is (old == "gone")
        assert world.starts <= 1
        seen.add(old)
        if world.acts < number:
            break
    assert number > 6
    if back is None:
        assert seen == ({"gone"} if whole else {"stays"})


@pytest.mark.parametrize("part", range(5))
def test_two_cuts_are_no_worse_than_one(tmp_path, part):
    most = acts_of(tmp_path)
    for first, second in itertools.product(range(1, most, 4), range(1, most, 5)[part::5]):
        folder = tmp_path / f"{first}-{second}"
        folder.mkdir()
        world = World(folder)
        start(world)
        world.off_at, world.lost_at = first, first + second
        to_the_end(world)
        assert in_one_place(world), (first, second)


def test_the_same_move_twice_is_one_move(tmp_path):
    world = World(tmp_path)
    start(world)
    start(world)
    both = to_the_end(world)
    [one] = both.old._store.all_leaving()
    asked = MoveAsk(step="settle", move=one.move, heinzel=HELMI, sealed="a" * 64, size=len(THINGS))
    for step in ("offer", "settle", "end"):
        word = both.new.answer(LINK, asked.model_copy(update={"step": step}))
        assert (word.word, word.heinzel) == ("here", THERE)
    assert world.starts == 1


def test_many_ask_at_once_and_one_word_comes_of_it(tmp_path):
    """The old side settles while its person wants it back, from several threads and processes' worth of stores."""
    for number in range(12):
        folder = tmp_path / str(number)
        folder.mkdir()
        world = World(folder)
        start(world)
        both = Both(world)
        for _ in range(2):
            both.round()
        words, gate = list[str](), threading.Barrier(6)
        [one] = both.old._store.all_leaving()
        asked = MoveAsk(step="settle", move=one.move, heinzel=HELMI, sealed="a" * 64, size=len(THINGS))

        def ask(step: str, asked=asked, words=words, gate=gate, world=world) -> None:
            side = ComingIn(MoveStore(world.folder / "new"), New(world), world.clock)
            gate.wait()
            word = side.answer(LINK, asked.model_copy(update={"step": step}))
            if word.told is not None:  # as the old side does it
                word = side.answer(LINK, asked.model_copy(update={"step": step, "told": word.told}))
            words.append(word.word)

        threads = [threading.Thread(target=ask, args=(step,)) for step in ("settle", "end") * 3]
        for each in threads:
            each.start()
        for each in threads:
            each.join()
        assert len(words) == 6
        assert set(words) in ({"here"}, {"never"})
        assert world.works["new"] is (words[0] == "here")


def test_while_the_word_is_missing_it_works_nowhere_and_asks_until_it_knows(tmp_path):
    world = World(tmp_path, loses_here=True)
    start(world)
    both = Both(world)
    for _ in range(3):
        both.round()
    assert ends(both) == ("settling", "here")
    world.off = True
    for _ in range(5):
        world.now += 86_400
        both.round()
        assert ends(both)[0] == "settling"
        assert not world.works["old"]
    world.off, world.loses_here = False, False
    both.round()
    assert ends(both) == ("gone", "here")


def test_a_workspace_that_never_answered_does_not_keep_it_still(tmp_path):
    world = World(tmp_path)
    start(world)
    both = Both(world)
    world.off = True
    both.round()
    assert not world.works["old"]
    world.now += PATIENCE
    both.round()
    assert world.works == {"old": True, "new": False}
    assert both.old._store.all_leaving()[0].why == "The other workspace did not answer"
    world.off = False
    both.round()
    assert ends(both) == ("stays", "")


def test_it_lives_there_only_once_it_works_there(tmp_path):
    """Decided is not begun: until then the old home hears no `here` and keeps what it packed."""
    world = World(tmp_path, stuck=True)
    start(world)
    both = Both(world)
    for _ in range(5):
        both.round()
    assert (ends(both), world.works, world.lives) == (("settling", "here"), {"old": False, "new": False}, None)
    assert world.parts == THINGS
    world.stuck = False
    both.round()
    both.round()
    assert (ends(both), world.works, world.starts) == (("gone", "here"), {"old": False, "new": True}, 1)


def test_wherever_the_power_goes_off_one_that_was_taken_back_never_begins(tmp_path):
    """Its person looks at the new place, does not find it there, and takes it back; the new place knows nothing."""
    taken = 0
    for number in itertools.count(1):
        folder = tmp_path / str(number)
        folder.mkdir()
        world = World(folder, off_at=number)
        start(world)
        both = Both(world)
        with contextlib.suppress(PowerOffError):
            for _ in range(4):
                both.round()
        if world.acts < number:
            break
        both = Both(world)
        both.old.cut(LINK)
        [one] = both.old._store.all_leaving()
        if one.state == "settling" and not world.works["new"]:
            both.old.take_back(one.move)
            taken += 1
        for act in (both.new.go_on, lambda both=both: both.new.cut(LINK), both.new.go_on):
            act()
            assert in_one_place(world), (number, ends(both))
    assert taken > 3


@pytest.mark.parametrize("off_at", [None, 1, 2, 3, 4])
def test_one_that_could_not_begin_never_does_once_its_person_can_take_it_back(tmp_path, off_at):
    world = World(tmp_path, stuck=True)
    start(world)
    both = Both(world)
    for _ in range(5):
        both.round()
    both.old.cut(LINK)
    world.off_at = off_at and world.acts + off_at
    with contextlib.suppress(PowerOffError):
        both.new.cut(LINK)
    world.off_at = None
    both = Both(world)
    both.new.cut(LINK)
    assert ends(both) == ("settling", "never")
    [one] = both.old._store.all_leaving()
    both.old.take_back(one.move)
    world.stuck = False
    both.new.go_on()
    assert world.works == {"old": True, "new": False}


@pytest.mark.parametrize("late", [1, 2], ids=["the first question", "the one that lets it begin"])
def test_a_question_that_comes_after_it_was_taken_back_lets_it_not_begin(tmp_path, late):
    """The whole question was held up on its way, and the new place has not heard of the cut."""
    world = World(tmp_path)
    start(world)
    both = Both(world)
    asked, answer = list[MoveAsk](), both.new.answer

    def held_up(link: str, question: MoveAsk) -> MoveWord:
        if question.step == "settle":
            asked.append(question)
            if len(asked) == late:
                raise NobodyError(LOST)
        return answer(link, question)

    both.new.answer = held_up
    while len(asked) < late:
        both.round()
    both.old.cut(LINK)
    [one] = both.old._store.all_leaving()
    both.old.take_back(one.move)
    world.now += TIMEOUT
    for question in [*asked, asked[-1]]:
        answer(LINK, question)
        assert world.works == {"old": True, "new": False}


def test_one_that_took_too_long_begins_at_the_next_question(tmp_path):
    world = World(tmp_path, slow=FRESH)
    start(world)
    both = Both(world)
    while world.slow:
        both.round()
    assert (ends(both), world.works) == (("settling", "here"), {"old": False, "new": False})
    both.round()
    assert (ends(both), world.works, world.starts) == (("gone", "here"), {"old": False, "new": True}, 1)


def test_the_old_place_waits_longer_than_the_new_one_may_take():
    assert FRESH < TIMEOUT


def test_it_ends_what_it_does_before_it_goes(tmp_path):
    world = World(tmp_path, busy=2)
    start(world)
    both = Both(world)
    both.round()
    assert world.works["old"]
    assert ends(both) == ("asked", "")
    to_the_end(world)
    assert world.works == {"old": False, "new": True}


def test_no_room_there_and_it_stays(tmp_path):
    world = World(tmp_path, room=False)
    start(world)
    both = to_the_end(world)
    assert ends(both) == ("stays", "never")
    assert both.old._store.all_leaving()[0].why == "There is no room for it on that computer"
    assert world.works["old"]


@pytest.mark.parametrize("rounds", range(6))
def test_a_cut_connection_leaves_it_where_it_can_only_be(tmp_path, rounds):
    world = World(tmp_path)
    start(world)
    both = Both(world)
    for _ in range(rounds):
        both.round()
    both.old.cut(LINK)
    both.new.cut(LINK)
    assert in_one_place(world)
    assert not any(each.state == "fetching" for each in both.new._store.all_coming())


def test_after_a_cut_only_its_person_can_say_that_it_never_came(tmp_path):
    world = World(tmp_path)
    start(world)
    both = Both(world)
    world.off = True  # it is packed, and nothing of it came over
    both.round()
    [one] = both.old._store.all_leaving()
    both.old._store.let_decide(one.move, world.now)
    both.old.cut(LINK)
    both.new.cut(LINK)
    assert world.works == {"old": False, "new": False}
    both.old.take_back(one.move)
    assert world.works == {"old": True, "new": False}
    with pytest.raises(HeinzelError):
        both.old.take_back(one.move)


def test_one_that_never_came_whole_is_given_up_after_two_weeks(tmp_path):
    world = World(tmp_path)
    side = Both(world).new
    asked = MoveAsk(step="offer", move="move-" + "2" * 32, heinzel=HELMI, sealed="a" * 64, size=len(THINGS))
    assert side.answer(LINK, asked).word == "wait"
    world.now += GONE_BY + 1
    side.go_on()
    assert side.answer(LINK, asked).word == "never"


@pytest.mark.parametrize(
    "other",
    [{"connection": "ws-" + "2" * 32}, {"heinzel": THERE}, {"sealed": "b" * 64}, {"size": 5}, {"sealed": None}],
    ids=["another workspace", "another Heinzel", "other things", "another size", "no hash"],
)
def test_nobody_else_and_nothing_else_comes_by_a_move(tmp_path, other):
    world = World(tmp_path)
    start(world)
    both = Both(world)
    both.round()
    [one] = both.old._store.all_leaving()
    asked = {"step": "settle", "move": one.move, "heinzel": HELMI, "sealed": "a" * 64, "size": len(THINGS)}
    link = other.get("connection", LINK)
    word = both.new.answer(link, MoveAsk(**{**asked, **{k: v for k, v in other.items() if k != "connection"}}))
    assert word.word == "never"
    assert not world.works["new"]
    to_the_end(world)
    assert in_one_place(world)


def test_the_old_side_gives_its_things_to_nobody_else(tmp_path):
    world = World(tmp_path)
    start(world)
    both = Both(world)
    asked = MoveAsk(step="bring", move=both.old._store.all_leaving()[0].move, heinzel=HELMI)
    assert both.old.bring(LINK, asked) == MoveWord(word="wait")  # it still works here
    world.off = True
    both.round()
    assert both.old.bring(LINK, asked).piece
    assert both.old.bring("ws-" + "2" * 32, asked).word == "never"
    assert both.old.bring(LINK, asked.model_copy(update={"heinzel": THERE})).word == "never"
    assert both.old.bring(LINK, asked.model_copy(update={"move": "move-" + "9" * 32})).word == "never"
    to_the_end(world)

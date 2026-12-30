"""A Heinzel that is retired at its new home before its places have gone there (ADR 0267)."""

import errno
import os
from pathlib import Path

import pytest

from heinzel.modules.heinzel import _move_places
from heinzel.modules.heinzel._between_models import MOST_PEOPLE
from heinzel.modules.heinzel._move_between import Moves
from heinzel.modules.heinzel._move_operations import Removals
from tests.unit.modules.heinzel_between_support import two  # noqa: F401
from tests.unit.modules.heinzel_moves_places_door_test import ask, busy, carried, until_handed
from tests.unit.modules.heinzel_moves_places_later_test import HOME, STAYED, Waits, waits  # noqa: F401
from tests.unit.modules.heinzel_moves_places_test import Traveller, helmi, name_it, named, near  # noqa: F401
from tests.unit.modules.made_up_devices import LISBON

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]
DAY = 86_400


def retire(waits: Waits, *, on: bool = True) -> None:  # noqa: F811
    with waits.birch.user.local("web-session"):
        waits.birch.sessions.retire(waits.helmi.helmi, ("a" if on else "b") * 32, retired=on)


def nobody_there(waits: Waits) -> None:  # noqa: F811
    with waits.larch.between.as_owner(waits.larch.connection.id):
        waits.helmi.moves["larch"].silent(waits.larch.connection)


def restart_sender(person: Traveller) -> None:
    side = person.larch
    side.moves = Moves(side.kernel, person.two.clock)
    person.moves["larch"] = side.moves
    side.start()
    side.removals = Removals(side.kernel, side.sessions, side.between, side.moves)


@pytest.mark.parametrize("restart", [False, True])
@pytest.mark.parametrize("away", [False, True])
def test_after_expiry_clock_correction(waits: Waits, restart, away):  # noqa: F811
    retire(waits)
    waits.two.rounds()
    [one] = waits.helmi.moves["larch"]._offers.waiting(waits.larch.connection.id)
    waits.two.clock.now = one.changed + DAY
    if away:
        nobody_there(waits)
    else:
        waits.two.rounds()
    assert not waits.helmi.handed
    assert waits.helmi.says(waits.larch) == HOME
    waits.two.clock.later(-300)
    if restart:
        restart_sender(waits.helmi)
    retire(waits, on=False)
    waits.larch.between.rounds.nudge()
    waits.two.rounds()
    assert waits.two.clock() < one.changed + DAY
    assert not waits.helmi.handed
    assert named(waits.birch) == {}
    assert waits.helmi.says(waits.larch) == STAYED


def test_retired_and_restored_within_the_day_it_gets_them(waits: Waits):  # noqa: F811
    retire(waits)
    waits.two.rounds()
    assert waits.helmi.handed == []
    retire(waits, on=False)
    waits.two.rounds()
    assert named(waits.birch) == {"home": LISBON}


def test_a_failed_expiry_write_is_retried_after_clock_correction(waits: Waits, monkeypatch):  # noqa: F811
    def full(_move):
        raise OSError

    retire(waits)
    sender = waits.helmi.moves["larch"]
    [one] = sender._offers.waiting(waits.larch.connection.id)
    with monkeypatch.context() as patch:
        patch.setattr(sender.places_told, "expire", full)
        waits.two.clock.now = one.changed + DAY
        waits.two.rounds()
    waits.two.clock.later(-600)
    waits.two.rounds()
    restart_sender(waits.helmi)
    retire(waits, on=False)
    waits.two.rounds()
    assert waits.two.clock() < one.changed + DAY
    assert not waits.helmi.handed
    assert waits.helmi.says(waits.larch) == STAYED


@pytest.mark.parametrize("restart", [False, True])
def test_full_then_restart(waits: Waits, monkeypatch, restart):  # noqa: F811
    retire(waits)
    [one] = waits.helmi.moves["larch"]._offers.waiting(waits.larch.connection.id)
    touched = []
    original = Path.touch

    def full(self, *args, **kwargs):
        if self.name == one.move + ".expired":
            touched.append(1)
            raise OSError(errno.ENOSPC, "no space")
        return original(self, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(Path, "touch", full)
        waits.two.clock.now = one.changed + DAY
        waits.two.rounds()
        assert touched
        assert not waits.helmi.handed
    waits.two.clock.later(-300)
    if restart:
        restart_sender(waits.helmi)
    retire(waits, on=False)
    waits.larch.between.rounds.nudge()
    waits.two.rounds()
    assert waits.two.clock() < one.changed + DAY
    assert not waits.helmi.handed
    assert named(waits.birch) == {}
    assert waits.helmi.says(waits.larch) == STAYED


@pytest.mark.parametrize("fail", [False, True])
def test_settled_read_error(waits: Waits, monkeypatch, fail):  # noqa: F811
    link = waits.larch.connection.id
    [one] = waits.helmi.moves["larch"]._offers.waiting(link)
    waits.larch.between.store.allow(link, "heinzels", on=False)
    waits.two.rounds()
    assert waits.helmi.says(waits.larch) == STAYED
    waits.larch.between.store.allow(link, "heinzels", on=True)
    restart_sender(waits.helmi)
    errors = []

    def inject(original):
        def check(path, *args, **kwargs):
            if fail and str(path).endswith(one.move + ".told"):
                errors.append(original)
                raise OSError(errno.EIO, "I/O error")
            return original(path, *args, **kwargs)

        return check

    original = os.lstat
    with monkeypatch.context() as patch:
        patch.setattr(os, "lstat", inject(os.lstat))
        patch.setattr(os, "stat", inject(os.stat))
        waits.larch.between.rounds.nudge()
        waits.two.rounds()
        assert not waits.helmi.handed
        assert fail == (original in errors)
        assert waits.helmi.moves["larch"].places_told.done(one.move)
    assert named(waits.birch) == {}
    assert waits.helmi.says(waits.larch) == STAYED


@pytest.mark.parametrize(("wall", "steady", "delay"), [(61, 0, 0), (0, 61, 0), (0, -1, 0), (0, 0, DAY - 300)])
def test_a_crash_retry_needs_both_clocks(helmi: Traveller, monkeypatch, wall, steady, delay):  # noqa: F811
    helmi.task(near(name_it(helmi.larch, "home", LISBON)))
    monkeypatch.setattr(helmi.moves["larch"]._offers, "_steady", lambda: 100.0)
    with monkeypatch.context() as patch:
        patch.setattr(helmi.moves["birch"], "take_places", busy(1_000, None))
        until_handed(helmi)
    helmi.two.cable.sent.clear()
    helmi.two.clock.later(wall)
    restart_sender(helmi)
    monkeypatch.setattr(helmi.moves["larch"]._offers, "_steady", lambda: 100.0 + steady)
    helmi.two.clock.later(delay)
    helmi.two.rounds()
    assert not helmi.handed
    assert named(helmi.birch) == {}
    assert helmi.says(helmi.larch) == STAYED


def test_retired_for_longer_it_is_said_that_they_stayed_once_it_is_back(waits: Waits):  # noqa: F811
    retire(waits)
    waits.two.clock.later(DAY)
    waits.two.rounds()
    assert waits.helmi.says(waits.larch) == HOME, "it may be deleted there, too: then nothing is missing"
    retire(waits, on=False)
    waits.two.rounds()
    assert waits.helmi.handed == []
    assert waits.helmi.says(waits.larch) == STAYED


def test_the_same_when_the_other_one_was_away_at_the_end_of_the_day(waits: Waits):  # noqa: F811
    retire(waits)
    waits.two.rounds()
    waits.two.clock.later(DAY)
    nobody_there(waits)
    assert waits.helmi.says(waits.larch) == HOME
    retire(waits, on=False)
    waits.two.rounds()
    assert waits.helmi.says(waits.larch) == STAYED


@pytest.mark.parametrize("away", [False, True])
def test_nobody_is_asked_to_hurry_after_the_day(waits: Waits, monkeypatch, away):  # noqa: F811
    with monkeypatch.context() as patch:
        patch.setattr("heinzel.modules.heinzel._move_offers.POINTS", "nothing")
        patch.setattr("heinzel.modules.heinzel._move_offers.NAMES", "nothing")
        waits.two.rounds()
    assert "within a day" in waits.helmi.says(waits.larch)
    retire(waits)
    waits.two.rounds()
    waits.two.clock.later(DAY)
    if away:
        nobody_there(waits)
    else:
        waits.two.rounds()
    assert waits.helmi.says(waits.larch) == HOME


def test_after_a_week_nothing_waits_for_it(waits: Waits):  # noqa: F811
    retire(waits)
    waits.two.clock.later(7 * DAY)
    waits.two.rounds()
    assert not waits.helmi.moves["larch"].places_wait(waits.larch.connection.id)
    assert waits.helmi.handed == []


@pytest.mark.parametrize("full", [False, True])
def test_full_before_first_attempt(helmi: Traveller, monkeypatch, full):  # noqa: F811
    helmi.task(near(name_it(helmi.larch, "home", LISBON)))
    original = Path.touch
    tried = set()

    def no_room(self, *args, **kwargs):
        if self.suffix == ".offered" or (full and self.suffix == ".expired"):
            tried.add(self.suffix)
            raise OSError(errno.ENOSPC, "no space")
        return original(self, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(Path, "touch", no_room)
        helmi.go()
        assert helmi.places() == ["birch"]
        assert not helmi.handed
        assert ".offered" in tried
        [one] = helmi.moves["larch"]._offers.waiting(helmi.larch.connection.id)
        with helmi.birch.user.local("web-session"):
            helmi.birch.sessions.retire(helmi.helmi, "a" * 32, retired=True)
        helmi.two.clock.now = one.changed + DAY
        helmi.two.rounds()
        assert (".expired" in tried) == full
        assert not helmi.handed
    helmi.two.clock.later(-300)
    restart_sender(helmi)
    with helmi.birch.user.local("web-session"):
        helmi.birch.sessions.retire(helmi.helmi, "b" * 32, retired=False)
    helmi.larch.between.rounds.nudge()
    helmi.two.rounds()
    assert helmi.two.clock() < one.changed + DAY
    assert named(helmi.birch) == {}
    assert not helmi.handed
    assert helmi.says(helmi.larch) == STAYED


@pytest.mark.parametrize(("bad", "also"), [(False, ""), (True, ""), (True, "touch"), (True, "replace")])
def test_error_on_retry_unlink_soon(helmi: Traveller, monkeypatch, bad, also):  # noqa: F811
    helmi.task(near(name_it(helmi.larch, "home", LISBON)))
    monkeypatch.setattr(helmi.moves["larch"]._offers, "_steady", lambda: 100.0)
    with monkeypatch.context() as patch:
        patch.setattr(helmi.moves["birch"], "take_places", busy(1_000, None))
        until_handed(helmi)
    helmi.two.cable.sent.clear()
    [one] = helmi.moves["larch"]._offers.waiting(helmi.larch.connection.id)
    with helmi.birch.user.local("web-session"):
        helmi.birch.sessions.retire(helmi.helmi, "a" * 32, retired=True)
    errors = set()

    def fail(method, suffix):
        original = getattr(Path, method)

        def io(self, *args, **kwargs):
            if self.name == one.move + suffix:
                errors.add(method)
                raise OSError(errno.EIO, "I/O error")
            return original(self, *args, **kwargs)

        return io

    now = helmi.two.clock()
    assert now - one.changed < 59
    with monkeypatch.context() as patch:
        if bad:
            patch.setattr(Path, "unlink", fail("unlink", ".retry"))
        if also:
            patch.setattr(Path, also, fail(also, ".expired" if also == "touch" else ".retry"))
        helmi.two.clock.now = one.changed + DAY
        helmi.two.rounds()
        assert bad == ("unlink" in errors)
        assert not also or also in errors
    helmi.two.clock.now = now + 1
    restart_sender(helmi)
    monkeypatch.setattr(helmi.moves["larch"]._offers, "_steady", lambda: 105.0)
    with helmi.birch.user.local("web-session"):
        helmi.birch.sessions.retire(helmi.helmi, "b" * 32, retired=False)
    helmi.larch.between.rounds.nudge()
    helmi.two.rounds()
    assert named(helmi.birch) == {}
    assert not helmi.handed
    assert helmi.says(helmi.larch) == STAYED


@pytest.mark.parametrize("restart", [False, True])
def test_cannot_save_the_first_attempt(helmi: Traveller, monkeypatch, restart):  # noqa: F811
    helmi.task(near(name_it(helmi.larch, "home", LISBON)))
    original = _move_places._write
    failed = []

    def full(path, text):
        if path.suffix == ".retry":
            failed.append(1)
            raise OSError(errno.ENOSPC, "no space")
        return original(path, text)

    with monkeypatch.context() as patch:
        patch.setattr(_move_places, "_write", full)
        patch.setattr(Moves, "offer_places", lambda *_: None)
        helmi.go()
        assert failed
        assert helmi.places() == ["birch"]
        assert not helmi.handed
    if restart:
        restart_sender(helmi)
    helmi.larch.between.rounds.nudge()
    helmi.two.rounds()
    assert named(helmi.birch) == ({} if restart else {"home": LISBON})
    assert helmi.says(helmi.larch) == (STAYED if restart else HOME)


def test_damaged_retry_cannot_open_an_offer(tmp_path):
    told = _move_places.PlacesTold(tmp_path)
    told.departed("move")
    (tmp_path / "move.retry").write_text("damaged")
    assert not told.begin("move", (10.0, 70.0))


@pytest.mark.parametrize("kind", ["first", "retry"])
@pytest.mark.parametrize("outage", [False, True])
def test_read_only_at_expiry(helmi: Traveller, monkeypatch, kind, outage):  # noqa: F811
    helmi.task(near(name_it(helmi.larch, "home", LISBON)))
    monkeypatch.setattr(helmi.moves["larch"]._offers, "_steady", lambda: 100.0)
    with monkeypatch.context() as patch:
        if kind == "first":
            real = Path.unlink

            def unavailable(self, *args, **kwargs):
                if self.suffix == ".retry":
                    raise OSError(errno.EROFS, "read-only")
                return real(self, *args, **kwargs)

            patch.setattr(Path, "unlink", unavailable)
            helmi.go()
            assert not helmi.handed
        else:
            patch.setattr(helmi.moves["birch"], "take_places", busy(1_000, None))
            until_handed(helmi)
    helmi.two.cable.sent.clear()
    [one] = helmi.moves["larch"]._offers.waiting(helmi.larch.connection.id)
    with helmi.birch.user.local("web-session"):
        helmi.birch.sessions.retire(helmi.helmi, "a" * 32, retired=True)
    failed = set()

    def deny(method, suffix):
        real = getattr(Path, method)

        def io(self, *args, **kwargs):
            if self.name == one.move + suffix:
                failed.add(method)
                raise OSError(errno.EROFS, "read-only")
            return real(self, *args, **kwargs)

        return io

    with monkeypatch.context() as patch:
        if outage:
            for op, suffix in (("unlink", ".retry"), ("replace", ".retry"), ("touch", ".expired")):
                patch.setattr(Path, op, deny(op, suffix))
        helmi.two.clock.now = one.changed + DAY
        helmi.two.rounds()
        assert failed == ({"unlink", "replace", "touch"} if outage else set())
        assert not helmi.handed
    helmi.two.clock.now = one.changed + (DAY - 300 if kind == "first" else 10)
    restart_sender(helmi)
    monkeypatch.setattr(helmi.moves["larch"]._offers, "_steady", lambda: 5.0 if kind == "first" else 105.0)
    with helmi.birch.user.local("web-session"):
        helmi.birch.sessions.retire(helmi.helmi, "b" * 32, retired=False)
    helmi.larch.between.rounds.nudge()
    helmi.two.rounds()
    assert (len(helmi.handed), len(named(helmi.birch))) == (0, 0)
    assert helmi.says(helmi.larch) == STAYED


@pytest.mark.parametrize("kind", ["first", "retry"])
def test_a_new_process_cannot_use_an_old_record(helmi: Traveller, monkeypatch, kind):  # noqa: F811
    helmi.task(near(name_it(helmi.larch, "home", LISBON)))
    with monkeypatch.context() as patch:
        if kind == "first":
            patch.setattr(Moves, "offer_places", lambda *_: None)
            helmi.go()
            assert not helmi.handed
        else:
            patch.setattr(helmi.moves["birch"], "take_places", busy(1_000, None))
            until_handed(helmi)
    helmi.two.cable.sent.clear()
    [one] = helmi.moves["larch"]._offers.waiting(helmi.larch.connection.id)
    assert (helmi.moves["larch"].store.folder / f"{one.move}.retry").is_file()
    other = os.getpid() + 1
    monkeypatch.setattr(os, "getpid", lambda: other)
    restart_sender(helmi)
    helmi.larch.between.rounds.nudge()
    helmi.two.rounds()
    assert not helmi.handed
    assert named(helmi.birch) == {}
    assert helmi.says(helmi.larch) == STAYED


@pytest.mark.parametrize("elapsed", [-1, DAY])
def test_an_invalid_monotonic_age_closes_the_first_attempt(tmp_path, monkeypatch, elapsed):
    told = _move_places.PlacesTold(tmp_path)
    monkeypatch.setattr(_move_places, "monotonic", lambda: 100.0)
    told.departed("move")
    monkeypatch.setattr(_move_places, "monotonic", lambda: 100.0 + elapsed)
    assert not told.begin("move", None)
    monkeypatch.setattr(_move_places, "monotonic", lambda: 105.0)
    assert not told.begin("move", None)


@pytest.mark.parametrize("count", [MOST_PEOPLE - 1, MOST_PEOPLE])
def test_retired_absent_from_greeting(waits: Waits, monkeypatch, count):  # noqa: F811
    retire(waits)
    others = [f"hz-{n:026d}" for n in range(count)]
    with monkeypatch.context() as patch:
        patch.setattr(waits.birch.between, "people", lambda _: [])
        patch.setattr(waits.birch.between, "nameless", lambda _: others)
        waits.two.rounds()
    sent = len(waits.points())
    assert named(waits.birch) == {}
    retire(waits, on=False)
    waits.larch.between.rounds.nudge()
    waits.two.rounds()
    assert (sent, len(named(waits.birch))) == (0, 1)


@pytest.mark.parametrize("retired", [False, True])
def test_receiver_checks_retirement(waits: Waits, retired):  # noqa: F811
    if retired:
        retire(waits)
    ask(waits.helmi, carried(waits.home))
    assert len(named(waits.birch)) == (0 if retired else 1)


@pytest.mark.parametrize("retired", [False, True])
def test_retired_before_delivery(waits: Waits, monkeypatch, retired):  # noqa: F811
    cable = waits.two.cable
    real = cable.ask
    seen = []

    def deliver(address, door, headers, body):
        if door == "places" and not seen:
            seen.append(1)
            if retired:
                retire(waits)
        return real(address, door, headers, body)

    monkeypatch.setattr(cable, "ask", deliver)
    waits.two.rounds()
    assert seen
    assert len(named(waits.birch)) == (0 if retired else 1)
    if retired:
        retire(waits, on=False)
        waits.larch.between.rounds.nudge()
        waits.two.rounds()
        assert len(named(waits.birch)) == 1


@pytest.mark.parametrize("answer", ["silent", "gone", "switched off", "names"])
def test_a_short_greeting_needs_a_fresh_yes(waits: Waits, monkeypatch, answer):  # noqa: F811
    others = [f"hz-{n:026d}" for n in range(MOST_PEOPLE)]
    monkeypatch.setattr(waits.birch.between, "people", lambda _: [])
    monkeypatch.setattr(waits.birch.between, "nameless", lambda _: others)
    seen = []

    def reply(_link, asked):
        seen.append(asked)
        if answer == "silent":
            return _move_places.PlacesWord()
        if answer == "switched off":
            waits.larch.between.store.allow(waits.larch.connection.id, "heinzels", on=False)
        return _move_places.PlacesWord(active=True, lives=answer != "gone", points=answer != "names")

    monkeypatch.setattr(waits.helmi.moves["birch"], "take_places", reply)
    waits.two.rounds()
    assert seen
    assert not seen[0].names
    assert all(not request.places for request in seen)
    assert [request.names for request in seen if request.names] == ([{waits.home: "home"}] if answer == "names" else [])
    if answer == "switched off":
        assert waits.helmi.says(waits.larch) == STAYED

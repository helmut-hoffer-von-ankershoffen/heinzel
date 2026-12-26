"""The daemon makes up for the proof an update owes, also with automatic updates off: nobody else would ask then."""

import threading
from datetime import UTC, datetime, timedelta

import pytest

from heinzel.kernel import OperationLet, Settings
from heinzel.modules.system.daemon import _owed_proof
from heinzel.modules.system.daemon._owed_proof import MODULE, OPERATION, START_TRIES, OwedProof
from heinzel.modules.system.updater._left_proof import LeftProof, write_left_proof
from heinzel.modules.system.updater._update import UpdateService
from heinzel.services.install._unsettled import UNPROVEN
from heinzel.testing import scaled

pytestmark = pytest.mark.unit
NOW = datetime(2026, 12, 23, 0, 27, tzinfo=UTC)
MINUTE = timedelta(minutes=1)


class Clock:
    now = NOW

    def __call__(self):
        return self.now


@pytest.fixture
def daemon(make_kernel, tmp_path, monkeypatch):
    """The keeper beside a kernel with automatic updates and update checks off; `asked` has when the proof was asked."""
    state = tmp_path / "state"
    state.mkdir()
    settings = Settings(state_dir=state, cache_dir=tmp_path / "cache", auto_update=False, update_check=False)
    kernel, clock, asked, holds = make_kernel(builtins=True, settings_=settings), Clock(), [], [False]

    def prove_left(_service, _now):
        asked.append(clock.now)
        if holds[0]:
            write_left_proof(state, None)
        return holds[0]

    monkeypatch.setattr(UpdateService, "prove_left", prove_left)
    keeper = OwedProof(kernel, state, clock)

    def look(minutes=0):
        clock.now += minutes * MINUTE
        keeper.look()
        if keeper._thread is not None:
            keeper._thread.join(scaled(10))

    look.keeper = keeper
    return state, look, asked, holds


def test_the_proof_is_asked_for_every_hour_until_it_holds_with_automatic_updates_off(daemon):
    state, look, asked, holds = daemon
    look()
    assert asked == []  # nothing is owed
    write_left_proof(state, LeftProof("0.4.0"))
    for _ in range(125):
        look(minutes=1)
    assert asked == [NOW + MINUTE, NOW + 61 * MINUTE, NOW + 121 * MINUTE]
    holds[0] = True
    for _ in range(300):
        look(minutes=1)
    assert len(asked) == 4
    assert not (state / UNPROVEN).exists()
    write_left_proof(state, LeftProof("0.5.0"))  # the next update that owes one doesn't wait for the hour of the last
    look()
    assert len(asked) == 5


def test_a_start_of_the_service_asks_once_though_nothing_is_owed(daemon):
    state, look, asked, holds = daemon
    look.keeper._starts, holds[0] = START_TRIES, None
    for _ in range(125):
        look(minutes=1)
    assert asked == [NOW + MINUTE]
    write_left_proof(state, LeftProof("0.4.0"))
    look()
    assert len(asked) == 2  # the hour counts for a proof that is owed, not for the start


def test_a_start_asks_a_few_times_while_nobody_can_tell(daemon):
    """Another change held the tool, or something wrote into it: the only look of this start is not spent on that."""
    _, look, asked, holds = daemon
    look.keeper._starts, holds[0] = START_TRIES, False
    for _ in range(125):
        look(minutes=1)
    assert asked == [NOW + (1 + 5 * n) * MINUTE for n in range(START_TRIES)]
    look.keeper._starts = START_TRIES
    look()
    holds[0] = None  # the next one gets an answer
    for _ in range(125):
        look(minutes=1)
    assert len(asked) == START_TRIES + 2


def test_only_a_start_asks_by_itself(tmp_path):
    assert OwedProof(None, tmp_path, Clock())._starts == 0
    assert OwedProof(None, tmp_path, Clock(), starts=True)._starts == START_TRIES


def test_the_end_of_the_service_waits_for_a_look_that_runs(monkeypatch, tmp_path):
    """Ended while it records, it would leave a change half way that nothing may finish by itself."""
    begun, release, recorded = threading.Event(), threading.Event(), []

    def slow(_self):
        begun.set()
        release.wait(scaled(10))
        recorded.append(1)

    monkeypatch.setattr(OwedProof, "_ask", slow)
    keeper = OwedProof(None, tmp_path, Clock(), starts=True)
    keeper.finish()  # nothing runs yet
    keeper.look()
    assert begun.wait(scaled(10))
    keeper.finish(0.01)
    assert recorded == []  # it waits only so long
    threading.Timer(0.05, release.set).start()
    keeper.finish(scaled(10))
    assert recorded == [1]


def test_a_change_that_ended_half_way_is_finished_at_once_and_tried_every_few_minutes(daemon):
    state, look, asked, _ = daemon
    left = [True]
    keeper = look.keeper
    keeper._left = lambda: left[0]
    look()
    assert asked == [NOW]
    for _ in range(11):
        look(minutes=1)
    assert asked == [NOW, NOW + 5 * MINUTE, NOW + 10 * MINUTE]
    left[0] = False  # finished; nothing is owed either
    for _ in range(120):
        look(minutes=1)
    assert len(asked) == 3
    write_left_proof(state, LeftProof("0.4.0"))
    left[0] = True
    look()
    left[0] = False
    assert len(asked) == 4
    for _ in range(59):
        look(minutes=1)
    assert len(asked) == 4  # the proof alone waits its hour


def test_the_jobs_wait_only_for_a_change_that_is_being_finished(monkeypatch, tmp_path):
    begun, release = threading.Event(), threading.Event()

    def slow(_self):
        begun.set()
        release.wait(scaled(10))

    monkeypatch.setattr(OwedProof, "_ask", slow)
    (tmp_path / UNPROVEN).write_text("{}")
    assert OwedProof(None, tmp_path, Clock()).look() is False  # only a proof
    left = [True]
    keeper = OwedProof(None, tmp_path, Clock(), lambda: left[0])
    begun.clear()
    assert keeper.look() is True
    assert begun.wait(scaled(10))
    left[0] = False
    assert keeper.look() is True  # it still runs
    release.set()
    keeper._thread.join(scaled(10))
    assert keeper.look() is False


def test_a_try_that_fails_or_takes_long_stops_no_job_and_is_not_doubled(daemon, monkeypatch):
    state, _, _, _ = daemon
    write_left_proof(state, LeftProof("0.4.0"))
    begun, release, tries = threading.Event(), threading.Event(), []

    def slow(_self):
        tries.append(1)
        begun.set()
        release.wait(scaled(10))

    monkeypatch.setattr(OwedProof, "_ask", slow)
    clock = Clock()
    keeper = OwedProof(None, state, clock)
    keeper.look()  # returns at once
    assert begun.wait(scaled(10))
    clock.now += timedelta(hours=2)
    keeper.look()
    assert tries == [1]
    release.set()
    keeper._thread.join(scaled(10))


def test_an_error_is_logged_and_nothing_more(caplog, tmp_path):
    class Broken:
        def lets(self, _kind):
            raise RuntimeError("no such thing")  # noqa: EM101, TRY003 - a stand-in

    (tmp_path / UNPROVEN).write_text("{}")
    keeper = OwedProof(Broken(), tmp_path, Clock())
    keeper.look()
    keeper._thread.join(scaled(10))
    assert "daemon.owed_proof.failed" in caplog.text


def test_the_operation_it_asks_for_is_there(make_kernel):
    names = [(record.qualname, let.name) for record, let in make_kernel(builtins=True).lets(OperationLet)]
    assert names.count((MODULE, OPERATION)) == 1
    assert timedelta(hours=1) == _owed_proof.EVERY

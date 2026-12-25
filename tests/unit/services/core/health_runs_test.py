"""A health check that never comes back costs one thread and one wait, however often anybody looks."""

import logging
import threading
from collections.abc import Callable
from concurrent.futures import Future

import pytest

from heinzel import Check, Config, CurrentUser, HeinzelError, Kernel, Module, Status
from heinzel.kernel import CapabilityView, ModuleRecord, Origin
from heinzel.kernel._logging import record_fields
from heinzel.modules.system import doctor as doctor_module
from heinzel.modules.system.connector import ConnectorService, SignIns
from heinzel.modules.system.doctor import _looks
from heinzel.services.core import _health_runs
from heinzel.services.core._health_runs import HealthLook, end_in_time
from heinzel.testing import scaled

pytestmark = pytest.mark.unit

LOOKS = 30
FINE = [Check(name="look", status=Status.UP, detail="fine")]


class Stuck:
    """A health check that does not come back until it is let go, and counts how often it was started."""

    def __init__(self) -> None:
        self.began = threading.Semaphore(0)
        self.go = threading.Event()
        self.count = 0

    def __call__(self) -> list[Check]:
        self.count += 1
        self.began.release()
        self.go.wait()
        return FINE


@pytest.fixture
def stuck():
    check = Stuck()
    yield check
    check.go.set()


@pytest.fixture
def late(monkeypatch) -> set[str]:
    """The modules whose check has had its time: said by the test, so a busy machine makes nobody late."""
    names: set[str] = set()
    monkeypatch.setattr(_health_runs._Errand, "_patience", lambda _errand: 0.02)  # how often the asker looks up
    monkeypatch.setattr(_health_runs._Run, "left", lambda run, _limit: 0.0 if run.owner in names else scaled(10))
    return names


def module(name: str, check: Callable[..., list[Check]]) -> Module:
    made = Module(name, "Has a health check.")
    made.health(check)
    return made


def fine() -> list[Check]:
    return FINE


def asked[T](ask: Callable[..., T], *args: object) -> T:
    """What `ask` answers, in a daemon thread: one that never comes back fails the test and can't hold the run."""
    answer: Future[T] = Future()

    def run() -> None:
        try:
            answer.set_result(ask(*args))
        except BaseException as exc:  # noqa: BLE001 - handed to the one who waits
            answer.set_exception(exc)

    threading.Thread(target=run, daemon=True).start()
    return answer.result(scaled(20))


def threads(at_most: int) -> list[threading.Thread]:
    """The threads of health checks, once those that only have to end are gone."""
    pause = threading.Event()
    for _ in range(500):
        left = [thread for thread in threading.enumerate() if thread.name == "hz-health"]
        if len(left) <= at_most:
            break
        pause.wait(scaled(0.01))
    return left


def doctor(kernel: Kernel) -> dict[str, Check]:
    return {name: checks[0] for name, checks in asked(doctor_module.doctor, kernel).checks.items()}


def test_a_check_that_never_answers_costs_one_thread_and_is_named_every_time(make_kernel, stuck, late, caplog):
    late.add("hangs")
    kernel = make_kernel(first=module("first", fine), hangs=module("hangs", stuck), last=module("last", fine))
    before = len(threads(0))
    with caplog.at_level(logging.INFO):
        for _ in range(LOOKS):
            found = doctor(kernel)
            assert list(found) == ["first", "hangs", "last"]
            assert (found["first"].status, found["last"].status) == (Status.UP, Status.UP)
            assert found["hangs"].status is Status.DEGRADED
            assert found["hangs"].detail.startswith("The health check of hangs has not answered since ")
    assert stuck.began.acquire(timeout=scaled(10))
    assert stuck.count == 1
    left_over = threads(before + 1)
    assert len(left_over) == before + 1
    assert all(thread.daemon for thread in left_over)  # Python doesn't wait for one at its end
    left = [record_fields(r) for r in caplog.records if getattr(r, "event", "") == "health.check.left"]
    assert [fields["owner"] for fields in left] == ["hangs"]  # once, not with every look


def test_once_it_comes_back_the_next_look_runs_it_as_usual(make_kernel, stuck, late):
    late.add("hangs")
    kernel = make_kernel(hangs=module("hangs", stuck))
    before = len(threads(0))
    for _ in range(2):
        assert doctor(kernel)["hangs"].status is Status.DEGRADED
    stuck.go.set()
    assert len(threads(before)) == before
    late.clear()
    assert doctor(kernel)["hangs"] == FINE[0]
    assert stuck.count == 2


def test_several_that_hang_are_all_named_and_nobody_else_is_lost(make_kernel, stuck, late):
    late.update({"one", "two"})
    other = Stuck()
    kernel = make_kernel(
        a=module("a", fine),
        one=module("one", stuck),
        b=module("b", fine),
        two=module("two", other),
        c=module("c", fine),
    )
    try:
        for _ in range(3):
            found = doctor(kernel)
            assert [name for name, check in found.items() if check.status is Status.UP] == ["a", "b", "c"]
        assert stuck.began.acquire(timeout=scaled(10))
        assert other.began.acquire(timeout=scaled(10))
        assert (stuck.count, other.count) == (1, 1)
    finally:
        other.go.set()


def test_the_time_counts_from_the_start_of_the_check(make_kernel, stuck, monkeypatch):
    """With the real clock: nobody waits again for a check that has had its time."""
    monkeypatch.setattr(_health_runs, "LIMIT", scaled(0.3))
    kernel = make_kernel(hangs=module("hangs", stuck))
    waits: list[float] = []
    real = _health_runs._Run.left

    def left(run: _health_runs._Run, limit: float) -> float:
        waits.append(real(run, limit))
        return waits[-1]

    monkeypatch.setattr(_health_runs._Run, "left", left)
    assert doctor(kernel)["hangs"].status is Status.DEGRADED
    assert max(waits) <= scaled(0.3)
    waits.clear()
    assert doctor(kernel)["hangs"].status is Status.DEGRADED
    assert waits == [0.0]


def test_each_wait_in_vain_halves_the_time_of_those_after_it_and_a_known_one_costs_nothing(make_kernel, late):
    names = [f"m{number}" for number in range(6)]
    late.update(names)
    checks = {name: Stuck() for name in names}
    kernel = make_kernel(**{name: module(name, check) for name, check in checks.items()})
    records = {record.qualname: record for record in kernel.modules}
    look, again = HealthLook(kernel), HealthLook(kernel)
    look._limit = again._limit = 8 * _health_runs.LEAST
    limits = []
    try:
        for name in names:
            asked(look.ask, [(records[name], checks[name])])
            limits.append(look._limit / _health_runs.LEAST)
            asked(again.ask, [(records[name], checks[name])])
        assert limits == [4, 2, 1, 1, 1, 1]
        assert again._limit == 8 * _health_runs.LEAST
    finally:
        for check in checks.values():
            check.go.set()


def test_a_check_somebody_else_started_is_waited_for_and_then_asked_again(make_kernel, stuck, late):
    """Its answer may be older than what this asker changed, and may say less or more than this asker may read."""
    kernel = make_kernel(slow=module("slow", stuck))
    [record] = kernel.modules
    first, second = Future[list[Check]](), Future[list[Check]]()

    def ask(answer: Future[list[Check]]) -> None:
        [found] = HealthLook(kernel).ask([(record, stuck)])
        answer.set_result(found if isinstance(found, list) else [])

    threading.Thread(target=ask, args=(first,), daemon=True).start()
    assert stuck.began.acquire(timeout=scaled(10))
    threading.Thread(target=ask, args=(second,), daemon=True).start()
    assert not stuck.began.acquire(timeout=scaled(0.1))  # not beside the first
    stuck.go.set()
    assert (first.result(scaled(10)), second.result(scaled(10)), stuck.count) == (FINE, FINE, 2)


def test_an_exit_in_a_check_reaches_the_asker_and_the_next_look_works(make_kernel):
    codes = [3]

    def check() -> list[Check]:
        if codes:
            raise SystemExit(codes.pop())
        return FINE

    kernel = make_kernel(ends=module("ends", check))
    with pytest.raises(SystemExit):
        asked(doctor_module.doctor, kernel)
    assert doctor(kernel)["ends"] == FINE[0]


def test_an_answer_of_a_check_left_behind_changes_no_later_look(make_kernel, stuck, late):
    """The thread that was left comes back while its look is still at work with the next check."""
    late.add("hangs")
    other = Stuck()
    kernel = make_kernel(hangs=module("hangs", stuck), slow=module("slow", other), last=module("last", fine))
    answer = Future[dict[str, Check]]()
    threading.Thread(target=lambda: answer.set_result(doctor(kernel)), daemon=True).start()
    try:
        assert other.began.acquire(timeout=scaled(10))
        stuck.go.set()
        assert len(threads(1)) >= 1
    finally:
        other.go.set()
    found = answer.result(scaled(10))
    assert [check.status for check in found.values()] == [Status.DEGRADED, Status.UP, Status.UP]
    assert other.count == 1


def test_a_check_that_asks_the_doctor_from_its_own_thread_is_started_once_and_gets_an_answer(make_kernel, monkeypatch):
    """Such a thread has no mark that it belongs to a look (`_looks`), so its question starts a look of its own."""
    monkeypatch.setattr(_looks, "LIMIT", 0.1)
    monkeypatch.setattr(_health_runs, "LIMIT", scaled(0.3))
    counted: list[str] = []
    answers: Future[object] = Future()

    def check(kernel: Kernel) -> list[Check]:
        counted.append("asks")
        worker = threading.Thread(target=lambda: answers.set_result(doctor_module.doctor(kernel)), daemon=True)
        worker.start()
        worker.join()
        return FINE

    kernel = make_kernel(asks=module("asks", check))
    doctor(kernel)  # either has waited its time: the check may come back right before this look goes on
    inner = answers.result(scaled(10))
    assert isinstance(inner, doctor_module.HealthReport)
    assert inner.checks["asks"][0].status is Status.DEGRADED
    assert counted == ["asks"]


def test_the_connectors_name_it_too_and_do_not_start_it_again(make_kernel, stuck, late):
    late.add("notes")
    notes = module("notes", stuck)

    class Notes:
        def read(self, ref: str) -> None:
            raise NotImplementedError

    notes.provides("documents", modes={"read"}, hosts=["notes.invalid"])(Notes)
    kernel = make_kernel(notes=notes, config=Config(files=(), data={}))
    service = ConnectorService(kernel, kernel.resolve(CapabilityView), SignIns(kernel))
    assert doctor(kernel)["notes"].status is Status.DEGRADED
    for _ in range(3):
        [connector] = asked(service.report).connectors
        assert connector.state == "attention"
        assert "has not answered since" in connector.checks[0].detail
    assert stuck.began.acquire(timeout=scaled(10))
    assert stuck.count == 1


def test_the_finding_names_the_plugin_to_update_and_nothing_to_remove_for_a_part_of_hz(settings, stuck, late):
    late.update({"acme.notes", "system.part"})
    other = Stuck()
    records = [
        ModuleRecord("acme.notes", module("notes", stuck), Origin("heinzel-acme", "1.0", builtin=False)),
        ModuleRecord("system.part", module("part", other), Origin("heinzel", "1.0", builtin=True)),
    ]
    try:
        found = doctor(Kernel(settings, records))
    finally:
        other.go.set()
    assert found["acme.notes"].fix.endswith("update, reinstall or remove the plugin heinzel-acme")
    assert found["system.part"].fix == "Restart hz. If it happens again, report it"


def test_a_check_keeps_the_rights_of_the_one_who_asks(make_kernel):
    def check(user: CurrentUser) -> list[Check]:
        return [Check(name="reader", status=Status.UP, detail=",".join(sorted(user.context().permissions)))]

    kernel = make_kernel(rights=module("rights", check))
    with kernel.resolve(CurrentUser).local_read("cli"):
        assert doctor_module.doctor(kernel).checks["rights"][0].detail == "private:read"


def test_a_check_that_comes_back_at_the_last_moment_is_not_left(make_kernel, monkeypatch):
    """It came back after the asker's wait ended and before the asker looked whether it has to go on without it."""
    monkeypatch.setattr(_health_runs._Run, "left", lambda _run, _limit: 0.0)
    kernel = make_kernel(one=module("one", fine))
    record = kernel.modules[0]
    errand = _health_runs._Errand(kernel, _health_runs._Runs(), [(record, fine)], 1.0)
    errand._run = _health_runs._Run("one", fine)
    errand._run.back.set()
    assert not errand._leave()
    assert errand._patience() == 1.0
    errand._run.back.clear()
    assert errand._patience() == 0.0
    assert errand._leave()


def test_an_error_is_handed_to_the_asker_as_it_is(make_kernel):
    def check() -> list[Check]:
        msg = "say this"
        raise HeinzelError(msg)

    kernel = make_kernel(broken=module("broken", check))
    [found] = HealthLook(kernel).ask([(kernel.modules[0], check)])
    assert isinstance(found, HeinzelError)
    assert HealthLook(kernel).ask([]) == []


def test_a_check_has_time_to_give_up_what_it_started_and_no_more_than_a_look_holds_up_the_next():
    assert 10 < _health_runs.LIMIT <= _looks.LIMIT  # the programs that checks start are given up after 10


class Timer(threading.Timer):
    """A deadline that passes when the test says so."""

    def start(self) -> None:
        self.started = True


@pytest.mark.parametrize(("code", "ended"), [(None, 0), (0, 0), (3, 3), ("Something went wrong", 1)])
def test_a_command_ends_in_time_with_its_own_code_only_while_a_check_is_at_work(make_kernel, stuck, late, code, ended):
    late.add("hangs")
    made: list[Timer] = []
    codes: list[int] = []

    def timer(seconds: float, call: Callable[[], None]) -> threading.Timer:
        made.append(Timer(seconds, call))
        return made[-1]

    kernel = make_kernel(hangs=module("hangs", stuck))
    assert threads(0) == []  # those of the tests before have ended
    end_in_time(code, timer=timer, end=codes.append)
    assert made == []
    doctor(kernel)
    end_in_time(code, timer=timer, end=codes.append)
    [deadline] = made
    assert deadline.daemon
    assert deadline.interval == _health_runs.END
    deadline.function()
    assert codes == [ended]

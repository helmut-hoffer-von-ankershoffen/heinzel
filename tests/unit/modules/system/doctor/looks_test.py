"""The doctor looks once for everyone who asks at the same time, and never twice at a file that did not change."""

import errno
import os
import threading
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace

import pytest

from heinzel import Check, CurrentUser, HeinzelError, Kernel, Module, Status
from heinzel.modules.system import doctor as doctor_module
from heinzel.modules.system.doctor import _saved_state as saved
from heinzel.services.core import _looks
from heinzel.services.core._looks import Looks
from heinzel.testing import scaled

pytestmark = pytest.mark.unit

ASKERS = 5


class Slow:
    """A look that waits until it is let go, and counts how many began and how many ran side by side."""

    def __init__(self) -> None:
        self.began = threading.Semaphore(0)
        self.go = threading.Event()
        self.count = self.running = self.most = 0
        self._lock = threading.Lock()

    def __call__(self) -> int:
        with self._lock:
            self.count += 1
            self.running += 1
            self.most = max(self.most, self.running)
            number = self.count
        self.began.release()
        assert self.go.wait(scaled(10))
        with self._lock:
            self.running -= 1
        return number


def waiting(looks: Looks[int], readers: int) -> None:
    """Return once `readers` different readers wait for the next look."""
    limit = threading.Event()
    for _ in range(1000):
        with looks._guard:
            if len(looks._next) == readers:
                return
        limit.wait(scaled(0.01))
    pytest.fail("nobody waits for the next look")


def test_everyone_who_asks_during_a_look_shares_the_next_one():
    looks, slow = Looks[int](), Slow()
    with ThreadPoolExecutor(ASKERS + 1) as pool:
        first = pool.submit(looks.share, None, slow)
        assert slow.began.acquire(timeout=scaled(10))
        later = [pool.submit(looks.share, None, slow) for _ in range(ASKERS)]
        waiting(looks, 1)
        slow.go.set()
        assert first.result(scaled(10)) == 1
        answers = {asked.result(scaled(10)) for asked in later}
    assert 1 not in answers  # the look at work may have read a file before they asked
    assert slow.most == 1


def test_readers_with_other_rights_get_their_own_look_one_after_the_other():
    looks, slow = Looks[int](), Slow()
    with ThreadPoolExecutor(3) as pool:
        first = pool.submit(looks.share, "a", slow)
        assert slow.began.acquire(timeout=scaled(10))
        others = [pool.submit(looks.share, reader, slow) for reader in ("a", "b")]
        waiting(looks, 2)
        slow.go.set()
        assert first.result(scaled(10)) == 1
        assert sorted(asked.result(scaled(10)) for asked in others) == [2, 3]
    assert slow.most == 1


def test_a_look_that_fails_tells_its_askers_and_the_next_one_works():
    looks = Looks[int]()

    def broken() -> int:
        msg = "no"
        raise OSError(msg)

    with pytest.raises(OSError, match="no"):
        looks.share(None, broken)
    assert looks.share(None, lambda: 7) == 7


def asked(ask: Callable, *args) -> Future:
    """Ask in a daemon thread, so an asker that never comes back can't hold the test run."""
    answer: Future = Future()

    def run() -> None:
        try:
            answer.set_result(ask(*args))
        except BaseException as exc:  # noqa: BLE001 - handed to the one who waits
            answer.set_exception(exc)

    threading.Thread(target=run, daemon=True).start()
    return answer


def test_a_look_that_never_comes_back_holds_nobody_after_its_time(monkeypatch):
    monkeypatch.setattr(_looks, "LIMIT", 0.2)
    looks, began, never = Looks[int](), threading.Event(), threading.Event()

    def stuck() -> int:
        began.set()
        never.wait()
        return 0

    first = asked(looks.share, None, stuck)
    assert began.wait(scaled(10))
    try:
        later = [asked(looks.share, reader, lambda: 7) for reader in (None, None, "other", "other")]
        assert [one.result(scaled(10)) for one in later] == [7] * 4
        assert asked(looks.share, None, lambda: 8).result(scaled(10)) == 8
    finally:
        never.set()
    assert first.result(scaled(10)) == 0  # it still answers its own asker
    assert asked(looks.share, None, lambda: 9).result(scaled(10)) == 9


def test_who_shares_a_look_that_never_comes_back_is_told(monkeypatch):
    monkeypatch.setattr(_looks, "LIMIT", 0.2)
    looks, coming = Looks[int](), Future[int]()
    looks._next[None] = coming  # its asker was stopped before it could look
    with pytest.raises(HeinzelError, match="a health check is slow or does not come back"):
        looks.share(None, lambda: 7)
    assert looks.share(None, lambda: 7) == 7


@pytest.mark.parametrize("comes_back", [False, True])
def test_readers_who_wait_for_a_stuck_look_take_over_one_at_a_time(monkeypatch, comes_back):
    """Their waits end at the same moment, and the stuck look may come back while the next one is at work."""
    monkeypatch.setattr(_looks, "LIMIT", 1.0)
    looks, began, never = Looks[int](), threading.Event(), threading.Event()
    count, running, most = threading.Lock(), [0], [0]

    def stuck() -> int:
        began.set()
        never.wait()
        return 0

    def short() -> int:
        with count:
            running[0] += 1
            most[0] = max(most[0], running[0])
        if comes_back:
            never.set()
        threading.Event().wait(scaled(0.1))
        with count:
            running[0] -= 1
        return 1

    asked(looks.share, "stuck", stuck)
    assert began.wait(scaled(10))
    try:
        answers = [asked(looks.share, reader, short) for reader in "abc"]
        assert [one.result(scaled(10)) for one in answers] == [1] * 3
    finally:
        never.set()
    assert most[0] == 1


class Late(Future):
    """An answer that arrives between the end of the wait and the look at whether it came."""

    def result(self, timeout: float | None = None) -> int:
        if timeout is not None and not self.done():
            self.set_result(7)
            raise TimeoutError
        return super().result(timeout)


def test_an_answer_that_comes_at_the_last_moment_counts_and_so_does_a_looks_own_timeout():
    looks, coming = Looks[int](), Future[int]()
    looks._next["late"], looks._next["own"] = Late(), coming
    coming.set_exception(TimeoutError("the check's own"))
    assert looks.share("late", lambda: 8) == 7
    with pytest.raises(TimeoutError, match="the check's own"):
        looks.share("own", lambda: 8)


def test_only_the_asker_of_a_stopped_look_is_stopped():
    looks, slow = Looks[int](), Slow()

    def stopped() -> int:
        raise SystemExit(3)

    first = asked(looks.share, None, slow)
    assert slow.began.acquire(timeout=scaled(10))
    second = asked(looks.share, None, stopped)
    waiting(looks, 1)
    shared = looks._next[None]
    slow.go.set()
    first.result(scaled(10))
    assert isinstance(second.exception(scaled(10)), SystemExit)
    assert isinstance(shared.exception(scaled(10)), HeinzelError)


def test_a_look_inside_another_ones_look_is_refused_too(monkeypatch):
    """A check of Doctor asks for the connectors, and one of theirs asks Doctor: nobody waits for himself."""
    monkeypatch.setattr(_looks, "LIMIT", 0.1)
    doctor, connectors = Looks[int](), Looks[int]("The list of connectors")

    def ask() -> int:
        return doctor.share(None, lambda: connectors.share(None, lambda: doctor.share(None, lambda: 7)))

    with pytest.raises(HeinzelError, match="The Doctor was asked by a health check it is waiting for"):
        asked(ask).result(scaled(10))
    assert connectors.share(None, lambda: doctor.share(None, lambda: 7)) == 7


def test_a_health_check_that_asks_the_doctor_is_a_finding_and_holds_nobody(make_kernel):
    module = Module("asks", "Its health check asks the doctor.")

    @module.health
    def look(kernel: Kernel) -> list[Check]:
        doctor_module.doctor(kernel)
        return [Check(name="look", status=Status.UP, detail="fine")]

    kernel = make_kernel(asks=module)
    for _ in range(2):
        (check,) = asked(doctor_module.doctor, kernel).result(scaled(10)).checks["asks"]
        assert check.status is Status.DOWN
        assert "HeinzelError" in check.detail


def test_several_pages_at_once_cost_two_looks_at_most(make_kernel):
    slow = Slow()
    module = Module("pages", "Asked by every page.")

    @module.health
    def look() -> list[Check]:
        slow()
        return [Check(name="look", status=Status.UP, detail="fine")]

    kernel = make_kernel(pages=module)
    with ThreadPoolExecutor(ASKERS) as pool:
        first = pool.submit(doctor_module.doctor, kernel)
        assert slow.began.acquire(timeout=scaled(10))
        others = [pool.submit(doctor_module.doctor, kernel) for _ in range(ASKERS - 1)]
        waiting(doctor_module._LOOKS[kernel], 1)
        slow.go.set()
        assert {asked.result(scaled(10)).status for asked in [first, *others]} == {Status.UP}
    assert slow.most == 1  # base: five at once
    assert slow.count <= 3


def test_a_reader_without_private_rights_never_gets_the_answer_of_one_with_them(make_kernel):
    module, slow = Module("rights", "Says what the asker may read."), Slow()

    @module.health
    def look(user: CurrentUser) -> list[Check]:
        slow()
        return [Check(name="reader", status=Status.UP, detail=",".join(sorted(user.context().permissions)))]

    kernel = make_kernel(rights=module)
    user = kernel.resolve(CurrentUser)

    def ask(sign_in: Callable) -> str:
        with sign_in("cli"):
            return doctor_module.doctor(kernel).checks["rights"][0].detail

    first = asked(ask, user.local)
    assert slow.began.acquire(timeout=scaled(10))
    others = [asked(ask, sign_in) for sign_in in (user.local, user.local_read, user.local, user.local_read)]
    waiting(doctor_module._LOOKS[kernel], 2)
    slow.go.set()
    first.result(scaled(10))
    assert [one.result(scaled(10)) for one in others] == ["private:read,private:write", "private:read"] * 2


def _opened(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    names: list[str] = []
    real = Path.open

    def counted(self: Path, *args, **kwargs):
        names.append(self.name)
        return real(self, *args, **kwargs)

    monkeypatch.setattr(Path, "open", counted)
    return names


def test_a_list_is_opened_again_only_after_it_changed(tmp_path, monkeypatch):
    monkeypatch.setattr(saved, "SETTLED", -1.0)
    same, changed = tmp_path / "same.json", tmp_path / "changed.json"
    for path in (same, changed):
        path.write_text("[]", encoding="utf-8")
    link = tmp_path / "link.json"
    link.symlink_to(same)
    assert saved.saved_state_checks([tmp_path]) == []
    changed.write_text("[1]", encoding="utf-8")
    opened = _opened(monkeypatch)
    assert saved.saved_state_checks([tmp_path]) == []
    assert opened == ["changed.json", "link.json"]  # a link's target can change without it


@pytest.mark.skipif(os.getuid() == 0, reason="nothing is closed to root")
def test_a_list_that_was_fine_and_is_closed_later_is_named_every_time(tmp_path):
    path = tmp_path / "list.json"
    path.write_text("[]", encoding="utf-8")
    assert saved.saved_state_checks([tmp_path]) == []
    path.chmod(0)
    for _ in range(2):  # a fault is never remembered as fine
        assert [check.name for check in saved.saved_state_checks([tmp_path])] == ["saved files"]
    path.chmod(0o600)
    assert saved.saved_state_checks([tmp_path]) == []


@pytest.mark.skipif(os.getuid() == 0, reason="nothing is closed to root")
def test_a_list_closed_in_the_second_of_the_look_is_named_on_a_disk_that_counts_seconds(tmp_path):
    path = tmp_path / "list.json"
    path.write_text("[]", encoding="utf-8")
    info = path.stat()
    second = int(info.st_ctime)
    state = SimpleNamespace(  # HFS+ says the same before and after
        st_mode=info.st_mode,
        st_ino=info.st_ino,
        st_size=2,
        st_ctime=float(second),
        st_mtime_ns=second * 10**9,
        st_ctime_ns=second * 10**9,
    )
    me = os.getuid()
    before = saved._Found(saved._Sound(0.0, set()))
    before.now = second + 0.9
    saved._judge_file(path, state, before, me)
    path.chmod(0)
    after = saved._Found(saved._Sound(0.0, before.sound))
    saved._judge_file(path, state, after, me)
    assert after.closed == [path]


def test_a_list_the_disk_no_longer_reads_is_named_once_the_memory_is_old(tmp_path, monkeypatch):
    monkeypatch.setattr(saved, "SETTLED", -1.0)
    monkeypatch.setattr(saved, "_sound", saved._Sound(-saved.KEEP, set()))
    path = tmp_path / "list.json"
    path.write_text("[]", encoding="utf-8")
    assert saved.saved_state_checks([tmp_path]) == []

    def failing(*_args, **_kwargs):
        raise OSError(errno.EIO, "Input/output error")

    monkeypatch.setattr(Path, "open", failing)
    assert saved.saved_state_checks([tmp_path]) == []  # nothing about the file changed
    monkeypatch.setattr(saved, "_sound", saved._sound._replace(since=saved._sound.since - saved.KEEP))
    assert [check.name for check in saved.saved_state_checks([tmp_path])] == ["unreadable lists"]

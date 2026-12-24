"""The doctor looks once for everyone who asks at the same time, and never twice at a file that did not change."""

import os
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from heinzel import Check, CurrentUser, Module, Status
from heinzel.modules.system import doctor as doctor_module
from heinzel.modules.system.doctor import _saved_state as saved
from heinzel.modules.system.doctor._looks import Looks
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
    module = Module("rights", "Says what the asker may read.")

    @module.health
    def look(user: CurrentUser) -> list[Check]:
        return [Check(name="reader", status=Status.UP, detail=",".join(sorted(user.context().permissions)))]

    kernel = make_kernel(rights=module)
    user = kernel.resolve(CurrentUser)
    with user.local("cli"):
        owner = doctor_module._reader(kernel)
    with user.local_read("cli"):
        reader = doctor_module._reader(kernel)
    assert len({owner, reader, doctor_module._reader(kernel)}) == 3


def _opened(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    names: list[str] = []
    real = Path.open

    def counted(self: Path, *args, **kwargs):
        names.append(self.name)
        return real(self, *args, **kwargs)

    monkeypatch.setattr(Path, "open", counted)
    return names


def test_a_list_is_opened_again_only_after_it_changed(tmp_path, monkeypatch):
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

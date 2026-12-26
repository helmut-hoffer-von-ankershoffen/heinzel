"""What has stood for a minute, and what may still pass by itself."""

import pytest

from heinzel import Check, Module, Status
from heinzel.modules.system.doctor import doctor
from heinzel.services.core._lasting import LASTS, Lasting
from heinzel.services.install import _replaced_files

pytestmark = pytest.mark.unit


class Clock:
    def __init__(self) -> None:
        self.now = 100.0

    def __call__(self) -> float:
        return self.now


def test_only_what_was_there_a_minute_ago_and_ever_since_has_stood():
    clock = Clock()
    lasting = Lasting(clock)
    assert lasting.among(["a", "b"]) == set()
    clock.now += LASTS / 2
    assert lasting.among(["b", "c"]) == set()  # `a` is over
    clock.now += LASTS / 2
    assert lasting.among(["a", "b", "c"]) == {"b"}  # and begins anew when it comes back
    clock.now += LASTS / 2
    assert lasting.among(["a", "b", "c"]) == {"b", "c"}


@pytest.fixture
def clock(monkeypatch) -> Clock:
    """The doctor's clock, for a kernel made in the test."""
    made = Clock()
    monkeypatch.setattr("heinzel.modules.system.doctor.Lasting", lambda: Lasting(made))
    return made


def test_the_doctor_marks_what_it_sees_for_the_first_time_and_then_no_more(make_kernel, clock):
    provider = Module("sample", "Sample health provider.")
    found = [Check(name="a", status=Status.DEGRADED, detail="x", cause="The first thing is off", remedy="Do it")]

    @provider.health
    def health() -> list[Check]:
        return found

    kernel = make_kernel(sample=provider)
    first = doctor(kernel)
    assert first.headline is not None
    assert (first.headline.title, first.headline.fresh) == ("The first thing is off", True)
    clock.now += LASTS
    found.append(Check(name="b", status=Status.DOWN, detail="y", cause="The second thing is off", remedy="Do it"))
    then = doctor(kernel)
    assert then.headline is not None
    # What is new is worse, but may pass; the card says what lasts, and the report has both.
    assert (then.headline.title, then.headline.fresh) == ("The first thing is off", False)
    assert then.headline.detail == "Do it."
    assert then.status is Status.DOWN


def test_checks_that_fail_because_hz_was_just_updated_say_that_and_not_their_names(make_kernel, clock, monkeypatch):
    monkeypatch.setattr(_replaced_files, "_started_with", _replaced_files.Files((0, 0, 0, 0), ("x.dist-info",)))
    monkeypatch.setattr(_replaced_files, "_loaded", False)
    broken = {}
    for name in ("first", "second"):
        module = Module(name, "Its code meets another version's files.")

        @module.health
        def health() -> list[Check]:
            msg = "cannot import name 'x' from 'heinzel.modules.system.daemon'"
            raise ImportError(msg)

        broken[name] = module
    report = doctor(make_kernel(**broken))
    assert {check.cause for name in broken for check in report.checks[name]} == {"Heinzel is being updated"}
    assert report.headline is not None
    assert report.headline.fresh  # Today shows nothing of it before it has stood for a minute
    clock.now += LASTS
    after = doctor(make_kernel(**broken)).headline
    assert after is not None
    assert "check(s)" not in f"{after.title} {after.detail}"

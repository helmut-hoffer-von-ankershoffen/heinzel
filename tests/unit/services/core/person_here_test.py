"""hz asks the person themself, and nothing but macOS's yes is one (ADR 0199). No test opens a window."""

import plistlib
import subprocess
import sys
import threading
from pathlib import Path

import pytest

from heinzel import HeinzelError
from heinzel.services.core import _person_here, _signed_app
from heinzel.services.core._desktop_app import NATIVE_ID, read_bundle
from heinzel.services.core._owner_check import OwnerCheck, main
from heinzel.services.core._person_here import PersonHere
from heinzel.services.core._signed_app import SIGNED_BY_US, asking_program
from heinzel.services.install._own_python import isolated
from heinzel.testing import scaled

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[4]
DOES = "let “Pip” work by itself in the folder ~/blog, with your rights"
ask_macos = _person_here._by_macos
"""The real way, which every test finds replaced (`tests/conftest.py`)."""


def person(answer, heard=None, system="darwin") -> PersonHere:
    """A Mac whose person gives this answer."""

    def asks(does, seconds):
        if heard is not None:
            heard.append((does, seconds))
        return answer

    return PersonHere(asks, system=system)


def test_a_yes_of_macos_is_one_and_the_person_read_the_whole_sentence():
    heard = []
    person("yes", heard).confirm(DOES)
    assert heard == [(DOES, 60.0)]


@pytest.mark.parametrize(
    ("answer", "says"),
    [
        ("-2", "You did not confirm it"),
        ("-1", "The finger or the password was wrong"),
        ("-8", "The finger or the password was wrong"),
        (None, "Nobody confirmed it on your Mac within 60 seconds"),
        ("-9", "Nobody confirmed it on your Mac within 60 seconds"),
        ("-1004", "Your Mac could not ask you"),
        ("-5", "Your Mac could not ask you"),
        ("", "Your Mac could not ask you"),
        ("YES", "Your Mac could not ask you"),
        ("yes\nyes", "Your Mac could not ask you"),
    ],
)
def test_every_other_end_allows_nothing_and_says_so(answer, says):
    with pytest.raises(HeinzelError, match=says) as refused:
        person(answer).confirm(DOES)
    assert "so nothing is allowed" in str(refused.value)


def test_on_another_system_nobody_is_asked():
    heard = []
    with pytest.raises(HeinzelError, match="only ask you yourself on a Mac, so nothing is allowed"):
        person("yes", heard, system="linux").confirm(DOES)
    assert heard == []
    assert person("yes").missing() == ""


def test_after_a_no_it_is_quiet_for_a_while(monkeypatch):
    heard, clock = [], [1000.0]
    monkeypatch.setattr(_person_here.time, "monotonic", lambda: clock[0])
    asked = person("-2", heard)
    with pytest.raises(HeinzelError, match="did not confirm"):
        asked.confirm(DOES)
    clock[0] += 10
    with pytest.raises(HeinzelError, match="press again in 20 seconds"):
        asked.confirm(DOES)
    assert len(heard) == 1
    clock[0] += 21
    with pytest.raises(HeinzelError, match="did not confirm"):
        asked.confirm(DOES)
    assert len(heard) == 2


def test_one_window_stands_at_a_time():
    stands, goes = threading.Event(), threading.Event()

    def asks(_does, _seconds):
        stands.set()
        goes.wait(scaled(5))
        return "yes"

    asked = PersonHere(asks, system="darwin")
    first = threading.Thread(target=asked.confirm, args=(DOES,))
    first.start()
    assert stands.wait(scaled(5))
    with pytest.raises(HeinzelError, match="asks you something already"):
        asked.confirm(DOES)
    goes.set()
    first.join(scaled(5))
    asked.confirm(DOES)


# The process that asks -----------------------------------------------------------------------------------------------


def _ended(monkeypatch, code, out, app=None):
    calls = []
    monkeypatch.setattr(_person_here, "asking_program", lambda: app)

    def run(argv, **more):
        calls.append((argv, more))
        return subprocess.CompletedProcess(argv, code, out, b"")

    monkeypatch.setattr(_person_here.subprocess, "run", run)
    return calls


@pytest.mark.parametrize(("code", "out", "answer"), [(0, b"yes\n", "yes"), (0, b"-2\n", "-2"), (1, b"yes\n", "")])
def test_only_the_word_of_a_process_that_ended_well_counts(monkeypatch, code, out, answer):
    _ended(monkeypatch, code, out)
    assert ask_macos(DOES, 60.0) == answer


def test_the_sentence_is_one_argument_and_no_command(monkeypatch):
    calls = _ended(monkeypatch, 0, b"yes")
    ask_macos("let “$(id)”; yes", 60.0)
    [(argv, more)] = calls
    assert argv == [sys.executable, *isolated(), "-m", _person_here.MODULE, "60", "let “$(id)”; yes"]
    assert (more["timeout"], "shell" in more) == (65.0, False)


def test_the_signed_app_asks_where_it_can_for_macos_shows_its_name(monkeypatch):
    calls = _ended(monkeypatch, 0, b"yes", app=Path("/Applications/Heinzelmaennchen.app/Contents/MacOS/Heinzel"))
    assert ask_macos(DOES, 60.0) == "yes"
    assert calls[0][0] == ["/Applications/Heinzelmaennchen.app/Contents/MacOS/Heinzel", "--ask-person", "60", DOES]
    source = (ROOT / "apple" / "App" / "PersonCheck.swift").read_text(encoding="utf-8")
    assert f'option = "{_person_here.OPTION}"' in source, "the app knows the word hz starts it with"


def test_a_window_nobody_answers_goes_with_its_process(monkeypatch):
    def run(argv, timeout, **_):
        raise subprocess.TimeoutExpired(argv, timeout)

    monkeypatch.setattr(_person_here, "asking_program", lambda: None)
    monkeypatch.setattr(_person_here.subprocess, "run", run)
    assert ask_macos(DOES, 60.0) is None


@pytest.mark.parametrize(
    "wrong", [[], ["60"], ["60", " "], ["0", "x"], ["nan", "x"], ["1e9", "x"], ["x", "60"], ["1", "x", "y"]]
)
def test_the_asking_process_takes_seconds_and_one_sentence(wrong):
    assert main(wrong) == 2


@pytest.mark.skipif(sys.platform != "darwin", reason="only a Mac has the check")
def test_macos_answers_hz_s_python_and_asks_nobody_when_windows_are_forbidden():
    check = OwnerCheck()
    check.without_a_window()
    assert check.ask(DOES, 60.0) == -1004  # LAError.notInteractive: it would have asked


# The signed app ------------------------------------------------------------------------------------------------------


@pytest.fixture
def installed(tmp_path, monkeypatch):
    """The Mac app in Applications, and what codesign says of it."""
    bundle = tmp_path / "Heinzelmaennchen.app"
    (bundle / "Contents").mkdir(parents=True)
    asked = []

    def put(code=0, **facts):
        known = {"CFBundleIdentifier": NATIVE_ID, "CFBundleExecutable": "Heinzel", "HeinzelAsksPerson": True}
        (bundle / "Contents" / "Info.plist").write_bytes(plistlib.dumps(known | facts))
        monkeypatch.setattr(_signed_app, "desktop_app_here", lambda: read_bundle(bundle))

        def run(argv, **_):
            asked.append(argv)
            return subprocess.CompletedProcess(argv, code, b"", b"")

        monkeypatch.setattr(_signed_app.subprocess, "run", run)
        return bundle, asked

    return put


def test_only_the_app_this_project_signed_is_started(installed):
    bundle, asked = installed()
    assert asking_program() == bundle / "Contents" / "MacOS" / "Heinzel"
    assert asked == [
        ["/usr/bin/codesign", "--verify", "--strict", f'-R=identifier "{NATIVE_ID}" and {SIGNED_BY_US}', str(bundle)]
    ]


@pytest.mark.parametrize(
    "app",
    [
        {"code": 1},
        {"HeinzelAsksPerson": False},
        {"HeinzelAsksPerson": "YES"},
        {"CFBundleIdentifier": "org.heinzelmaennchen.desktop"},
        {"CFBundleIdentifier": "com.example.other"},
        {"CFBundleExecutable": 5},
    ],
)
def test_any_other_app_is_not_started_and_hz_asks_itself(installed, app):
    installed(**app)
    assert asking_program() is None


def test_an_app_names_no_program_outside_itself(installed):
    bundle, _ = installed(CFBundleExecutable="../../../../bin/yes")
    assert asking_program() == bundle / "Contents" / "MacOS" / "yes"


def test_without_the_app_hz_asks_itself(monkeypatch):
    monkeypatch.setattr(_signed_app, "desktop_app_here", lambda: None)
    assert asking_program() is None


def test_an_app_that_can_ask_says_so_in_its_plist():
    facts = plistlib.loads((ROOT / "apple" / "App" / "Info.plist").read_bytes())
    assert facts[_signed_app.ASKS_PERSON] is True

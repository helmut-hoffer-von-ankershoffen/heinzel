"""Speaking instead of typing: who may, how long, and that nothing said is kept (ADR 0230)."""

import base64
import json
import logging
import threading

import pytest

from heinzel import CallIdentity, CurrentUser, HeinzelError
from heinzel.kernel._lets import OperationLet
from heinzel.kernel.ai._agent_writes import Caller, calling
from heinzel.modules.heinzel import _hearing
from heinzel.modules.heinzel._hearing import MOST_BYTES, RATE, _Heard, _Mac, here, surest, words_of
from heinzel.services.core._bounded_process import ProcessOutcome
from heinzel.testing import scaled

pytestmark = pytest.mark.unit

ALL = frozenset({"private:read", "private:write"})
SECOND = b"\x01\x00" * RATE
SECRET = "Der Schlüssel liegt neben der Birke"


@pytest.fixture
def mac(monkeypatch, tmp_path):
    """A Mac with both languages, and a program that answers what the test says."""
    program = tmp_path / "heinzel-hearing"
    program.touch()
    calls = []
    says = {
        "languages": {"languages": ["de-AT", "de-DE", "en-GB"], "offered": ["de-DE", "en-US"]},
        "hear": {"heard": [{"language": "de-DE", "text": f" {SECRET} ", "sure": 0.9, "reads": 1}]},
    }

    def run(command, **given):
        calls.append((command, given))
        said = says[command[1] if command[1] == "fetch" else command[4]]
        if callable(said):
            return said(command, **given)
        return said if isinstance(said, ProcessOutcome) else ProcessOutcome(0, json.dumps(said), "")

    monkeypatch.setattr(_hearing, "PROGRAM", program)
    monkeypatch.setattr(_hearing, "SANDBOX", str(program))
    monkeypatch.setattr(_hearing, "_mac", _Mac())
    monkeypatch.setattr(_hearing.sys, "platform", "darwin")
    monkeypatch.setattr(_hearing.platform, "mac_ver", lambda: ("26.1", ("", "", ""), "arm64"))
    monkeypatch.setattr(_hearing, "run_bounded_process", run)
    monkeypatch.setattr(_hearing, "users_feature_enabled", lambda _name: True)
    says["calls"] = calls
    return says


@pytest.fixture
def through(make_kernel):
    kernel = make_kernel(builtins=True)
    user = kernel.resolve(CurrentUser)

    def call(name, /, caller="person", who=None, **arguments):
        [let] = [let for record, let in kernel.lets(OperationLet) if (record.qualname, let.name) == ("heinzel", name)]
        identity = CallIdentity(who or user.owner(), "web-session", "someone", "hz", ALL)
        with user.using(identity), calling(Caller(caller, "web-session", attended=True)):
            return kernel.invoke(let, **arguments)

    return call


def test_words_come_back_and_the_sound_goes_only_through_the_pipe(mac, through):
    assert through("hearing").ready
    assert through("hear", sound=base64.b64encode(SECOND).decode()).text == SECRET
    command, given = mac["calls"][-1]
    assert command[4:] == ["hear", "de-DE", "en-GB"]
    assert base64.b64decode(given["input"]) == SECOND
    assert "(deny network*)" in command[2]
    assert "(deny file-write*)" in command[2]


def test_only_the_person_speaks(mac, through):
    with pytest.raises(HeinzelError):
        through("hear", caller="agent", sound=base64.b64encode(SECOND).decode())
    assert mac["calls"] == []


def test_off_there_is_no_microphone_and_no_way_in(mac, through, monkeypatch):
    monkeypatch.setattr(_hearing, "users_feature_enabled", lambda _name: False)
    off = through("hearing")
    assert (off.ready, off.unsure) == (False, False)
    with pytest.raises(HeinzelError, match="not switched on"):
        through("hear", sound=base64.b64encode(SECOND).decode())
    assert mac["calls"] == []


@pytest.mark.parametrize("release", ["15.7", "", "25.9"])
def test_an_older_mac_has_none(mac, monkeypatch, release):
    monkeypatch.setattr(_hearing.platform, "mac_ver", lambda: (release, ("", "", ""), "arm64"))
    assert not here().there


def test_another_computer_has_none(mac, monkeypatch):
    monkeypatch.setattr(_hearing.sys, "platform", "linux")
    assert not here().there


@pytest.fixture
def english(mac):
    """The same Mac without German."""
    mac["languages"] = {"languages": ["en-US", "fr-FR"], "offered": ["de-DE", "en-US"]}
    return mac


@pytest.mark.parametrize(("sure", "perhaps"), [(0.65, "de"), (0.88, None)])
def test_with_german_missing_uncertain_words_may_be_german(english, through, sure, perhaps):
    english["hear"] = {"heard": [{"language": "en-US", "text": "Yeah, bitter.", "sure": sure, "reads": 1}]}
    now = through("hearing")
    assert (now.ready, now.languages, now.missing) == (True, ["en"], ["de"])
    words = through("hear", sound=base64.b64encode(SECOND).decode())
    assert (words.text, words.perhaps) == ("Yeah, bitter.", perhaps)
    assert english["calls"][-1][0][4:] == ["hear", "en-US"]


def test_uncertain_words_are_only_that_when_both_are_there(mac, through):
    mac["hear"] = {"heard": [{"language": "de-DE", "text": "Hm", "sure": 0.2, "reads": 1}]}
    assert through("hear", sound=base64.b64encode(SECOND).decode()).perhaps is None


def _over():
    [thread] = [each for each in threading.enumerate() if each.name == "heinzel-hearing-fetch"] or [None]
    if thread:
        thread.join(scaled(10))


def test_a_language_comes_only_when_asked_for_and_says_how_far_it_is(english, through):
    half, go = threading.Event(), threading.Event()

    def fetch(_command, *, on_line, **_given):
        on_line('{"part": 0.5}')
        half.set()
        assert go.wait(scaled(10))
        on_line('{"part": 1}')
        english["languages"] = {"languages": ["en-US", "de-DE"], "offered": []}
        return ProcessOutcome(0, "", "")

    english["fetch"] = fetch
    assert through("hearing").getting is None
    through("hearing-get", language="de")
    assert half.wait(scaled(10))
    through("hearing-get", language="de")  # a second press starts no second one
    now = through("hearing").getting
    assert (now.language, now.part, now.over) == ("de", 0.5, False)
    go.set()
    _over()
    now = through("hearing")
    assert (now.missing, now.getting.over, now.getting.problem) == ([], True, "")
    assert [call[0][1:] for call in english["calls"] if call[0][1] == "fetch"] == [["fetch", "de-DE"]]


def test_getting_a_language_can_be_stopped(english, through):
    def fetch(_command, *, cancel, **_given):
        assert cancel.wait(scaled(10))
        return ProcessOutcome(None, "", "")

    english["fetch"] = fetch
    through("hearing-get", language="de")
    through("hearing-stop")
    _over()
    now = through("hearing")
    assert (now.missing, now.getting.over, now.getting.problem) == (["de"], True, "stopped")


def test_a_stopped_language_is_over_at_once_and_can_be_had_again(english, through):
    first, go = threading.Event(), threading.Event()

    def fetch(_command, **_given):
        first.set()
        assert go.wait(scaled(10))  # the program takes a moment to end
        return ProcessOutcome(None, "", "")

    english["fetch"] = fetch
    through("hearing-get", language="de")
    assert first.wait(scaled(10))
    slow = _hearing.fetching()
    now = through("hearing-stop").getting
    try:
        assert (now.over, now.problem) == (True, "stopped")
        assert not through("hearing-get", language="de").getting.over
    finally:
        go.set()
        for thread in threading.enumerate():
            if thread.name == "heinzel-hearing-fetch":
                thread.join(scaled(10))
    assert (slow.over, slow.problem) == (True, "stopped")
    assert len([call for call in english["calls"] if call[0][1] == "fetch"]) == 2


def test_one_failed_look_at_the_languages_is_not_believed(mac, through, monkeypatch):
    good, mac["languages"] = mac["languages"], ProcessOutcome(None, "", "")
    now = through("hearing")
    assert (now.ready, now.unsure) == (False, True)  # not the same as switched off
    mac["languages"] = good
    assert not through("hearing").unsure
    assert through("hearing").languages == ["de", "en"]
    # What was known stays while a later look fails.
    monkeypatch.setattr(_hearing, "KNOWN_SECONDS", 0)
    mac["languages"] = ProcessOutcome(1, "", "")
    assert through("hearing").languages == ["de", "en"]


@pytest.mark.parametrize("line", ['{"problem": "failed"}', '{"part": 0.4}'])
def test_getting_a_language_can_fail(english, through, line):
    def fetch(_command, *, on_line, **_given):
        on_line(line)
        return ProcessOutcome(0, "", "")

    english["fetch"] = fetch
    through("hearing-get", language="de")
    _over()
    assert through("hearing").getting.problem == "failed"


def test_no_agent_and_nothing_that_is_there_gets_a_language(english, through):
    with pytest.raises(HeinzelError):
        through("hearing-get", caller="agent", language="de")
    with pytest.raises(HeinzelError, match="nothing to get"):
        through("hearing-get", language="en")
    assert all(call[0][1] != "fetch" for call in english["calls"])


@pytest.mark.parametrize(
    ("sound", "why"),
    [(b"\0" * (MOST_BYTES + 2), "two minutes"), (b"\0" * 100, "too short"), (SECOND + b"\0", "too short")],
)
def test_what_is_no_recording_never_reaches_the_program(mac, sound, why):
    with pytest.raises(HeinzelError, match=why):
        words_of(sound)
    assert mac["calls"] == []


def test_what_is_not_base64_is_refused(mac, through):
    with pytest.raises(HeinzelError, match="did not arrive whole"):
        through("hear", sound="no base64!")


@pytest.mark.parametrize(
    "outcome",
    [
        ProcessOutcome(None, SECRET, SECRET),
        ProcessOutcome(1, SECRET, SECRET),
        ProcessOutcome(0, json.dumps({"heard": [{"language": "de-DE", "text": SECRET, "sure": 7}]}), SECRET),
        {"problem": "failed"},
    ],
)
def test_a_failure_says_nothing_of_what_was_said(mac, caplog, outcome):
    here()
    mac["hear"] = outcome
    with caplog.at_level(logging.DEBUG), pytest.raises(HeinzelError) as failed:
        words_of(SECOND)
    assert SECRET not in caplog.text
    assert SECRET not in str(failed.value)
    assert failed.value.__cause__ is None
    assert _hearing._waiting.acquire(blocking=False)
    _hearing._waiting.release()


def test_the_surer_language_is_kept():
    german = _Heard(language="de-DE", text="Ja, bitte.", sure=0.8, reads=0.9)
    english = _Heard(language="en-US", text="Yabba tea", sure=0.5, reads=0.6)
    assert surest([english, german]) is german
    assert surest([_Heard(language="de-DE", text=" ", sure=1, reads=1), english]) is english
    assert surest([]) is None


def test_stop_pressed_during_the_look_at_the_languages_holds(english, through):
    looking, go = threading.Event(), threading.Event()
    said = english["languages"]

    def look(_command, **_given):
        looking.set()
        assert go.wait(scaled(10))
        return ProcessOutcome(0, json.dumps(said), "")

    english["languages"] = look
    english["fetch"] = ProcessOutcome(0, '{"part": 1}', "")
    press = threading.Thread(target=_hearing.fetch, args=("de",))
    press.start()
    try:
        assert looking.wait(scaled(10))
        _hearing.stop_fetch()
    finally:
        go.set()
        press.join(scaled(10))
    _over()
    now = _hearing.fetching()
    assert (now.over, now.problem) == (True, "stopped")
    assert all(call[0][1] != "fetch" for call in english["calls"])


def test_a_look_that_breaks_leaves_no_download_that_never_runs(english, monkeypatch):
    def broken():
        raise OSError

    with monkeypatch.context() as patch:
        patch.setattr(_hearing, "here", broken)
        with pytest.raises(OSError):  # noqa: PT011 - any will do
            _hearing.fetch("de")
    assert _hearing.fetching() is None
    english["fetch"] = ProcessOutcome(0, '{"part": 1}', "")
    _hearing.fetch("de")
    _over()
    assert any(call[0][1] == "fetch" for call in english["calls"])

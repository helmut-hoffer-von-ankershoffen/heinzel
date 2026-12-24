"""Resumable notarization of the Mac app, driven with a fake notarytool."""

import importlib.util
import json
import sys
from pathlib import Path

import pytest

APPLE = Path(__file__).resolve().parents[3] / "apple"


def _load(name, file):
    spec = importlib.util.spec_from_file_location(name, APPLE / "scripts" / file)
    assert spec
    assert spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


notary = _load("apple_notary", "notary.py")
pytestmark = pytest.mark.unit
SUBMISSION = "5bc7e4c9-80a3-4fb6-bdf6-9c1250bcc053"
CREDS = ["--keychain-profile", "heinzel-release"]


class Clock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds


class FakeApple:
    """notarytool, recording every call."""

    def __init__(self, statuses=("Accepted",), *, clock=None):
        self.calls = []
        self.statuses = list(statuses)
        self.clock = clock

    def __call__(self, argv, timeout):
        argv = [str(arg) for arg in argv]
        self.calls.append(argv)
        assert argv[:2] == ["/usr/bin/xcrun", "notarytool"]
        command, argv = argv[2], argv[2:]
        if command == "submit":
            return notary.Result(0, json.dumps({"id": SUBMISSION, "message": "Successfully uploaded file"}))
        if command == "wait":
            if self.clock:
                self.clock.now += float(argv[argv.index("--timeout") + 1])
            return notary.Result(0, "")
        if command == "info":
            status = self.statuses.pop(0) if len(self.statuses) > 1 else self.statuses[0]
            if status == "offline":
                return notary.Result(1, "", "network down")
            return notary.Result(0, json.dumps({"id": SUBMISSION, "status": status}))
        if command == "log":
            return notary.Result(0, '{"issues": ["fixture issue"]}')
        raise AssertionError(argv)

    def named(self, *words):
        return [call for call in self.calls if all(word in call for word in words)]


# ----------------------------------------------------------------------------- notary.py
@pytest.fixture
def archive(tmp_path):
    path = tmp_path / "notarize.zip"
    path.write_bytes(b"signed app bytes")
    return path


def test_submit_records_the_submission_before_any_wait(archive, tmp_path):
    fake, record = FakeApple(), tmp_path / "notary.json"
    assert notary.submit(archive, record, CREDS, fake) == SUBMISSION
    saved = json.loads(record.read_text())
    assert saved["id"] == SUBMISSION
    assert saved["sha256"] == notary.digest(archive)
    assert saved["status"] == "In Progress"
    assert fake.named("submit") == [
        ["/usr/bin/xcrun", "notarytool", "submit", str(archive), *CREDS, "--no-wait", "--output-format", "json"]
    ]


def test_resumed_submit_of_the_same_bytes_never_submits_again(archive, tmp_path):
    fake, record = FakeApple(), tmp_path / "notary.json"
    notary.submit(archive, record, CREDS, fake)
    assert notary.submit(archive, record, CREDS, fake) == SUBMISSION
    assert len(fake.named("submit")) == 1


@pytest.mark.parametrize(
    ("change", "message"),
    [("bytes", "other bytes"), ("refused", "ended Invalid"), ("malformed", "malformed notary record")],
)
def test_submit_refuses_a_record_of_other_or_refused_bytes(archive, tmp_path, change, message):
    fake, record = FakeApple(), tmp_path / "notary.json"
    notary.submit(archive, record, CREDS, fake)
    saved = json.loads(record.read_text())
    if change == "bytes":
        archive.write_bytes(b"a second signature")
    elif change == "refused":
        saved["status"] = "Invalid"
    else:
        saved["id"] = "not-a-submission"
    if change != "bytes":
        record.write_text(json.dumps(saved))
    with pytest.raises(notary.NotaryError, match=message):
        notary.submit(archive, record, CREDS, fake)
    assert len(fake.named("submit")) == 1


def test_submit_without_an_id_writes_no_record(archive, tmp_path):
    record = tmp_path / "notary.json"

    def run(argv, timeout):
        return notary.Result(0, json.dumps({"message": "no id"}))

    with pytest.raises(notary.NotaryError, match="no submission id"):
        notary.submit(archive, record, CREDS, run)
    assert not record.exists()


def _waited(tmp_path, archive, statuses, budget=1500):
    clock = Clock()
    fake, record = FakeApple(statuses, clock=clock), tmp_path / "notary.json"
    notary.submit(archive, record, CREDS, fake)
    code = notary.wait(record, CREDS, budget, slice_seconds=600, run=fake, clock=clock, sleep=clock.sleep)
    return code, fake, json.loads(record.read_text())


def test_wait_returns_when_the_same_submission_is_accepted(tmp_path, archive):
    code, fake, saved = _waited(tmp_path, archive, ["In Progress", "Accepted"])
    assert code == 0
    assert saved["status"] == "Accepted"
    assert {call[3] for call in fake.named("info")} == {SUBMISSION}


def test_wait_past_its_budget_keeps_the_submission_and_exits_pending(tmp_path, archive):
    """Lesson 11: In Progress after the job's wait is no failure; the id stays for a later wait."""
    code, fake, saved = _waited(tmp_path, archive, ["In Progress"], budget=1200)
    assert code == notary.PENDING
    assert saved["id"] == SUBMISSION
    assert saved["status"] == "In Progress"
    assert sum(int(call[call.index("--timeout") + 1]) for call in fake.named("wait")) == 1200
    assert not fake.named("log")


def test_a_later_wait_resumes_and_is_accepted(tmp_path, archive):
    _waited(tmp_path, archive, ["In Progress"], budget=60)
    clock, fake = Clock(), FakeApple(["Accepted"])
    record = tmp_path / "notary.json"
    code = notary.wait(record, CREDS, 3600, run=fake, clock=clock, sleep=clock.sleep)
    assert code == 0
    assert not fake.named("submit")
    assert fake.named("wait")[0][3] == SUBMISSION


def test_refused_notarization_prints_apples_log(tmp_path, archive, capsys):
    code, _, saved = _waited(tmp_path, archive, ["Invalid"])
    assert code == 1
    assert saved["status"] == "Invalid"
    assert "fixture issue" in capsys.readouterr().err


def test_a_network_blip_while_reading_status_keeps_waiting(tmp_path, archive):
    code, _, _ = _waited(tmp_path, archive, ["offline", "Accepted"])
    assert code == 0


def test_unknown_status_fails_closed(tmp_path, archive):
    with pytest.raises(notary.NotaryError, match="unknown notary status"):
        _waited(tmp_path, archive, ["Mystery"])


def test_wait_without_a_record_fails(tmp_path):
    with pytest.raises(notary.NotaryError, match="no notary record"):
        notary.wait(tmp_path / "missing.json", CREDS, 10, run=FakeApple())


def test_mac_packaging_waits_for_its_recorded_submission_and_keeps_it_when_pending():
    script = (APPLE / "scripts/package-macos").read_text()
    submit = script.index("scripts/notary.py submit")
    waited = script.index("scripts/notary.py wait", submit)
    pending = script.index('cp -- "$stage/notarize.zip" "$stage/notary.json" "$HEINZEL_MAC_NOTARY_PENDING/"', waited)
    accepted = script.index("== Accepted", pending)
    assert accepted < script.index("stapler staple", accepted)
    assert "--wait --timeout" not in script
    resume = script.index('/usr/bin/ditto -x -k "$resume/notarize.zip" "$stage"')
    assert resume < script.index("xcodebuild -scheme Heinzel")
    # A resumed app is checked against this tag's version and revision before its submission is reused.
    assert script.index('verify-macos-developer-id.py "$app"') < submit

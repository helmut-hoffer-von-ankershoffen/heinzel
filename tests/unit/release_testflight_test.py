"""The iOS TestFlight upload of an accepted release from CI, against a fake App Store Connect (ADR 0172)."""

import plistlib
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit
ROOT = Path(__file__).resolve().parents[2]
VERSION = "0.9.59"
REVISION = "c" * 40


@pytest.fixture
def testflight(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / "scripts"))
    import release_testflight

    return release_testflight


class Clock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds


class FakeAsc:
    """apple/scripts/testflight, xcodebuild and the widget verifier."""

    def __init__(
        self, testflight, builds=(), *, processing=("PROCESSING", "VALID"), joins=True, beta_state="IN_BETA_TESTING"
    ):
        self.module = testflight
        self.builds = [dict(row) for row in builds]
        self.processing = list(processing)
        self.joins = joins
        self.beta_state = beta_state
        self.calls = []

    def __call__(self, argv, timeout, cwd=None):
        self.calls.append(list(argv))
        if argv[0] == "xcodebuild":
            archive = Path(argv[argv.index("-archivePath") + 1])
            config = Path(argv[argv.index("-xcconfig") + 1]).read_text()
            build = next(line.split(" = ")[1] for line in config.splitlines() if line.startswith("CURRENT_PROJECT"))
            app = archive / "Products/Applications/Heinzel.app"
            app.mkdir(parents=True)
            (app / "Info.plist").write_bytes(
                plistlib.dumps({"CFBundleShortVersionString": VERSION, "CFBundleVersion": build})
            )
            return self.module.Outcome(0)
        if argv[0] == "python3":
            return self.module.Outcome(0, "ok\n")
        verb, args = argv[5], argv[6:]
        return getattr(self, verb)(*args)

    def _line(self, row):
        group = "in-group" if row["in_group"] else "NOT-in-group"
        return f"{row['short']} ({row['build']}) {row['state']} expired={row['expired']} {group} id={row['id']}"

    def status(self, build=None):
        for row in self.builds:
            if row["short"] == VERSION and row["state"] not in {"VALID", "FAILED", "INVALID"} and self.processing:
                row["state"] = self.processing.pop(0)
                if row["state"] == "VALID" and self.joins:
                    row["in_group"] = True
        rows = [row for row in self.builds if build is None or row["build"] == build]
        return self.module.Outcome(0, "".join(self._line(row) + "\n" for row in rows))

    def upload(self, archive, *args):
        build = Path(archive).name.rsplit("-", 1)[1].removesuffix(".xcarchive")
        self.builds.append(
            {"short": VERSION, "build": build, "state": "PROCESSING", "expired": False, "in_group": False, "id": "new"}
        )
        return self.module.Outcome(0)

    def assign(self, build):
        for row in self.builds:
            if row["build"] == build:
                row["in_group"] = True
        return self.module.Outcome(0, f"assigned build {build}\n")

    def beta(self, build):
        return self.module.Outcome(0, f"build {build} internalBuildState={self.beta_state}\n")

    def notes(self, build, file):
        self.notes_text = Path(file).read_text()
        return self.module.Outcome(0, "notes set\n")

    def verbs(self):
        return [call[5] for call in self.calls if call[0] == "uv"]


def _row(build, short="0.9.58", state="VALID", expired=False, in_group=True):
    return {
        "short": short,
        "build": build,
        "state": state,
        "expired": expired,
        "in_group": in_group,
        "id": f"id{build}",
    }


def _checkout(tmp_path, version=VERSION):
    checkout = tmp_path / "checkout"
    (checkout / "apple/distribution").mkdir(parents=True)
    (checkout / "pyproject.toml").write_text(f'[project]\nname = "heinzel"\nversion = "{version}"\n')
    options = (ROOT / "apple/distribution/ExportOptions-testflight.plist").read_bytes()
    (checkout / "apple/distribution/ExportOptions-testflight.plist").write_bytes(options)
    notes = tmp_path / "notes.md"
    notes.write_text("Shorter waits.")
    return checkout, notes


def _publish(testflight, tmp_path, fake, wait=1800, version=VERSION):
    checkout, notes = _checkout(tmp_path, version)
    clock = Clock()
    step = testflight.Step(VERSION, REVISION, checkout, tmp_path / "work", fake, clock, clock.sleep)
    return step, step.publish(notes, wait)


def test_uploads_the_next_build_and_waits_until_testers_can_install_it(testflight, tmp_path):
    fake = FakeAsc(testflight, [_row("40"), _row("41", short="0.9.57")])
    _, result = _publish(testflight, tmp_path, fake)
    assert result.build == "42"
    assert result.uploaded
    assert (result.state, result.in_group, result.beta) == ("VALID", True, "IN_BETA_TESTING")
    assert fake.verbs()[:2] == ["status", "upload"]
    assert fake.verbs()[-1] == "notes"
    assert "assign" not in fake.verbs()
    assert fake.notes_text == "Heinzel 0.9.59\n\nShorter waits.\n"
    config = (tmp_path / "work/signing.xcconfig").read_text()
    assert "CURRENT_PROJECT_VERSION = 42" in config
    assert f"HEINZEL_SOURCE_REVISION = {REVISION}" in config
    assert "HZ_PROFILE_team_heinzel_apple = Heinzel iOS App Store Mini" in config
    upload = plistlib.loads((tmp_path / "work/ExportOptions-upload.plist").read_bytes())
    assert upload["manageAppVersionAndBuildNumber"] is False
    verify = next(call for call in fake.calls if call[0] == "python3")
    assert verify[2:] == [
        "archive",
        str(tmp_path / "work/Heinzel-0.9.59-42.xcarchive"),
        "--build",
        "42",
        "--revision",
        REVISION,
    ]


def test_an_existing_live_build_is_confirmed_never_uploaded_twice(testflight, tmp_path):
    fake = FakeAsc(testflight, [_row("40"), _row("42", short=VERSION, state="PROCESSING", in_group=False)])
    _, result = _publish(testflight, tmp_path, fake)
    assert result.build == "42"
    assert not result.uploaded
    assert "upload" not in fake.verbs()
    assert not any(call[0] == "xcodebuild" for call in fake.calls)


def test_a_build_automatic_distribution_misses_is_assigned_once(testflight, tmp_path):
    fake = FakeAsc(testflight, [_row("40")], joins=False)
    _, result = _publish(testflight, tmp_path, fake)
    assert fake.verbs().count("assign") == 1
    assert result.in_group


REFUSED = (
    'POST /v1/betaGroups/g1/relationships/builds: HTTP 422 {"errors": [{"status": "422", '
    '"code": "ENTITY_UNPROCESSABLE", "title": "Builds cannot be assigned to this internal group.", '
    '"detail": "Cannot add internal group to a build."}]}\n'
)


class LateGroup(FakeAsc):
    """0.9.55 build 34: the manual assignment races automatic distribution and App Store Connect refuses it."""

    def __init__(self, testflight, builds, *, refusal=REFUSED, joins_after=2):
        super().__init__(testflight, builds, joins=False)
        self.refusal = refusal
        self.joins_after = joins_after
        self.refused = False

    def assign(self, build):
        self.refused = True
        return self.module.Outcome(1, "", self.refusal)

    def status(self, build=None):
        if self.refused:
            self.joins_after -= 1
            if self.joins_after <= 0:
                for row in self.builds:
                    row["in_group"] = True
        return super().status(build)


def test_the_internal_group_refusal_is_read_again_until_the_build_is_in_the_group(testflight, tmp_path):
    """Bead yia89: the 422 means automatic distribution is adding the build; re-read, never a second upload."""
    fake = LateGroup(testflight, [_row("40")])
    _, result = _publish(testflight, tmp_path, fake)
    assert fake.verbs().count("assign") == 1
    assert fake.verbs().count("upload") == 1
    assert (result.state, result.in_group, result.beta) == ("VALID", True, "IN_BETA_TESTING")


def test_the_internal_group_refusal_still_fails_at_the_deadline_when_the_build_never_joins(testflight, tmp_path):
    fake = LateGroup(testflight, [_row("40")], joins_after=10**6)
    with pytest.raises(testflight.IosError, match=r"HTTP 422.*did not appear in the internal group"):
        _publish(testflight, tmp_path, fake, wait=600)
    assert fake.verbs().count("assign") == 1


@pytest.mark.parametrize(
    "refusal",
    [
        REFUSED.replace("HTTP 422", "HTTP 409"),
        REFUSED.replace("Cannot add internal group to a build.", "Something else."),
        "POST /v1/builds/b1/relationships/betaGroups: HTTP 422 " + REFUSED.partition("HTTP 422 ")[2],
        "network down\n",
    ],
)
def test_any_other_assignment_error_fails_at_once(testflight, tmp_path, refusal):
    fake = LateGroup(testflight, [_row("40")], refusal=refusal)
    with pytest.raises(testflight.IosError, match="testflight assign exited 1"):
        _publish(testflight, tmp_path, fake)


@pytest.mark.parametrize(
    ("builds", "message"),
    [
        ([_row("41", short=VERSION, state="FAILED"), _row("42", short=VERSION, state="INVALID")], "every build"),
        ([_row("41", short=VERSION), _row("42", short=VERSION, state="PROCESSING")], "2 live builds"),
        ([_row("41", short="None", state="PROCESSING")], "without a version"),
    ],
)
def test_ambiguous_or_failed_builds_stop_for_a_person(testflight, tmp_path, builds, message):
    fake = FakeAsc(testflight, builds)
    with pytest.raises(testflight.IosError, match=message):
        _publish(testflight, tmp_path, fake)
    assert "upload" not in fake.verbs()


def test_processing_that_fails_stops(testflight, tmp_path):
    fake = FakeAsc(testflight, [_row("40")], processing=["PROCESSING", "FAILED"])
    with pytest.raises(testflight.IosError, match="ended FAILED"):
        _publish(testflight, tmp_path, fake)


def test_a_beta_state_that_never_installs_stops(testflight, tmp_path):
    fake = FakeAsc(testflight, [_row("40")], beta_state="MISSING_EXPORT_COMPLIANCE")
    with pytest.raises(testflight.IosError, match="MISSING_EXPORT_COMPLIANCE"):
        _publish(testflight, tmp_path, fake)


def test_processing_past_the_wait_stops_and_a_rerun_resumes(testflight, tmp_path):
    fake = FakeAsc(testflight, [_row("40")], processing=["PROCESSING"] * 1000)
    with pytest.raises(testflight.IosError, match="rerun the job to resume"):
        _publish(testflight, tmp_path, fake, wait=300)
    fake.processing = ["VALID"]
    again = tmp_path / "again"
    again.mkdir()
    _, result = _publish(testflight, again, fake)
    assert not result.uploaded
    assert result.build == "41"
    assert fake.verbs().count("upload") == 1


def test_a_tag_of_another_version_is_refused_before_app_store_connect(testflight, tmp_path):
    fake = FakeAsc(testflight, [_row("40")])
    with pytest.raises(testflight.IosError, match="pyproject"):
        _publish(testflight, tmp_path, fake, version="0.9.58")
    assert fake.calls == []


def test_status_rows_parse_the_tools_format(testflight):
    rows = testflight.parse_status("0.9.59 (42) VALID expired=False in-group id=abc\nnoise\n")
    assert rows == [
        {"short": "0.9.59", "build": "42", "state": "VALID", "expired": False, "in_group": True, "id": "abc"}
    ]
    assert testflight.next_build(rows) == "43"
    assert testflight.next_build([]) == "1"

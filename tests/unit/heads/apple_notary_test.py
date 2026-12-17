"""Resumable notarization and the Electron Developer ID release, driven with fake notarytool, codesign and spctl."""

import importlib.util
import json
import plistlib
import sys
import tarfile
import zipfile
from argparse import Namespace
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
signer = _load("apple_sign_electron", "sign-electron.py")
pytestmark = pytest.mark.unit
SUBMISSION = "5bc7e4c9-80a3-4fb6-bdf6-9c1250bcc053"
VERSION = "0.9.59"
COMMIT = "c" * 40
TEAM = "ABCDEFGHIJ"
CREDS = ["--keychain-profile", "heinzel-release"]
MACHO = bytes.fromhex("cffaedfe") + b"fixture"
JIT = {"com.apple.security.cs.allow-jit": True}
MAIN = {**JIT, **{f"com.apple.security.device.{name}": True for name in ("audio-input", "bluetooth", "usb")}}


class Clock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds


class FakeApple:
    """notarytool, stapler, codesign, spctl, tar and ditto, recording every call."""

    def __init__(self, statuses=("Accepted",), *, clock=None, entitlements=None, details=None, gatekeeper=None):
        self.calls = []
        self.statuses = list(statuses)
        self.clock = clock
        self.entitlements = entitlements
        self.details = details or f"Authority=Developer ID Application: Fixture ({TEAM})\nTeamIdentifier={TEAM}\n"
        self.details += "" if details else "CodeDirectory v=20500 size=1 flags=0x10000(runtime) hashes=1+1\n"
        self.gatekeeper = gatekeeper if gatekeeper is not None else "accepted\nsource=Notarized Developer ID\n"

    def __call__(self, argv, timeout):
        argv = [str(arg) for arg in argv]
        self.calls.append(argv)
        tool = Path(argv[0]).name
        if tool == "xcrun":
            return self.xcrun(argv[1:], timeout)
        handler = getattr(self, tool)
        return handler(argv[1:])

    def xcrun(self, argv, timeout):
        if argv[0] == "stapler":
            return notary.Result(0, "ok\n")
        command = argv[1]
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

    def codesign(self, argv):
        if argv[:2] == ["-d", "--entitlements"]:
            main = argv[-1].endswith(f"/{signer.APP}")
            found = self.entitlements if self.entitlements is not None else (MAIN if main else JIT)
            return notary.Result(0, plistlib.dumps(found).decode())
        if argv[0] == "-dv":
            return notary.Result(0, "", self.details)
        return notary.Result(0)

    def spctl(self, argv):
        return notary.Result(0, "", f"{argv[-1]}: {self.gatekeeper}")

    def tar(self, argv):
        if argv[0] == "-xzf":
            with tarfile.open(argv[1]) as archive:
                archive.extractall(argv[3], filter="tar")
        else:
            archive, folder, name = argv[argv.index("-czf") + 1], argv[-2], argv[-1]
            with tarfile.open(archive, "w:gz") as stream:
                stream.add(Path(folder) / name, arcname=name)
        return notary.Result(0)

    def ditto(self, argv):
        if argv[:2] == ["-c", "-k"]:
            source, target = Path(argv[3]), argv[4]
            with zipfile.ZipFile(target, "w") as stream:
                for path in sorted(source.rglob("*")):
                    stream.write(path, Path(source.name) / path.relative_to(source))
        else:
            with zipfile.ZipFile(argv[2]) as stream:
                stream.extractall(argv[3])  # noqa: S202 - the test wrote this zip
        return notary.Result(0)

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


# ----------------------------------------------------------------------------- sign-electron.py
def _plist(path, executable, identifier, version=VERSION):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(
        plistlib.dumps(
            {"CFBundleExecutable": executable, "CFBundleIdentifier": identifier, "CFBundleShortVersionString": version}
        )
    )


def _code(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(MACHO)


def _source(tmp_path, *, version=VERSION, tamper=False):
    build = tmp_path / "build"
    app = build / signer.APP / "Contents"
    _plist(app / "Info.plist", "Heinzelmaennchen", signer.BUNDLE_ID, version)
    _code(app / "MacOS" / "Heinzelmaennchen")
    framework = app / "Frameworks" / "Electron Framework.framework"
    _code(framework / "Versions" / "A" / "Electron Framework")
    _code(framework / "Versions" / "A" / "Libraries" / "libEGL.dylib")
    _code(framework / "Versions" / "A" / "Helpers" / "chrome_crashpad_handler")
    (framework / "Versions" / "A" / "Resources").mkdir(parents=True)
    (framework / "Versions" / "A" / "Resources" / "icudtl.dat").write_bytes(b"data, not code")
    (framework / "Electron Framework").symlink_to("Versions/A/Electron Framework")
    helper = app / "Frameworks" / "Heinzelmaennchen Helper (Renderer).app" / "Contents"
    _plist(helper / "Info.plist", "Heinzelmaennchen Helper (Renderer)", signer.BUNDLE_ID + ".helper.Renderer")
    _code(helper / "MacOS" / "Heinzelmaennchen Helper (Renderer)")
    source = tmp_path / "electron-source"
    source.mkdir()
    archive = source / f"heinzel-desktop-{VERSION}-darwin-arm64.tar.gz"
    with tarfile.open(archive, "w:gz") as stream:
        stream.add(build / signer.APP, arcname=signer.APP)
    manifest = signer.manifest_for(VERSION, COMMIT, archive)
    if tamper:
        manifest["archive"]["sha256"] = "0" * 64
    (source / "desktop-artifact-manifest.json").write_text(json.dumps(manifest))
    return source


def _args(tmp_path, **overrides):
    values = {
        "source": tmp_path / "electron-source",
        "output": tmp_path / "desktop-release",
        "version": VERSION,
        "commit": COMMIT,
        "team": TEAM,
        "keychain_profile": "heinzel-release",
        "keychain": "/fixture/signing.keychain-db",
        "entitlements": signer.ENTITLEMENTS,
        "helper_entitlements": signer.HELPER_ENTITLEMENTS,
        "budget": 1500.0,
        "pending": tmp_path / "pending",
        "resume": None,
    }
    values.update(overrides)
    return Namespace(**values)


def _release(tmp_path, fake, **overrides):
    clock = fake.clock or Clock()
    return signer.release(_args(tmp_path, **overrides), fake, clock=clock, sleep=clock.sleep)


def test_entitlements_are_the_minimal_documented_set():
    """Electron's documented minimum is allow-jit; the main app adds only the devices it uses (ADR 0172)."""
    assert plistlib.loads(signer.ENTITLEMENTS.read_bytes()) == MAIN
    assert plistlib.loads(signer.HELPER_ENTITLEMENTS.read_bytes()) == JIT
    for path in (signer.ENTITLEMENTS, signer.HELPER_ENTITLEMENTS):
        granted = plistlib.loads(path.read_bytes())
        assert "com.apple.security.cs.allow-unsigned-executable-memory" not in granted
        assert "com.apple.security.cs.disable-library-validation" not in granted
        assert "com.apple.security.get-task-allow" not in granted


def test_electron_release_is_signed_inside_out_notarized_stapled_and_bound(tmp_path):
    _source(tmp_path)
    fake = FakeApple()
    assert _release(tmp_path, fake) == 0
    signed = [Path(call[-1]) for call in fake.named("--force")]
    names = [path.name for path in signed]
    assert names[-1] == signer.APP
    assert names.index("libEGL.dylib") < names.index("Electron Framework.framework") < len(names) - 1
    assert names.index("chrome_crashpad_handler") < names.index("Electron Framework.framework")
    assert "Heinzelmaennchen Helper (Renderer).app" in names
    assert "Heinzelmaennchen" not in names  # main executables are covered by their bundle's signature
    assert "icudtl.dat" not in names
    for call in fake.named("--force"):
        assert call[1:7] == ["--force", "--timestamp", "--options", "runtime", "--sign", "Developer ID Application"]
        assert ("--entitlements" in call) == call[-1].endswith(".app")
        if call[-1].endswith(".app"):
            main = call[-1].endswith(f"/{signer.APP}")
            assert call[call.index("--entitlements") + 1] == str(
                signer.ENTITLEMENTS if main else signer.HELPER_ENTITLEMENTS
            )
    assert len(fake.named("submit")) == 1
    stapled = fake.named("stapler", "staple")
    assert stapled
    assert fake.calls.index(stapled[0]) > fake.calls.index(fake.named("info")[-1])
    assert len(fake.named("/usr/sbin/spctl")) == 2  # the stapled app and its extracted archive
    output = tmp_path / "desktop-release"
    archive = output / f"heinzel-desktop-{VERSION}-darwin-arm64.tar.gz"
    manifest = json.loads((output / "desktop-artifact-manifest.json").read_text())
    assert manifest == signer.manifest_for(VERSION, COMMIT, archive)
    assert fake.named("-czf")[0][1:6] == signer.TAR_FLAGS


@pytest.mark.parametrize(
    ("setup", "message"),
    [
        ({"tamper": True}, "differs from its manifest"),
        ({"version": "0.9.58"}, "bundle identity"),
    ],
)
def test_electron_release_refuses_a_foreign_source_before_signing(tmp_path, setup, message):
    _source(tmp_path, **setup)
    fake = FakeApple()
    with pytest.raises(signer.SigningError, match=message):
        _release(tmp_path, fake)
    assert not fake.named("--force")
    assert not fake.named("submit")


@pytest.mark.parametrize(
    ("fake", "message"),
    [
        (FakeApple(entitlements={**MAIN, "com.apple.security.get-task-allow": True}), "entitlements other than"),
        (FakeApple(entitlements=MAIN), "entitlements other than"),  # a helper with the main app's devices
        (FakeApple(entitlements={}), "entitlements other than"),
        (
            FakeApple(details=f"Authority=Developer ID Application: X\nTeamIdentifier={TEAM}\nflags=0x0(none)\n"),
            "runtime",
        ),
        (
            FakeApple(
                details="Authority=Developer ID Application: X\nTeamIdentifier=KLMNOPQRST\nflags=0x10000(runtime)\n"
            ),
            "team",
        ),
    ],
)
def test_electron_release_refuses_a_wrong_signature_before_submission(tmp_path, fake, message):
    _source(tmp_path)
    with pytest.raises(signer.SigningError, match=message):
        _release(tmp_path, fake)
    assert not fake.named("submit")
    assert not (tmp_path / "desktop-release").exists()


def test_electron_release_refuses_an_app_gatekeeper_does_not_see_notarized(tmp_path):
    _source(tmp_path)
    fake = FakeApple(gatekeeper="accepted\nsource=Developer ID\n")
    with pytest.raises(signer.SigningError, match="Gatekeeper"):
        _release(tmp_path, fake)
    assert not (tmp_path / "desktop-release").exists()


def test_electron_release_refused_by_apple_publishes_nothing(tmp_path):
    _source(tmp_path)
    assert _release(tmp_path, FakeApple(["Invalid"])) == 1
    assert not (tmp_path / "desktop-release").exists()


def test_pending_electron_notarization_resumes_the_same_submission_without_resigning(tmp_path):
    _source(tmp_path)
    clock = Clock()
    first = FakeApple(["In Progress"], clock=clock)
    assert _release(tmp_path, first, budget=600.0) == notary.PENDING
    pending = tmp_path / "pending"
    assert json.loads((pending / "notary.json").read_text())["id"] == SUBMISSION
    assert (pending / "notarize.zip").is_file()
    assert not (tmp_path / "desktop-release").exists()
    second = FakeApple(["Accepted"])
    assert _release(tmp_path, second, resume=pending, pending=None) == 0
    assert not second.named("--force")
    assert not second.named("submit")
    assert second.named("wait")[0][3] == SUBMISSION
    assert (tmp_path / "desktop-release" / "desktop-artifact-manifest.json").is_file()


def test_main_turns_a_refusal_into_exit_one(tmp_path, capsys):
    assert (
        signer.main(
            [
                str(tmp_path / "missing"),
                str(tmp_path / "out"),
                "--version",
                VERSION,
                "--commit",
                COMMIT,
                "--team",
                TEAM,
                "--keychain-profile",
                "p",
            ]
        )
        == 1
    )
    assert "error:" in capsys.readouterr().err


@pytest.mark.parametrize(
    ("version", "accepted"),
    [("0.9.99", True), ("0.9.99rc1", True), ("0.9.99rc0", False), ("0.9.99rc01", False), ("v0.9.99", False)],
)
def test_a_release_candidate_passes_the_version_gate_and_a_malformed_version_does_not(tmp_path, version, accepted):
    """Publish signs a candidate's Electron app like a final's (ADR 0114); only the source check stops this run."""
    fake = FakeApple()
    with pytest.raises(signer.SigningError, match="source desktop manifest" if accepted else "expected X.Y.Z"):
        _release(tmp_path, fake, version=version)
    assert not fake.named("--force")

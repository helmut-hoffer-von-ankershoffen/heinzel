"""The desktop seal and quarantine rules, against a scripted codesign/xattr/spctl that never touches a real app."""

import inspect
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from types import SimpleNamespace

import pytest

from heinzel.heads import _desktop_installation as desktop
from heinzel.heads import _desktop_seal as seal

pytestmark = pytest.mark.unit


@dataclass
class FakeMac:
    """Plays codesign, xattr and spctl for one bundle path; records every call."""

    sealed: bool = True
    signable: bool = True
    quarantine: str | None = None
    ours: bool = True
    notarized: bool = True
    tools: bool = True
    calls: list[tuple[str, ...]] = field(default_factory=list)

    def run(self, *command: str) -> subprocess.CompletedProcess[str]:
        self.calls.append(command)
        if not self.tools:
            raise FileNotFoundError(command[0])
        tool, *args = command
        if tool == "/usr/bin/codesign" and args[0] == "--verify":
            rule = next((arg for arg in args if arg.startswith("-R=")), "")
            ok = self.sealed and (self.ours or not rule) and (self.notarized or "notarized" not in rule)
            err = "" if ok else "code has no resources but signature indicates they must be present"
            return subprocess.CompletedProcess(command, 0 if ok else 1, "", err)
        if tool == "/usr/bin/codesign":
            self.sealed = self.signable
            return subprocess.CompletedProcess(command, 0, "", "replacing existing signature")
        if tool == "/usr/bin/xattr" and args[0] == "-p":
            found = self.quarantine is not None
            return subprocess.CompletedProcess(command, 0 if found else 1, f"{self.quarantine}\n" if found else "", "")
        if tool == "/usr/bin/xattr" and args[0] == "-w":
            self.quarantine = args[2]
            return subprocess.CompletedProcess(command, 0, "", "")
        if tool == "/usr/bin/xattr" and args[0] == "-d":
            self.quarantine = None
            return subprocess.CompletedProcess(command, 0, "", "")
        if tool == "/usr/sbin/spctl":
            return subprocess.CompletedProcess(command, 3, "", f"{args[-1]}: rejected")
        raise AssertionError(command)


@pytest.fixture
def mac(monkeypatch):
    fake = FakeMac()
    monkeypatch.setattr(seal, "_run", fake.run)
    return fake


BUNDLE = Path("/nonexistent/Heinzelmaennchen.app")


@pytest.mark.parametrize(
    ("value", "state"),
    [(None, "none"), ("0081;00000000;Heinzel;", "ours"), ("0083;65f0c1a2;Safari;ABC", "other")],
)
def test_only_our_own_quarantine_mark_is_removed(mac, value, state):
    mac.quarantine = value
    assert seal.quarantine_state(BUNDLE) == state
    assert seal.clear_our_quarantine(BUNDLE) is (state == "ours")
    assert mac.quarantine == (None if state == "ours" else value)


def test_keep_quarantine_writes_the_heinzel_mark(mac):
    seal.mark_quarantined(BUNDLE)
    assert seal.quarantine_state(BUNDLE) == "ours"


@pytest.mark.parametrize(
    ("sealed", "quarantine", "opens", "words"),
    [
        (True, None, True, "double-click opens"),
        (True, "0081;00000000;Heinzel;", True, "Open Anyway"),
        (False, "0081;00000000;Heinzel;", False, "damaged"),
    ],
)
def test_the_report_says_in_plain_words_what_macos_will_do(mac, sealed, quarantine, opens, words):
    mac.sealed, mac.quarantine = sealed, quarantine
    report = seal.inspect_bundle(BUNDLE)
    assert report.opens is opens
    assert words in " ".join(report.lines())
    assert "rejected" in report.gatekeeper


@pytest.mark.parametrize("keep", [False, True])
def test_the_installer_takes_a_signed_and_notarized_app_and_quarantines_only_on_request(mac, keep):
    desktop._prepare_for_gatekeeper(BUNDLE, keep_quarantine=keep)
    assert seal.quarantine_state(BUNDLE) == ("ours" if keep else "none")
    first, second, *_ = mac.calls
    assert first[:4] == ("/usr/bin/codesign", "--verify", "--deep", "--strict")
    assert f'certificate leaf[subject.OU] = "{seal.TEAM}"' in first[4]
    assert second[2] == f"{first[4]} and notarized"


@pytest.mark.parametrize(
    ("changes", "why"),
    [
        ({"sealed": False}, "not signed by this project, or was changed since"),
        ({"ours": False}, "not signed by this project, or was changed since"),
        ({"notarized": False}, "Apple's notarization of it can't be confirmed"),
        ({"tools": False}, "macOS could not check its signature"),
    ],
)
def test_an_app_that_is_not_ours_is_refused_and_never_sealed_here(mac, changes, why):
    for name, value in changes.items():
        setattr(mac, name, value)
    with pytest.raises(seal.ForeignAppError, match=why) as caught:
        desktop._prepare_for_gatekeeper(BUNDLE, keep_quarantine=False)
    assert "Your present app is unchanged." in caught.value.problem.happened
    assert not any("--sign" in call for call in mac.calls)


def test_no_setting_and_no_variable_can_turn_the_check_off(mac, monkeypatch):
    mac.ours = False
    for name in ("HZ_DESKTOP_ISOLATED", "HZ_DEV", "HZ_DESKTOP_TEAM", "HZ_DESKTOP_UNSIGNED"):
        monkeypatch.setenv(name, "1")
    with pytest.raises(seal.ForeignAppError):
        seal.require_release(BUNDLE)
    source = inspect.getsource(seal)
    assert "environ" not in source
    assert "import Settings" not in source


@pytest.fixture
def owned(monkeypatch, tmp_path):
    """An owned installation whose bundle is never created on disk, so nothing can be launched or registered."""
    monkeypatch.setattr(desktop, "_check_platform", lambda: None)
    monkeypatch.setattr(desktop, "SYSTEM_APPLICATIONS", tmp_path / "no-system-Applications")
    record = SimpleNamespace(release="1.0.0", executable="/bin/hz", flavor="electron")
    monkeypatch.setattr(desktop, "_owned_installation", lambda *_: record)
    monkeypatch.setattr(desktop, "_in_use", lambda _: False)
    monkeypatch.setattr(desktop, "_sync_tree", lambda _: None)
    return tmp_path


def test_doctor_reports_without_changing_anything(mac, owned):
    mac.sealed, mac.quarantine = False, "0081;00000000;Heinzel;"
    report, repairs = desktop.doctor_desktop(home=owned)
    assert report is not None
    assert not report.opens
    assert repairs == []
    assert report.quarantine == "ours"
    assert not any(call[1] in {"--force", "-d", "-w"} for call in mac.calls)


def test_doctor_fix_leaves_a_genuine_app_and_clears_only_our_mark(mac, owned, monkeypatch):
    mac.quarantine = "0081;00000000;Heinzel;"
    monkeypatch.setattr(desktop, "_install_release", lambda *_a, **_k: pytest.fail("nothing is wrong with it"))
    report, repairs = desktop.doctor_desktop(fix=True, home=owned)
    assert report is not None
    assert (report.opens, report.quarantine, len(repairs)) == (True, "none", 1)


@pytest.mark.parametrize("wrong", ["sealed", "ours", "notarized"])
def test_doctor_fix_installs_a_changed_app_again_and_never_seals_it(mac, owned, monkeypatch, wrong):
    """It sealed a changed app with a local signature: then nobody could see any more that it was changed."""
    setattr(mac, wrong, False)
    installs = []

    def install(version, executable, *_args, **options):
        installs.append((version, str(executable), options["repair"]))
        setattr(mac, wrong, True)
        return "updated"

    monkeypatch.setattr(desktop, "_install_release", install)
    report, repairs = desktop.doctor_desktop(fix=True, home=owned)
    assert installs == [("1.0.0", "/bin/hz", True)]
    assert report is not None
    assert (report.opens, report.foreign) == (True, None)
    assert "Installed the published app 1.0.0 again." in repairs[0]
    assert not any("--sign" in call for call in mac.calls)


def test_doctor_fix_without_a_network_changes_nothing_and_says_so(mac, owned, monkeypatch):
    mac.sealed = False

    def offline(*_args, **_options):
        raise OSError("no route to host")  # noqa: EM101, TRY003 - as the system words it

    monkeypatch.setattr(desktop, "_install_release", offline)
    with pytest.raises(desktop.DesktopInstallationError, match=r"nothing was changed: no route to host") as caught:
        desktop.doctor_desktop(fix=True, home=owned)
    assert "changed since" in str(caught.value)
    assert not any(call[1] in {"--force", "-d", "-w"} for call in mac.calls)


def test_doctor_says_when_a_working_app_is_not_the_published_one(mac, owned):
    mac.ours = False
    report, _ = desktop.doctor_desktop(home=owned)
    assert report is not None
    assert report.opens
    assert "not the published app: it is not signed by this project" in " ".join(report.lines())


def test_doctor_fix_refuses_while_the_app_runs(mac, owned, monkeypatch):
    monkeypatch.setattr(desktop, "_in_use", lambda _: True)
    mac.sealed = False
    with pytest.raises(desktop.DesktopInstallationError, match="Quit"):
        desktop.doctor_desktop(fix=True, home=owned)
    assert not mac.sealed


def test_doctor_without_an_owned_app_reports_nothing(mac, owned, monkeypatch):
    monkeypatch.setattr(desktop, "_owned_installation", lambda *_: None)
    assert desktop.doctor_desktop(fix=True, home=owned) == (None, [])
    assert mac.calls == []


@pytest.mark.parametrize(("sealed", "code"), [(True, 0), (False, 1)])
def test_hz_app_doctor_prints_the_state_and_fails_when_macos_would_refuse(mac, owned, monkeypatch, sealed, code):
    import io

    import typer
    from rich.console import Console

    from heinzel.heads.cli import _app

    mac.sealed = sealed
    monkeypatch.setenv("HOME", str(owned))  # the command reads Path.home(); never the real profile
    out, err = io.StringIO(), io.StringIO()
    try:
        _app._doctor(Console(file=out, width=200), Console(file=err, width=200), fix=False)
        status = 0
    except typer.Exit as exit_:
        status = exit_.exit_code
    assert status == code
    assert "Signature:" in out.getvalue()
    assert ("doctor --fix" in err.getvalue()) is not sealed


@pytest.mark.parametrize(("sealed", "code"), [(True, 0), (False, 1)])
def test_hz_app_doctor_json_reports_the_same_facts(mac, owned, monkeypatch, sealed, code):
    import io
    import json

    import typer
    from rich.console import Console

    from heinzel.heads.cli import _app

    mac.sealed = sealed
    monkeypatch.setenv("HOME", str(owned))  # the command reads Path.home(); never the real profile
    out, err = io.StringIO(), io.StringIO()
    try:
        _app._doctor(Console(file=out, width=200), Console(file=err, width=200), fix=False, as_json=True)
        status = 0
    except typer.Exit as exit_:
        status = exit_.exit_code
    assert status == code
    state = json.loads(out.getvalue())
    assert state["installed"] is True
    assert state["opens"] is sealed
    assert (state["signature_problem"] is None) is sealed
    assert state["quarantine"] in {"none", "ours", "other"}
    assert state["repairs"] == []


@pytest.mark.parametrize(("keep", "words"), [(False, "double-click"), (True, "asks once")])
def test_the_sealed_row_is_honest_about_trust(keep, words):
    from heinzel.heads import _desktop_messages as copy

    row = copy.install_rows(keep_quarantine=keep)(copy.CHECK_SEAL)
    assert row is not None
    assert row.label == "Signed"
    assert row.detail.startswith("by this project, notarized by Apple; ")
    assert words in row.detail

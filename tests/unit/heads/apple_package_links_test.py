"""Mac package capability and signing choices without running Xcode."""

import json
import os
import plistlib
import re
import shutil
import subprocess
import tarfile
import tomllib
from datetime import UTC, datetime
from pathlib import Path

import pytest

from heinzel.testing import scaled

pytestmark = pytest.mark.unit
ROOT = Path(__file__).resolve().parents[3]
SCRIPT = ROOT / "apple" / "scripts" / "package-macos"
VERSION = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]["version"]


@pytest.mark.parametrize("prefix", ["", "ABCDEFGHIJ"])
def test_site_prefix_does_not_enable_mac_https(tmp_path, prefix):
    xcode = tmp_path / "xcodebuild"
    xcode.write_text('#!/bin/sh\nprintf "%s\\n" "$@" > "$ARGS_FILE"\nexit 42\n')
    xcode.chmod(0o700)
    args = tmp_path / "args"
    env = {
        **os.environ,
        "PATH": f"{tmp_path}:{os.environ['PATH']}",
        "ARGS_FILE": str(args),
        "APPLE_APPLICATION_IDENTIFIER_PREFIX": prefix,
        "HEINZEL_HTTPS_LINKS": "",
        "HEINZEL_ICLOUD_SIGN_IN": "",
    }
    result = subprocess.run([str(SCRIPT)], env=env, capture_output=True, check=False, timeout=scaled(30))
    assert result.returncode == 42
    built = args.read_text().splitlines()
    assert "HEINZEL_HTTPS_LINKS=NO" in built
    assert "HEINZEL_ICLOUD_SIGN_IN=NO" in built
    assert f"MARKETING_VERSION={VERSION}" in built
    assert any(re.fullmatch(r"HEINZEL_SOURCE_REVISION=[0-9a-f]{40}", arg) for arg in built)


def test_version_other_than_pyproject_refused_before_build():
    result = subprocess.run([str(SCRIPT), "1.2.3"], capture_output=True, text=True, check=False, timeout=scaled(30))
    assert result.returncode == 2
    assert f"differs from pyproject.toml ({VERSION})" in result.stderr


def test_developer_id_build_uses_only_explicit_app_and_widget_entitlements(tmp_path):
    xcode = tmp_path / "xcodebuild"
    xcode.write_text('#!/bin/sh\nprintf "%s\\n" "$@" > "$ARGS_FILE"\nexit 42\n')
    xcode.chmod(0o700)
    args = tmp_path / "args"
    env = {
        **os.environ,
        "PATH": f"{tmp_path}:{os.environ['PATH']}",
        "ARGS_FILE": str(args),
        "HEINZEL_MAC_DISTRIBUTION": "developer-id",
        "HEINZEL_MAC_SIGNING_TEAM": "ABCDEFGHIJ",
        "HEINZEL_MAC_NOTARY_PROFILE": "Fixture notarization",
        "HEINZEL_MAC_PROFILE": "",
        "HEINZEL_MAC_WIDGET_PROFILE": "",
        "HEINZEL_MAC_WIDGET_REFRESH": "NO",
        "HEINZEL_HTTPS_LINKS": "NO",
        "HEINZEL_ICLOUD_SIGN_IN": "NO",
    }
    result = subprocess.run([str(SCRIPT)], env=env, capture_output=True, check=False, timeout=scaled(30))
    assert result.returncode == 42
    built = args.read_text().splitlines()
    assert "CODE_SIGN_IDENTITY=Developer ID Application" in built
    assert "CODE_SIGN_INJECT_BASE_ENTITLEMENTS=NO" in built
    assert "HEINZEL_MAC_ENTITLEMENTS=App/MacWidgetApp.entitlements" in built
    assert "HEINZEL_MAC_WIDGET_ENTITLEMENTS=Widgets/MacWidgetGroup.entitlements" in built


def test_explicit_https_refused_before_build():
    env = {**os.environ, "HEINZEL_HTTPS_LINKS": "YES", "HEINZEL_MAC_SIGNING_TEAM": "ABCDEFGHIJ"}
    result = subprocess.run([str(SCRIPT)], env=env, capture_output=True, text=True, check=False, timeout=scaled(30))
    assert result.returncode == 2
    assert "Associated Domains" in result.stderr


@pytest.mark.parametrize(
    "overrides",
    [
        {},
        {"HEINZEL_MAC_SIGNING_TEAM": ""},
        {"HEINZEL_MAC_PROFILE": ""},
        {"HEINZEL_MAC_WIDGET_PROFILE": ""},
        {"HEINZEL_MAC_WIDGET_PROFILE": "Fixture Mac app"},
    ],
    ids=["complete", "team-missing", "app-profile-missing", "widget-profile-missing", "same-profile"],
)
def test_icloud_mac_packaging_requires_separate_profiles_and_passes_them_to_xcode(tmp_path, overrides):
    xcode = tmp_path / "xcodebuild"
    xcode.write_text('#!/bin/sh\nprintf "%s\\n" "$@" > "$ARGS_FILE"\nexit 42\n')
    xcode.chmod(0o700)
    args = tmp_path / "args"
    env = {
        **os.environ,
        "PATH": f"{tmp_path}:{os.environ['PATH']}",
        "ARGS_FILE": str(args),
        "HEINZEL_HTTPS_LINKS": "NO",
        "HEINZEL_ICLOUD_SIGN_IN": "YES",
        "HEINZEL_MAC_SIGNING_TEAM": "ABCDEFGHIJ",
        "HEINZEL_MAC_PROFILE": "Fixture Mac app",
        "HEINZEL_MAC_WIDGET_PROFILE": "Fixture widget",
        **overrides,
    }
    result = subprocess.run([str(SCRIPT)], env=env, capture_output=True, check=False, timeout=scaled(30))
    if overrides:
        assert result.returncode == 2
        assert b"requires" in result.stderr
        assert not args.exists()
        return
    assert result.returncode == 42
    assert {
        "DEVELOPMENT_TEAM=ABCDEFGHIJ",
        "CODE_SIGN_STYLE=Manual",
        "CODE_SIGN_IDENTITY=Apple Development",
        "HEINZEL_ICLOUD_SIGN_IN=YES",
        "HEINZEL_MAC_ENTITLEMENTS=App/MacCloudSignIn.entitlements",
        "HEINZEL_MAC_WIDGET_ENTITLEMENTS=Widgets/MacWidgetGroup.entitlements",
        "HEINZEL_MAC_PROFILE=Fixture Mac app",
        "HEINZEL_MAC_WIDGET_PROFILE=Fixture widget",
    } <= set(args.read_text().splitlines())


@pytest.mark.parametrize(
    ("problem", "expected"),
    [
        (None, ""),
        ("missing", "no embedded provisioning profile"),
        ("profile-link", "signing metadata escapes the bundle"),
        ("platform", "does not authorize macOS"),
        ("team", "profile signing team differs"),
        ("identifier", "application identifiers differ"),
        ("keychain", "Keychain group differs"),
        ("push", "push environment differs"),
        ("group", "app group differs"),
        ("certificate", "does not authorize the signing certificate"),
        ("expired", "profile is expired"),
        ("signature", "could not read or verify the signing metadata"),
    ],
)
@pytest.mark.parametrize("existing", [None, b"previous verified package"])
def test_mac_packaging_promotes_only_the_verified_archive(tmp_path, problem, expected, existing):
    apple = tmp_path / "apple"
    scripts = apple / "scripts"
    scripts.mkdir(parents=True)
    (tmp_path / "pyproject.toml").write_text(f'version = "{VERSION}"\n')
    package = scripts / SCRIPT.name
    source = SCRIPT.read_text()
    for tool in ("ditto", "codesign", "tar", "plutil"):
        source = source.replace(f"/usr/bin/{tool}", f"fixture-{tool}")
    package.write_text(source)
    out = apple / ".build" / "package"
    app = out / "Build" / "Products" / "Release" / "Heinzel.app"
    widget = app / "Contents" / "PlugIns" / "HeinzelWidgets.appex" / "Contents"
    widget.mkdir(parents=True)
    verifier = SCRIPT.with_name("verify-macos-cloud.py").read_text()
    for tool in ("codesign", "security"):
        verifier = verifier.replace(f"/usr/bin/{tool}", f"fixture-{tool}")
    (scripts / "verify-macos-cloud.py").write_text(verifier)
    _write_signing_fixture(app / "Contents", widget=False, problem=problem)
    _write_signing_fixture(widget, widget=True, problem=problem)
    final = out / f"heinzel-desktop-swift-{VERSION}-darwin-arm64.tar.gz"
    previous = tmp_path / "previous"
    if existing is not None:
        previous.write_bytes(existing)
        final.write_bytes(existing)
    commands = {
        "xcodebuild": "exit 0",
        "git": "printf '%040d\\n' 1",
        "fixture-ditto": 'cp -R "$1" "$2"',
        "fixture-codesign": """
            for last; do :; done
            case "$*" in
                *--entitlements*) exec cat "$last/Contents/fixture-entitlements.plist" ;;
                *--extract-certificates*) printf 'Public certificate' > "${2#*=}0"; exit ;;
                *-R=*) if [ "$PROBLEM" = signature ]; then exit 1; fi ;;
            esac
            if [ -f "$PREVIOUS" ]; then cmp "$PREVIOUS" "$FINAL"; else test ! -e "$FINAL"; fi
        """,
        "fixture-security": 'exec cat "$4"',
        "fixture-tar": 'if [ "$1" = --format=pax ]; then shift 5; fi\nexec /usr/bin/tar "$@"',
        "fixture-plutil": (
            'case "$2" in HeinzelHTTPSLinks) echo NO ;; HeinzelCloudSignIn) echo YES ;; *) exit 2 ;; esac'
        ),
    }
    for name, command in commands.items():
        stub = tmp_path / name
        stub.write_text(f"#!/bin/sh\n{command}\n")
        stub.chmod(0o700)
    env = {
        **os.environ,
        "PATH": f"{tmp_path}:{os.environ['PATH']}",
        "FINAL": str(final),
        "PROBLEM": problem or "",
        "PREVIOUS": str(previous),
        "HEINZEL_HTTPS_LINKS": "NO",
        "HEINZEL_ICLOUD_SIGN_IN": "YES",
        "HEINZEL_MAC_SIGNING_TEAM": "ABCDEFGHIJ",
        "HEINZEL_MAC_PROFILE": "Fixture app",
        "HEINZEL_MAC_WIDGET_PROFILE": "Fixture widget",
    }
    result = subprocess.run(["bash", str(package)], env=env, capture_output=True, check=False, timeout=scaled(30))
    assert not list(out.glob(".package.*"))
    if problem:
        assert result.returncode == 1
        assert expected in result.stderr.decode()
        assert result.stdout == b""
        assert (final.read_bytes() if final.exists() else None) == existing
        return
    assert result.returncode == 0, result.stderr
    assert result.stdout.decode().strip() == str(final)
    with tarfile.open(final) as archive:
        profile = "Heinzelmaennchen.app/Contents/PlugIns/HeinzelWidgets.appex/Contents/embedded.provisionprofile"
        assert profile in archive.getnames()


def _write_signing_fixture(contents: Path, *, widget: bool, problem: str | None) -> None:
    """Fictional decoded Mac profiles and code entitlements, with independent input fields."""
    team, prefix = "ABCDEFGHIJ", "1234567890"
    bundle = "team.heinzel.apple.widgets" if widget else "team.heinzel.apple"
    app_id = f"{prefix}.{bundle}"
    signed = {
        "com.apple.application-identifier": app_id,
        "com.apple.developer.team-identifier": team,
        "com.apple.security.application-groups": [f"{team}.team.heinzel.apple.activity"],
    }
    authorized = {"com.apple.application-identifier": app_id, "com.apple.developer.team-identifier": team}
    if widget:
        signed["com.apple.security.app-sandbox"] = True
    else:
        signed["com.apple.security.device.audio-input"] = True
        signed["com.apple.security.device.camera"] = True
        signed["com.apple.security.personal-information.location"] = True
        signed["keychain-access-groups"] = [app_id, f"{prefix}.team.heinzel.push", f"{prefix}.team.heinzel.ai-key"]
        # The fixture package is an Apple Development build (the script's default): development pushes only.
        signed["com.apple.developer.aps-environment"] = "development"
        authorized["keychain-access-groups"] = [f"{prefix}.*"]
        authorized["com.apple.developer.aps-environment"] = "development"
    profile = {
        "Platform": ["OSX"],
        "TeamIdentifier": [team],
        "ExpirationDate": datetime(2099, 1, 1, tzinfo=UTC),
        "ApplicationIdentifierPrefix": [prefix],
        "DeveloperCertificates": [b"Public certificate"],
        "Entitlements": authorized,
    }
    if widget:
        profile.update(
            {
                "platform": {"Platform": ["iOS", "xrOS"]},
                "team": {"TeamIdentifier": ["ZZZZZZZZZZ"]},
                "certificate": {"DeveloperCertificates": [b"Different public certificate"]},
                "expired": {"ExpirationDate": datetime(2001, 1, 1, tzinfo=UTC)},
            }.get(problem or "", {})
        )
    if widget and problem == "identifier":
        authorized["com.apple.application-identifier"] = f"{prefix}.team.heinzel.apple"
    if not widget and problem == "keychain":
        authorized["keychain-access-groups"] = [f"{prefix}.team.heinzel.wrong"]
    if not widget and problem == "push":
        authorized["com.apple.developer.aps-environment"] = "production"
    if widget and problem == "group":
        signed["com.apple.security.application-groups"] = [f"{team}.team.heinzel.wrong"]
    (contents / "Info.plist").write_bytes(plistlib.dumps({"CFBundleIdentifier": bundle}))
    (contents / "fixture-entitlements.plist").write_bytes(plistlib.dumps(signed))
    if widget and problem == "profile-link":
        linked = contents / "fixture-profile.plist"
        linked.write_bytes(plistlib.dumps(profile))
        (contents / "embedded.provisionprofile").symlink_to(linked.name)
    elif not (widget and problem == "missing"):
        (contents / "embedded.provisionprofile").write_bytes(plistlib.dumps(profile))


def _recording_xcode(tmp_path: Path) -> tuple[dict[str, str], Path]:
    xcode = tmp_path / "xcodebuild"
    xcode.write_text('#!/bin/sh\nprintf "%s\\n" "$@" > "$ARGS_FILE"\nexit 42\n')
    xcode.chmod(0o700)
    args = tmp_path / "args"
    env = {
        **os.environ,
        "PATH": f"{tmp_path}:{os.environ['PATH']}",
        "ARGS_FILE": str(args),
        "HEINZEL_MAC_DISTRIBUTION": "developer-id",
        "HEINZEL_MAC_SIGNING_TEAM": "ABCDEFGHIJ",
        "HEINZEL_MAC_NOTARY_PROFILE": "Fixture notarization",
        "HEINZEL_MAC_WIDGET_REFRESH": "NO",
        "HEINZEL_HTTPS_LINKS": "NO",
    }
    return env, args


def test_developer_id_build_signs_icloud_with_its_provisioning_profiles(tmp_path):
    env, args = _recording_xcode(tmp_path)
    env |= {
        "HEINZEL_ICLOUD_SIGN_IN": "YES",
        "HEINZEL_MAC_PROFILE": "app-uuid",
        "HEINZEL_MAC_WIDGET_PROFILE": "widget-uuid",
    }
    result = subprocess.run([str(SCRIPT)], env=env, capture_output=True, check=False, timeout=scaled(30))
    assert result.returncode == 42, result.stderr
    built = args.read_text().splitlines()
    assert {
        "HEINZEL_ICLOUD_SIGN_IN=YES",
        "CODE_SIGN_IDENTITY=Developer ID Application",
        "CODE_SIGN_INJECT_BASE_ENTITLEMENTS=NO",
        "HEINZEL_MAC_ENTITLEMENTS=App/MacCloudSignIn.entitlements",
        "HEINZEL_MAC_WIDGET_ENTITLEMENTS=Widgets/MacWidgetGroupCloud.entitlements",
        "HEINZEL_MAC_PROFILE=app-uuid",
        "HEINZEL_MAC_WIDGET_PROFILE=widget-uuid",
    } <= set(built)
    assert "CODE_SIGN_IDENTITY=Apple Development" not in built
    # The last entitlement choice wins in xcodebuild, so the iCloud files must come after the local-group ones.
    assert built.index("HEINZEL_MAC_WIDGET_ENTITLEMENTS=Widgets/MacWidgetGroupCloud.entitlements") > built.index(
        "HEINZEL_MAC_WIDGET_ENTITLEMENTS=Widgets/MacWidgetGroup.entitlements"
    )
    widget = plistlib.loads((ROOT / "apple/Widgets/MacWidgetGroupCloud.entitlements").read_bytes())
    assert widget["com.apple.application-identifier"] == "$(AppIdentifierPrefix)$(PRODUCT_BUNDLE_IDENTIFIER)"
    assert widget["com.apple.security.app-sandbox"] is True
    assert "keychain-access-groups" not in widget


@pytest.mark.parametrize(
    "overrides",
    [
        {"HEINZEL_ICLOUD_SIGN_IN": "NO", "HEINZEL_MAC_PROFILE": "app-uuid"},
        {"HEINZEL_ICLOUD_SIGN_IN": "YES", "HEINZEL_MAC_PROFILE": "app-uuid"},
        {
            "HEINZEL_ICLOUD_SIGN_IN": "YES",
            "HEINZEL_MAC_WIDGET_REFRESH": "YES",
            "HEINZEL_MAC_PROFILE": "a",
            "HEINZEL_MAC_WIDGET_PROFILE": "w",
        },
    ],
    ids=["profile-without-icloud", "widget-profile-missing", "widget-refresh"],
)
def test_developer_id_refuses_inconsistent_icloud_profiles(tmp_path, overrides):
    env, args = _recording_xcode(tmp_path)
    env |= {"HEINZEL_MAC_PROFILE": "", "HEINZEL_MAC_WIDGET_PROFILE": "", **overrides}
    result = subprocess.run([str(SCRIPT)], env=env, capture_output=True, check=False, timeout=scaled(30))
    assert result.returncode == 2
    assert b"requires" in result.stderr
    assert not args.exists()


INSTALLER = SCRIPT.with_name("install-macos-cloud-profiles")
APP_UUID = "11111111-2222-3333-4444-555555555555"
WIDGET_UUID = "66666666-7777-8888-9999-AAAAAAAAAAAA"


def _profile_installer(tmp_path: Path) -> tuple[Path, dict[str, str]]:
    source = INSTALLER.read_text()
    for tool in ("base64", "security", "plutil"):
        source = source.replace(f"/usr/bin/{tool}", f"fixture-{tool}")
    script = tmp_path / "installer"
    script.write_text(source)
    stubs = {
        "fixture-base64": "exec cat",
        # The fictional "decoded" profile is the encoded text itself; plutil reads its UUID back.
        "fixture-security": 'exec cat "$4"',
        "fixture-plutil": 'exec cat "$6"',
    }
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    for name, body in stubs.items():
        (bin_dir / name).write_text(f"#!/bin/sh\n{body}\n")
        (bin_dir / name).chmod(0o700)
    home = tmp_path / "home"
    home.mkdir()
    env = {
        "PATH": f"{bin_dir}:{os.environ['PATH']}",
        "HOME": str(home),
        "GITHUB_STEP_SUMMARY": str(tmp_path / "summary"),
    }
    (tmp_path / "scratch").mkdir()
    return script, env


def test_profile_installer_keeps_icloud_off_with_a_reason_without_profiles(tmp_path):
    script, env = _profile_installer(tmp_path)
    run = subprocess.run(
        ["bash", str(script), str(tmp_path / "scratch")],
        env=env,
        capture_output=True,
        text=True,
        check=False,
        timeout=scaled(30),
    )
    assert run.returncode == 0, run.stderr
    assert run.stdout.splitlines() == ["HEINZEL_ICLOUD_SIGN_IN=NO"]
    assert "::warning::iCloud sign-in is off: no Developer ID provisioning profiles" in run.stderr
    assert "HEINZEL_MAC_APP_PROFILE_B64" in (tmp_path / "summary").read_text()


@pytest.mark.parametrize("missing", ["HEINZEL_MAC_APP_PROFILE_B64", "HEINZEL_MAC_WIDGET_PROFILE_B64"])
def test_profile_installer_refuses_only_one_profile(tmp_path, missing):
    script, env = _profile_installer(tmp_path)
    env |= {"HEINZEL_MAC_APP_PROFILE_B64": APP_UUID, "HEINZEL_MAC_WIDGET_PROFILE_B64": WIDGET_UUID}
    del env[missing]
    run = subprocess.run(
        ["bash", str(script), str(tmp_path / "scratch")],
        env=env,
        capture_output=True,
        text=True,
        check=False,
        timeout=scaled(30),
    )
    assert run.returncode == 2
    assert run.stdout == ""
    assert "needs both" in run.stderr


def test_profile_installer_installs_both_profiles_by_uuid_and_turns_icloud_on(tmp_path):
    script, env = _profile_installer(tmp_path)
    env |= {"HEINZEL_MAC_APP_PROFILE_B64": APP_UUID, "HEINZEL_MAC_WIDGET_PROFILE_B64": WIDGET_UUID}
    run = subprocess.run(
        ["bash", str(script), str(tmp_path / "scratch")],
        env=env,
        capture_output=True,
        text=True,
        check=False,
        timeout=scaled(30),
    )
    assert run.returncode == 0, run.stderr
    assert run.stdout.splitlines() == [
        "HEINZEL_ICLOUD_SIGN_IN=YES",
        f"HEINZEL_MAC_PROFILE={APP_UUID}",
        f"HEINZEL_MAC_WIDGET_PROFILE={WIDGET_UUID}",
    ]
    home = Path(env["HOME"])
    for folder in (
        "Library/Developer/Xcode/UserData/Provisioning Profiles",
        "Library/MobileDevice/Provisioning Profiles",
    ):
        for uuid in (APP_UUID, WIDGET_UUID):
            assert (home / folder / f"{uuid}.provisionprofile").read_text() == uuid


def test_profile_installer_refuses_a_profile_without_uuid(tmp_path):
    script, env = _profile_installer(tmp_path)
    env |= {"HEINZEL_MAC_APP_PROFILE_B64": "not-a-uuid", "HEINZEL_MAC_WIDGET_PROFILE_B64": WIDGET_UUID}
    run = subprocess.run(
        ["bash", str(script), str(tmp_path / "scratch")],
        env=env,
        capture_output=True,
        text=True,
        check=False,
        timeout=scaled(30),
    )
    assert run.returncode != 0
    assert "HEINZEL_ICLOUD_SIGN_IN=YES" not in run.stdout
    assert "no valid UUID" in run.stderr


def test_release_wrapper_takes_icloud_from_the_profile_installer():
    wrapper = (SCRIPT.parent / "package-macos-release").read_text()
    order = [
        'cloud="$(bash apple/scripts/install-macos-cloud-profiles "$scratch")"',
        "unset HEINZEL_MAC_APP_PROFILE_B64 HEINZEL_MAC_WIDGET_PROFILE_B64",
        "make desktop-swift-package",
    ]
    assert [wrapper.count(f"\n{line}\n") for line in order] == [1, 1, 1]
    assert [wrapper.index(f"\n{line}\n") for line in order] == sorted(wrapper.index(f"\n{line}\n") for line in order)


@pytest.mark.parametrize(
    ("version", "accepted"),
    [("0.9.99", True), ("0.9.99rc1", True), ("0.9.99rc0", False), ("0.9.99rc01", False), ("v0.9.99", False)],
)
def test_the_version_gate_takes_a_final_or_a_release_candidate(tmp_path, version, accepted):
    """A candidate's Mac app is packaged at its own version; any other form stops before the build, on every bash."""
    scripts = tmp_path / "apple" / "scripts"
    scripts.mkdir(parents=True)
    (tmp_path / "pyproject.toml").write_text(f'version = "{version}"\n')
    (scripts / SCRIPT.name).write_text(SCRIPT.read_text())
    (scripts / SCRIPT.name).chmod(0o700)
    env = {**os.environ, "HEINZEL_HTTPS_LINKS": "YES"}
    result = subprocess.run(
        ["bash", str(scripts / SCRIPT.name)], env=env, capture_output=True, text=True, check=False, timeout=scaled(30)
    )
    assert result.returncode == 2
    if accepted:
        assert "HTTPS links require" in result.stderr
    else:
        assert f"Version {version} is not a release version" in result.stderr


SUBMISSION = "5bc7e4c9-80a3-4fb6-bdf6-9c1250bcc053"
# Every tool that signs, submits or asks Apple is a fake that writes down how it was called.
RELEASE_TOOLS = {
    "xcodebuild": 'app="$OUT/Build/Products/Release/Heinzel.app/Contents"\n'
    'mkdir -p "$app"\nprintf "signed %s" "$$" > "$app/code"\nprintf "%s" "$REVISION" > "$app/revision"',
    "git": 'printf "%s\\n" "$REVISION"',
    "ditto": 'case "$1" in\n'
    '-x) exec /usr/bin/tar -xf "$3" -C "$4" ;;\n'
    '-c) exec /usr/bin/tar -cf "$5" -C "$(dirname "$4")" "$(basename "$4")" ;;\n'
    '*) exec cp -R "$1" "$2" ;;\nesac',
    "codesign": "",
    "spctl": "",
    "plutil": 'case "$2" in\nstatus) sed -n \'s/.*"status": "\\(.*\\)".*/\\1/p\' "$6" ;;\n*) echo NO ;;\nesac',
    "tar": 'if [ "$1" = --format=pax ]; then shift 5; fi\nexec /usr/bin/tar "$@"',
    "xcrun": 'case "$1 $2" in\n'
    f'"notarytool submit") echo \'{{"id": "{SUBMISSION}"}}\' ;;\n'
    f'"notarytool info") echo \'{{"id": "{SUBMISSION}", "status": "\'"$APPLE"\'"}}\' ;;\nesac',
}


@pytest.fixture
def release(tmp_path):
    """`package-macos` as a release job runs it, in a tree of its own; what it returned and which tools it called."""
    scripts, tools, log = tmp_path / "apple" / "scripts", tmp_path / "tools", tmp_path / "log"
    scripts.mkdir(parents=True)
    tools.mkdir()
    (tmp_path / "pyproject.toml").write_text(f'version = "{VERSION}"\n')
    package, notary = SCRIPT.read_text(), SCRIPT.with_name("notary.py").read_text()
    for name, command in RELEASE_TOOLS.items():
        (tools / name).write_text(f'#!/bin/sh\necho "{name} $*" >> "$LOG"\n{command}\n')
        (tools / name).chmod(0o700)
        for folder in ("/usr/bin", "/usr/sbin"):
            package, notary = (text.replace(f"{folder}/{name}", name) for text in (package, notary))
    (scripts / SCRIPT.name).write_text(package)
    (scripts / "notary.py").write_text(notary)
    # The verifier has its own tests; here it refuses what is not of the revision it is asked for.
    (scripts / "verify-macos-developer-id.py").write_text(
        "import pathlib, sys\nsys.exit((pathlib.Path(sys.argv[1]) / 'Contents/revision').read_text() != sys.argv[4])\n"
    )
    out = tmp_path / "apple" / ".build" / "package"

    def run(apple, *, revision="a" * 40, **settings):
        log.write_text("")
        env = {name: value for name, value in os.environ.items() if not name.startswith(("HEINZEL_", "GITHUB_"))} | {
            "PATH": f"{tools}:{os.environ['PATH']}",
            "LOG": str(log),
            "OUT": str(out),
            "APPLE": apple,
            "REVISION": revision,
            "HEINZEL_MAC_DISTRIBUTION": "developer-id",
            "HEINZEL_MAC_SIGNING_TEAM": "ABCDEFGHIJ",
            "HEINZEL_MAC_NOTARY_PROFILE": "Fixture notarization",
            **{f"HEINZEL_MAC_NOTARY_{name.upper()}": str(value) for name, value in settings.items()},
        }
        done = subprocess.run(
            ["bash", str(scripts / SCRIPT.name)], env=env, capture_output=True, check=False, timeout=scaled(30)
        )
        assert not list(out.glob(".package.*"))
        return done.returncode, log.read_text().splitlines()

    run.archive = out / f"heinzel-desktop-swift-{VERSION}-darwin-arm64.tar.gz"
    run.built = out / "Build/Products/Release/Heinzel.app/Contents/code"
    return run


def _called(log, *words):
    return [line for line in log if line.startswith(" ".join(words))]


def _submitted(release, pending):
    """The first job: the app is signed and submitted once, and Apple is not done within its budget."""
    code, log = release("In Progress", budget=0, pending=pending)
    assert code == 75
    assert len(_called(log, "xcodebuild")) == len(_called(log, "xcrun notarytool submit")) == 1
    assert not _called(log, "xcrun stapler")
    assert not release.archive.exists()
    assert sorted(path.name for path in pending.iterdir()) == ["notarize.zip", "notary.json"]
    assert json.loads((pending / "notary.json").read_text())["id"] == SUBMISSION


def test_a_pending_notarization_resumes_the_same_submission_without_resigning(release, tmp_path):
    pending = tmp_path / "pending"
    _submitted(release, pending)
    signed = release.built.read_text()
    shutil.rmtree(release.built.parents[1])  # the job that resumes is another one: it has the recorded bytes only
    code, log = release("Accepted", resume=pending)
    assert code == 0
    assert not _called(log, "xcodebuild")
    assert not [line for line in log if "--sign" in line or "--force" in line]
    assert not _called(log, "xcrun notarytool submit")
    [waited] = _called(log, "xcrun notarytool wait")
    assert waited.split()[3] == SUBMISSION
    order = [log.index(_called(log, *words)[0]) for words in (["xcrun notarytool info"], ["xcrun stapler staple"])]
    assert order == sorted(order)
    assert _called(log, "xcrun stapler validate")
    assert _called(log, "spctl --assess")
    with tarfile.open(release.archive) as archive:
        packed = archive.extractfile("Heinzelmaennchen.app/Contents/code")
        assert packed.read().decode() == signed


def test_a_resumed_notarization_may_stay_pending_and_be_resumed_again(release, tmp_path):
    first, second = tmp_path / "first", tmp_path / "second"
    _submitted(release, first)
    code, log = release("In Progress", budget=0, resume=first, pending=second)
    assert code == 75
    assert not _called(log, "xcrun notarytool submit")
    assert (second / "notarize.zip").read_bytes() == (first / "notarize.zip").read_bytes()
    assert not release.archive.exists()
    assert release("Accepted", resume=second)[0] == 0
    assert release.archive.exists()


@pytest.mark.parametrize("wrong", ["another revision", "other bytes", "no record", "refused by Apple"])
def test_a_resume_that_does_not_fit_packages_nothing(release, tmp_path, wrong):
    pending = tmp_path / "pending"
    _submitted(release, pending)
    record = pending / "notary.json"
    if wrong == "other bytes":
        record.write_text(json.dumps(json.loads(record.read_text()) | {"sha256": "0" * 64}))
    elif wrong == "no record":
        record.unlink()
    revision = ("b" if wrong == "another revision" else "a") * 40
    code, log = release("Invalid" if wrong == "refused by Apple" else "Accepted", resume=pending, revision=revision)
    assert code not in {0, 75}
    assert not _called(log, "xcodebuild")
    assert not _called(log, "xcrun notarytool submit")
    assert not _called(log, "xcrun stapler")
    assert not release.archive.exists()

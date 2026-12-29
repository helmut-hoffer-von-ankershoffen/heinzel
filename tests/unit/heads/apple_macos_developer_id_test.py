"""The public Mac widget requires the release Team's local App Group in both signatures."""

import importlib.util
import re
from pathlib import Path

import pytest

from heinzel.heads import _desktop_seal

APPLE = Path(__file__).resolve().parents[3] / "apple"
SPEC = importlib.util.spec_from_file_location("developer_id", APPLE / "scripts/verify-macos-developer-id.py")
assert SPEC
assert SPEC.loader
guard = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(guard)
pytestmark = pytest.mark.unit
TEAM = "ABCDEFGHIJ"
VERSION = "0.9.58"
REVISION = "a" * 40
GROUP = f"{TEAM}.team.heinzel.apple.activity"
CAMERA = "com.apple.security.device.camera"


@pytest.fixture(params=(guard.APP, guard.WIDGET), ids=("host", "widget"))
def metadata(request):
    bundle_id = request.param
    info = {
        "CFBundleIdentifier": bundle_id,
        "CFBundleShortVersionString": VERSION,
        "CFBundleVersion": "1",
        "HeinzelSourceRevision": REVISION,
        "HeinzelWidgetGroup": GROUP,
        "HeinzelManagedInstall": "YES",
        "HeinzelCloudSignIn": "NO",
        "HeinzelWidgetEnrollmentEnabled": "NO",
        "NSExtension": {"NSExtensionPointIdentifier": "com.apple.widgetkit-extension"},
    }
    signed = {guard.GROUPS: [GROUP], "com.apple.security.app-sandbox": True}
    if bundle_id == guard.APP:
        info["NSCameraUsageDescription"] = "Take a photo."
        signed[CAMERA] = True
    return bundle_id, info, signed


def test_accepts_exact_mac_widget_group_in_each_release_bundle(metadata):
    bundle_id, info, signed = metadata
    assert guard.verify_metadata(bundle_id, TEAM, VERSION, REVISION, info=info, signed=signed) == "1"


@pytest.mark.parametrize(
    ("area", "field", "value", "message"),
    [
        ("signed", guard.GROUPS, [], "signed Mac App Group"),
        ("signed", guard.GROUPS, ["group.team.heinzel.apple.activity"], "signed Mac App Group"),
        ("signed", guard.GROUPS, ["KLMNOPQRST.team.heinzel.apple.activity"], "signed Mac App Group"),
        ("signed", "com.apple.developer.team-identifier", "KLMNOPQRST", "signing team"),
        *[("signed", name, True, "lets other code in") for name in guard.OPEN],
        ("info", "HeinzelWidgetGroup", "wrong", "runtime Mac App Group"),
        ("info", "HeinzelSourceRevision", "b" * 40, "source revision"),
        ("info", "CFBundleShortVersionString", "0.9.57", "marketing version"),
        ("info", "HeinzelWidgetEnrollmentEnabled", "YES", "credential enrollment"),
    ],
)
def test_refuses_stale_or_unauthorized_distribution_metadata(metadata, area, field, value, message):
    bundle_id, info, signed = metadata
    (signed if area == "signed" else info)[field] = value
    with pytest.raises(ValueError, match=message):
        guard.verify_metadata(bundle_id, TEAM, VERSION, REVISION, info=info, signed=signed)


@pytest.mark.parametrize("metadata", [guard.APP], indirect=True)
@pytest.mark.parametrize(
    ("area", "field", "value", "message"),
    [
        ("signed", CAMERA, None, "signed camera access"),
        ("signed", CAMERA, False, "signed camera access"),
        ("info", "NSCameraUsageDescription", None, "uses the camera for"),
        ("info", "NSCameraUsageDescription", "", "uses the camera for"),
    ],
)
def test_a_release_without_the_camera_its_page_offers_is_refused(metadata, area, field, value, message):
    bundle_id, info, signed = metadata
    (signed if area == "signed" else info)[field] = value
    with pytest.raises(ValueError, match=message):
        guard.verify_metadata(bundle_id, TEAM, VERSION, REVISION, info=info, signed=signed)


def test_no_release_carries_an_entitlement_with_which_the_app_itself_refuses_to_import():
    """macOS binds "Always Allow" on Chrome's key to the app's identity; the app and the release check name the same."""
    taker = (APPLE / "App/ChromeCookieTaker.swift").read_text(encoding="utf-8")
    refused = taker[taker.index("static func released(") :]
    assert set(re.findall(r'"(com\.apple\.security\.[\w.-]+)"', refused)) == set(guard.OPEN)
    facts = (APPLE / "App/AppSigningFacts.swift").read_text(encoding="utf-8")
    assert f'releaseTeam = "{_desktop_seal.TEAM}"' in facts, "the app trusts the team hz trusts"


def test_notary_acceptance_and_extracted_verification_precede_archive_promotion():
    script = (APPLE / "scripts/package-macos").read_text()
    submit = script.index("scripts/notary.py submit")
    accepted = script.index("== Accepted", submit)
    staple = script.index("stapler staple", accepted)
    extract = script.index('tar -xzf "$candidate"', staple)
    verify = script.index('verify-macos-developer-id.py "$archived_app"', extract)
    stapled = script.index('stapler validate "$archived_app"', verify)
    gatekeeper = script.index('spctl --assess --type execute "$archived_app"', stapled)
    assert gatekeeper < script.index('mv -f -- "$candidate" "$archive"')


def test_icloud_release_requires_the_apps_own_keychain_group():
    info = {
        "CFBundleIdentifier": guard.APP,
        "CFBundleShortVersionString": VERSION,
        "CFBundleVersion": "1",
        "HeinzelSourceRevision": REVISION,
        "HeinzelWidgetGroup": GROUP,
        "HeinzelManagedInstall": "YES",
        "HeinzelCloudSignIn": "YES",
        "HeinzelWidgetEnrollmentEnabled": "NO",
        "NSCameraUsageDescription": "Take a photo.",
    }
    own = f"1234567890.{guard.APP}"
    push = "1234567890.team.heinzel.push"
    keys = "1234567890.team.heinzel.ai-key"
    signed = {
        guard.GROUPS: [GROUP],
        "com.apple.application-identifier": own,
        guard.KEYCHAIN: [own, push, keys],
        guard.APS: "production",
        CAMERA: True,
    }
    assert (
        guard.verify_metadata(guard.APP, TEAM, VERSION, REVISION, info=info, signed=signed, cloud_sign_in=True) == "1"
    )
    with pytest.raises(ValueError, match="iCloud sign-in is not NO"):
        guard.verify_metadata(guard.APP, TEAM, VERSION, REVISION, info=info, signed=signed)
    for groups in ([], [own], [own, push], [own, push, "1234567890.team.heinzel.widget"], ["1234567890.*"]):
        with pytest.raises(ValueError, match="Keychain group"):
            guard.verify_metadata(
                guard.APP,
                TEAM,
                VERSION,
                REVISION,
                info=info,
                signed={**signed, guard.KEYCHAIN: groups},
                cloud_sign_in=True,
            )
    for environment in (None, "development"):
        changed = (
            {**signed, guard.APS: environment} if environment else {k: v for k, v in signed.items() if k != guard.APS}
        )
        with pytest.raises(ValueError, match="push environment"):
            guard.verify_metadata(guard.APP, TEAM, VERSION, REVISION, info=info, signed=changed, cloud_sign_in=True)
    info["HeinzelCloudSignIn"] = "NO"
    with pytest.raises(ValueError, match="iCloud sign-in is not YES"):
        guard.verify_metadata(guard.APP, TEAM, VERSION, REVISION, info=info, signed=signed, cloud_sign_in=True)
    with pytest.raises(ValueError, match="Keychain group"):
        guard.verify_metadata(guard.APP, TEAM, VERSION, REVISION, info=info, signed=signed)


def test_package_passes_the_icloud_choice_to_both_developer_id_checks():
    script = (APPLE / "scripts/package-macos").read_text()
    assert script.count('--cloud-sign-in "$cloud_sign_in"') == 2


@pytest.mark.parametrize("cloud", [False, True])
@pytest.mark.parametrize("group", ["ai-key", "push", "apple.widgets", "*"])
def test_the_widget_of_a_release_has_no_keychain_group(cloud, group):
    """The keys the person's Macs share are the app's alone (ADR 0212)."""
    info = {
        "CFBundleIdentifier": guard.WIDGET,
        "CFBundleShortVersionString": VERSION,
        "CFBundleVersion": "1",
        "HeinzelSourceRevision": REVISION,
        "HeinzelWidgetGroup": GROUP,
        "HeinzelWidgetEnrollmentEnabled": "NO",
        "NSExtension": {"NSExtensionPointIdentifier": "com.apple.widgetkit-extension"},
    }
    signed = {guard.GROUPS: [GROUP], "com.apple.security.app-sandbox": True}

    def verify(changed):
        return guard.verify_metadata(
            guard.WIDGET, TEAM, VERSION, REVISION, info=info, signed=changed, cloud_sign_in=cloud
        )

    assert verify(signed) == "1"
    with pytest.raises(ValueError, match="Keychain group"):
        verify({**signed, guard.KEYCHAIN: [f"1234567890.{'' if group == '*' else 'team.heinzel.'}{group}"]})


@pytest.mark.parametrize("cloud", [False, True])
def test_share_extension_metadata(cloud):
    info = {
        "CFBundleIdentifier": guard.SHARE,
        "CFBundleShortVersionString": VERSION,
        "CFBundleVersion": "1",
        "HeinzelSourceRevision": REVISION,
        "HeinzelWidgetGroup": GROUP,
        "HeinzelWidgetEnrollmentEnabled": "NO",
        "NSExtension": {"NSExtensionPointIdentifier": "com.apple.share-services"},
    }
    signed = {guard.GROUPS: [GROUP], "com.apple.security.app-sandbox": True, "com.apple.security.network.client": True}
    if cloud:
        signed["com.apple.application-identifier"] = f"1234567890.{guard.SHARE}"
        push, keys = "1234567890.team.heinzel.push", "1234567890.team.heinzel.ai-key"
        signed[guard.KEYCHAIN] = [push]

    def verify(changed):
        return guard.verify_metadata(
            guard.SHARE, TEAM, VERSION, REVISION, info=info, signed=changed, cloud_sign_in=cloud
        )

    assert verify(signed) == "1"
    with pytest.raises(ValueError, match="Keychain group"):
        verify({**signed, guard.KEYCHAIN: ["1234567890.*"]})
    if cloud:  # the keys the Macs share are the app's alone (ADR 0212)
        with pytest.raises(ValueError, match="Keychain group"):
            verify({**signed, guard.KEYCHAIN: [push, keys]})
    with pytest.raises(ValueError, match="network access"):
        verify({k: v for k, v in signed.items() if k != "com.apple.security.network.client"})

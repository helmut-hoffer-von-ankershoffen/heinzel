"""Mac widget refresh requires authorization in both signatures and profiles."""

import importlib.util
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit
_spec = importlib.util.spec_from_file_location(
    "mac_widget_signing", Path(__file__).resolve().parents[3] / "apple/scripts/verify-macos-cloud.py"
)
assert _spec
assert _spec.loader
guard = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(guard)


@pytest.mark.parametrize("bundle", [guard.APP, guard.WIDGET])
@pytest.mark.parametrize("missing", [None, "authorization", "signature", "network", "metadata"])
def test_refresh_requires_paired_capabilities(bundle, missing):
    now = datetime.now(UTC)
    team = "ABCDEFGHIJ"
    identity = f"{team}.{bundle}"
    shared = f"{team}.team.heinzel.widget"
    groups = [f"{team}.team.heinzel.apple.activity"]
    signed = {
        guard.APP_ID: identity,
        guard.GROUPS: groups,
        guard.KEYCHAIN: [identity, shared],
        "com.apple.security.app-sandbox": True,
        "com.apple.security.network.client": True,
        "com.apple.security.device.audio-input": True,
        "com.apple.security.device.camera": True,
        "com.apple.security.personal-information.location": True,
    }
    authorized = {guard.APP_ID: identity, guard.KEYCHAIN: [identity, shared]}
    info = {
        "CFBundleIdentifier": bundle,
        "HeinzelWidgetEnrollmentEnabled": "YES",
        "HeinzelWidgetKeychainGroup": shared,
        "HeinzelWidgetGroup": groups[0],
    }
    profile = {
        "Platform": ["OSX"],
        "TeamIdentifier": [team],
        "ApplicationIdentifierPrefix": [team],
        "ExpirationDate": now + timedelta(days=1),
        "DeveloperCertificates": [b"fixture"],
        "Entitlements": authorized,
    }
    if missing == "authorization":
        authorized[guard.KEYCHAIN] = [identity]
    elif missing == "signature":
        signed[guard.KEYCHAIN] = [identity]
    elif missing == "network":
        signed.pop("com.apple.security.network.client")
    elif missing == "metadata":
        info["HeinzelWidgetEnrollmentEnabled"] = "NO"
    arguments = {
        "info": info,
        "profile": profile,
        "signed": signed,
        "certificate": b"fixture",
        "now": now,
        "widget_refresh": True,
    }
    if missing is None or (missing == "network" and bundle == guard.APP):
        guard.verify_metadata(bundle, team, **arguments)
    else:
        with pytest.raises(guard.ConfigurationError):
            guard.verify_metadata(bundle, team, **arguments)


def _cloud_app(environment: str, authorized_environment: str | None = None):
    """An iCloud-signed Mac app (no widget refresh) whose push environment is signed and authorized as given."""
    now = datetime.now(UTC)
    team = "ABCDEFGHIJ"
    identity = f"{team}.{guard.APP}"
    signed = {
        guard.APP_ID: identity,
        guard.GROUPS: [f"{team}.team.heinzel.apple.activity"],
        guard.KEYCHAIN: [identity, f"{team}.{guard.PUSH_GROUP}", f"{team}.{guard.KEY_GROUP}"],
        guard.APS: environment,
        "com.apple.security.device.audio-input": True,
        "com.apple.security.device.camera": True,
        "com.apple.security.personal-information.location": True,
    }
    authorized = {
        guard.APP_ID: identity,
        guard.KEYCHAIN: [f"{team}.*"],
        guard.APS: authorized_environment or environment,
    }
    profile = {
        "Platform": ["OSX"],
        "TeamIdentifier": [team],
        "ApplicationIdentifierPrefix": [team],
        "ExpirationDate": now + timedelta(days=1),
        "DeveloperCertificates": [b"fixture"],
        "Entitlements": authorized,
    }
    info = {"CFBundleIdentifier": guard.APP}
    return team, {"info": info, "profile": profile, "signed": signed, "certificate": b"fixture", "now": now}


@pytest.mark.parametrize(
    ("distribution", "environment", "accepted"),
    [
        ("developer-id", "production", True),
        ("developer-id", "development", False),
        ("development", "development", True),
        ("development", "production", False),
    ],
)
def test_push_environment_matches_the_distribution(distribution, environment, accepted):
    """A Developer ID release pushes in production only; development only for Apple Development builds (ADR 0176)."""
    team, arguments = _cloud_app(environment)
    if accepted:
        guard.verify_metadata(guard.APP, team, distribution=distribution, **arguments)
    else:
        with pytest.raises(guard.ConfigurationError, match="push environment"):
            guard.verify_metadata(guard.APP, team, distribution=distribution, **arguments)


@pytest.mark.parametrize("side", ["signed", "authorized"])
def test_the_mac_app_needs_the_group_of_the_shared_keys(side):
    """Without it the app can't reach the keys the person's Macs share, and would offer it all the same (ADR 0212)."""
    team, arguments = _cloud_app("production")
    own = [f"{team}.{guard.APP}", f"{team}.{guard.PUSH_GROUP}"]
    if side == "signed":
        arguments["signed"][guard.KEYCHAIN] = own
    else:
        arguments["profile"]["Entitlements"][guard.KEYCHAIN] = own
    with pytest.raises(guard.ConfigurationError, match="Keychain group"):
        guard.verify_metadata(guard.APP, team, **arguments)


def test_the_widget_has_a_keychain_group_only_for_widget_refresh():
    """A widget in the group of the shared keys could read them; they are the Mac app's alone (ADR 0212)."""
    team, arguments = _cloud_app("production")
    identity = f"{team}.{guard.WIDGET}"
    arguments["info"] = {"CFBundleIdentifier": guard.WIDGET}
    arguments["profile"]["Entitlements"][guard.APP_ID] = identity
    arguments["signed"] = {
        guard.APP_ID: identity,
        guard.GROUPS: [f"{team}.team.heinzel.apple.activity"],
        "com.apple.security.app-sandbox": True,
    }
    guard.verify_metadata(guard.WIDGET, team, **arguments)
    for group in (f"{team}.{guard.KEY_GROUP}", identity, f"{team}.*"):
        arguments["signed"][guard.KEYCHAIN] = [group]
        with pytest.raises(guard.ConfigurationError, match="Keychain group"):
            guard.verify_metadata(guard.WIDGET, team, **arguments)


def test_the_release_check_defaults_to_production_and_profile_must_agree():
    team, arguments = _cloud_app("development")
    with pytest.raises(guard.ConfigurationError, match="push environment"):
        guard.verify_metadata(guard.APP, team, **arguments)
    team, arguments = _cloud_app("production", authorized_environment="development")
    with pytest.raises(guard.ConfigurationError, match="push environment"):
        guard.verify_metadata(guard.APP, team, **arguments)


def test_package_passes_its_distribution_to_the_cloud_check():
    script = (Path(__file__).resolve().parents[3] / "apple/scripts/package-macos").read_text()
    assert (
        'scripts/verify-macos-cloud.py "$archived_app" "$HEINZEL_MAC_SIGNING_TEAM" "$widget_refresh" "$distribution"'
        in script
    )


@pytest.mark.parametrize("widget_refresh", [False, True])
def test_share_profile_must_authorize_the_push_key(widget_refresh):
    now = datetime.now(UTC)
    team = "ABCDEFGHIJ"
    identity = f"{team}.{guard.SHARE}"
    push = f"{team}.{guard.PUSH_GROUP}"
    signed = {
        guard.APP_ID: identity,
        guard.GROUPS: [f"{team}.team.heinzel.apple.activity"],
        guard.KEYCHAIN: [push],
        "com.apple.security.app-sandbox": True,
        "com.apple.security.network.client": True,
    }
    authorized = {guard.APP_ID: identity, guard.KEYCHAIN: [f"{team}.*"]}
    profile = {
        "Platform": ["OSX"],
        "TeamIdentifier": [team],
        "ApplicationIdentifierPrefix": [team],
        "ExpirationDate": now + timedelta(days=1),
        "DeveloperCertificates": [b"fixture"],
        "Entitlements": authorized,
    }

    def verify():
        guard.verify_metadata(
            guard.SHARE,
            team,
            info={"CFBundleIdentifier": guard.SHARE},
            profile=profile,
            signed=signed,
            certificate=b"fixture",
            now=now,
            widget_refresh=widget_refresh,
        )

    verify()
    authorized[guard.KEYCHAIN] = []
    with pytest.raises(guard.ConfigurationError, match="share Keychain"):
        verify()


@pytest.mark.parametrize("device", ["audio-input", "camera"])
@pytest.mark.parametrize("held", [None, False])
def test_a_signed_app_without_its_microphone_or_camera_is_refused(device, held):
    team, arguments = _cloud_app("production")
    guard.verify_metadata(guard.APP, team, **arguments)
    arguments["signed"][f"com.apple.security.device.{device}"] = held
    with pytest.raises(guard.ConfigurationError, match=f"signed {device.partition('-')[0]} access"):
        guard.verify_metadata(guard.APP, team, **arguments)

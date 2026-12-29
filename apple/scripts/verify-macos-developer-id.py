# ruff: noqa: INP001 - standalone script run by macOS packaging
"""Verify the Developer ID-signed Mac host and its bundled extensions (WidgetKit and, once it exists, share)."""

import argparse
import plistlib
import re
import subprocess
from pathlib import Path

APP = "team.heinzel.apple"
WIDGET = f"{APP}.widgets"
SHARE = f"{APP}.share"
GROUPS = "com.apple.security.application-groups"
KEYCHAIN = "keychain-access-groups"
APS = "com.apple.developer.aps-environment"
PUSH_GROUP = "team.heinzel.push"
KEY_GROUP = "team.heinzel.ai-key"
"""The AI keys the person's Macs share: the Mac app alone may read them, no extension and no iPhone app (ADR 0212)."""
OPEN = (
    "com.apple.security.get-task-allow",
    "com.apple.security.cs.debugger",
    "com.apple.security.cs.disable-library-validation",
    "com.apple.security.cs.disable-executable-page-protection",
    "com.apple.security.cs.allow-dyld-environment-variables",
    "com.apple.security.cs.allow-unsigned-executable-memory",
)
"""What lets other code run or attach under the app's identity, to which macOS binds "Always Allow" on Chrome's key: the
app refuses to import with any of them (`ChromeCookieTaker.released`), so no release may carry one (ADR 0189)."""


def require(condition: object, message: str) -> None:
    """Refuse an incomplete or mismatched release bundle.

    Raises:
        ValueError: If the release metadata fails the check.
    """
    if not condition:
        raise ValueError(message)


def share_released() -> bool:
    """Whether releases carry the share extension: `apple/distribution/ShareExtension.xcconfig`, the one switch."""
    apple = Path(__file__).resolve().parents[1]
    switch = apple / "distribution/ShareExtension.xcconfig"
    text = switch.read_text(encoding="utf-8") if switch.is_file() else ""
    off = re.search(r"^HEINZEL_SHARE_IN_RELEASE\s*=\s*NO\s*$", text, flags=re.MULTILINE)
    return (apple / "Share").exists() and off is None


def verify_metadata(  # noqa: PLR0913 - independent release and bundle inputs
    bundle_id: str,
    team: str,
    version: str,
    revision: str,
    *,
    info: dict[str, object],
    signed: dict[str, object],
    cloud_sign_in: bool = False,
) -> str:
    """Check that signed App Group and Keychain access agree with the runtime metadata.

    iCloud sign-in is only allowed with the Keychain group of the app's own identifier; the profile that authorizes it
    is checked separately by verify-macos-cloud.py.

    Raises:
        ValueError: If the bundle metadata differs from the expected release.
    """
    group = f"{team}.{APP}.activity"
    require(info.get("CFBundleIdentifier") == bundle_id, "bundle identifier differs")
    require(info.get("CFBundleShortVersionString") == version, "marketing version differs")
    require(info.get("HeinzelSourceRevision") == revision, "source revision differs")
    build = info.get("CFBundleVersion")
    if not isinstance(build, str) or not build.isdecimal():
        msg = "build number is missing or invalid"
        raise ValueError(msg)
    require(info.get("HeinzelWidgetGroup") == group, "runtime Mac App Group differs")
    require(signed.get(GROUPS) == [group], "signed Mac App Group differs")
    require(signed.get("com.apple.developer.team-identifier", team) == team, "entitlement signing team differs")
    held = [name for name in OPEN if signed.get(name, False) is not False]
    require(not held, f"entitlement lets other code in: {', '.join(held)}")
    require(info.get("HeinzelWidgetEnrollmentEnabled") == "NO", "widget credential enrollment is enabled")
    if bundle_id == APP:
        require(info.get("HeinzelManagedInstall") == "YES", "not the managed desktop application")
        # The page offers a photo as soon as the plist has the sentence, and macOS allows it only with the entitlement.
        require(info.get("NSCameraUsageDescription"), "the app does not say what it uses the camera for")
        require(signed.get("com.apple.security.device.camera") is True, "signed camera access differs")
        expected = "YES" if cloud_sign_in else "NO"
        require(info.get("HeinzelCloudSignIn") == expected, f"iCloud sign-in is not {expected}")
        identifier = signed.get("com.apple.application-identifier")
        prefix = identifier.partition(".")[0] if isinstance(identifier, str) else ""
        # The profiled app also keeps the device's push key (ADR 0176) and the shared AI keys in groups of their own.
        own = (
            [identifier, f"{prefix}.{PUSH_GROUP}", f"{prefix}.{KEY_GROUP}"]
            if isinstance(identifier, str) and identifier.endswith(f".{APP}")
            else None
        )
        require(
            signed.get(KEYCHAIN) == own if cloud_sign_in else KEYCHAIN not in signed,
            "signed Keychain group differs from iCloud sign-in",
        )
        require(
            signed.get(APS) == "production" if cloud_sign_in else APS not in signed,
            "signed push environment differs from iCloud sign-in",
        )
    if bundle_id == WIDGET:
        extension = info.get("NSExtension")
        require(
            isinstance(extension, dict)
            and extension.get("NSExtensionPointIdentifier") == "com.apple.widgetkit-extension",
            "not a WidgetKit extension",
        )
        require(signed.get("com.apple.security.app-sandbox") is True, "WidgetKit extension is not sandboxed")
        require(KEYCHAIN not in signed, "WidgetKit extension has a Keychain group")
    if bundle_id == SHARE:
        verify_share(info, signed, cloud_sign_in=cloud_sign_in)
    return build


def verify_share(info: dict[str, object], signed: dict[str, object], *, cloud_sign_in: bool) -> None:
    """The share extension is sandboxed, can upload, and holds the push key only in a profiled build."""
    extension = info.get("NSExtension")
    require(
        isinstance(extension, dict) and extension.get("NSExtensionPointIdentifier") == "com.apple.share-services",
        "not a share extension",
    )
    require(signed.get("com.apple.security.app-sandbox") is True, "share extension is not sandboxed")
    require(signed.get("com.apple.security.network.client") is True, "share extension has no network access")
    require(APS not in signed, "share extension receives pushes")
    identifier = signed.get("com.apple.application-identifier")
    prefix = identifier.partition(".")[0] if isinstance(identifier, str) else ""
    own = isinstance(identifier, str) and identifier.endswith(f".{SHARE}")
    require(
        own and signed.get(KEYCHAIN) == [f"{prefix}.{PUSH_GROUP}"] if cloud_sign_in else KEYCHAIN not in signed,
        "share extension Keychain group differs from iCloud sign-in",
    )


def verify_bundle(  # noqa: PLR0913 - independent release and bundle inputs
    bundle: Path, bundle_id: str, team: str, version: str, revision: str, *, cloud_sign_in: bool = False
) -> str:
    """Verify the certificate class, signing Team, hardened runtime, and bundle metadata."""
    bundle = bundle.resolve(strict=True)
    # This Apple leaf marker denotes a Developer ID Application certificate.
    requirement = (
        f'anchor apple generic and identifier "{bundle_id}" and certificate leaf[subject.OU] = "{team}"'
        " and certificate 1[field.1.2.840.113635.100.6.2.6] exists"
        " and certificate leaf[field.1.2.840.113635.100.6.1.13] exists"
    )
    subprocess.run(  # noqa: S603 - fixed verifier and options, absolute bundle path
        ("/usr/bin/codesign", "--verify", "--strict", f"-R={requirement}", "--", str(bundle)),
        capture_output=True,
        check=True,
        timeout=30,
    )
    details = subprocess.run(  # noqa: S603 - fixed verifier and options, absolute bundle path
        ("/usr/bin/codesign", "--display", "--verbose=4", "--", str(bundle)),
        capture_output=True,
        check=True,
        timeout=30,
    ).stderr
    require(re.search(rb"\bflags=0x[0-9a-f]+\([^\n)]*\bruntime\b", details), "hardened runtime is missing")
    info_path = bundle / "Contents/Info.plist"
    require(
        not info_path.is_symlink() and info_path.resolve(strict=True).is_relative_to(bundle.resolve(strict=True)),
        "bundle metadata escapes the app",
    )
    info = plistlib.loads(info_path.read_bytes())
    entitlements = subprocess.run(  # noqa: S603 - fixed verifier and options, absolute bundle path
        ("/usr/bin/codesign", "--display", "--entitlements", "-", "--xml", "--", str(bundle)),
        capture_output=True,
        check=True,
        timeout=30,
    ).stdout
    signed = plistlib.loads(entitlements)
    require(isinstance(info, dict) and isinstance(signed, dict), "invalid bundle or entitlement metadata")
    return verify_metadata(bundle_id, team, version, revision, info=info, signed=signed, cloud_sign_in=cloud_sign_in)


def main() -> None:
    """Check both independently signed bundles in the exact release layout."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("app", type=Path)
    parser.add_argument("team")
    parser.add_argument("version")
    parser.add_argument("revision")
    parser.add_argument("--cloud-sign-in", choices=("YES", "NO"), default="NO")
    args = parser.parse_args()
    try:
        require(re.fullmatch(r"[A-Z0-9]{10}", args.team), "invalid signing Team")
        require(re.fullmatch(r"[0-9a-f]{40}", args.revision), "invalid source revision")
        widget = args.app / "Contents/PlugIns/HeinzelWidgets.appex"
        require(
            not args.app.is_symlink()
            and not widget.is_symlink()
            and widget.resolve(strict=True).is_relative_to(args.app.resolve(strict=True)),
            "WidgetKit extension is missing or escapes the app",
        )
        cloud = args.cloud_sign_in == "YES"
        app_build = verify_bundle(args.app, APP, args.team, args.version, args.revision, cloud_sign_in=cloud)
        widget_build = verify_bundle(widget, WIDGET, args.team, args.version, args.revision, cloud_sign_in=cloud)
        require(app_build == widget_build, "host and widget build numbers differ")
        share = args.app / "Contents/PlugIns/HeinzelShare.appex"
        if share_released() or share.exists() or share.is_symlink():
            require(
                not share.is_symlink() and share.resolve(strict=True).is_relative_to(args.app.resolve(strict=True)),
                "share extension is missing or escapes the app",
            )
            share_build = verify_bundle(share, SHARE, args.team, args.version, args.revision, cloud_sign_in=cloud)
            require(app_build == share_build, "host and share extension build numbers differ")
    except (OSError, ValueError, plistlib.InvalidFileException, subprocess.SubprocessError) as exc:
        parser.exit(1, f"Mac Developer ID verification failed: {exc}\n")


if __name__ == "__main__":
    main()

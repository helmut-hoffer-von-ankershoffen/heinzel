"""Verify the iOS widget and push contract in source and on the TestFlight upload path."""

# ruff: noqa: INP001 - standalone Apple tooling

import argparse
import json
import plistlib
import re
import subprocess
from pathlib import Path
from typing import Any, cast

APPLE = Path(__file__).resolve().parents[1]
PROJECT = Path("Heinzel.xcodeproj/project.pbxproj")
TARGETS = {
    "Heinzel": ("App/iOS-Info.plist", "team.heinzel.apple"),
    "HeinzelWidgets": ("Widgets/iOS-Info.plist", "team.heinzel.apple.widgets"),
}
APP_GROUP = "group.team.heinzel.apple.activity"
SHARED_KEYCHAIN = "team.heinzel.widget"
KEYCHAIN = "keychain-access-groups"
GROUPS = "com.apple.security.application-groups"
ENTITLEMENTS = Path("Shared/WidgetActivity.entitlements")
APP_ENTITLEMENTS = Path("Shared/PushActivity.entitlements")
"""The app's: the widget groups plus push (ADR 0176)."""
NOTIFICATIONS = ("HeinzelNotificationService", "NotificationService/Info.plist", "team.heinzel.apple.notifications")
NOTIFICATIONS_ENTITLEMENTS = Path("NotificationService/NotificationService.entitlements")
SHARE = ("HeinzelShare", "Share/Info.plist", "team.heinzel.apple.share")
"""The share extension, checked from the moment its source or its built product exists."""
SHARE_ENTITLEMENTS = Path("Share/Share.entitlements")
SHARE_SWITCH = Path("distribution/ShareExtension.xcconfig")
"""The one release switch: `HEINZEL_SHARE_IN_RELEASE = NO` leaves the extension out of signed products."""
PUSH_KEYCHAIN = "team.heinzel.push"
APS = "aps-environment"
APP_MODES = ["screen-capture", "audio", "remote-notification"]
SOURCE_REVISION = "HeinzelSourceRevision"
DEBUG_ONLY_MARKERS = (
    b"CookieHandoffDemo",
    b"HeinzelDemoCookie",
    b"HeinzelFeatureCookieHandoff",
    b"heinzel-cookie-fixture-v1",
    b"heinzel-cookie-fixture-mac-v1",
    b"cookie-fixture.example",
)
"""Strings only the Debug cookie hand-off demo holds (bead qb6uo): a fixture key anyone can derive and no consent."""
type Plist = dict[str, Any]


class ConfigurationError(ValueError):
    """A required setting or signed bundle property is missing or wrong."""


def require(condition: bool, problem: str) -> None:
    """Fail closed with the relevant configuration field.

    Raises:
        ConfigurationError: The check failed.
    """
    if not condition:
        raise ConfigurationError(problem)


def contained_path(root: Path, relative: Path | str) -> Path:
    """Resolve a fixed product path without following an escape from its selected root."""
    base = root.resolve(strict=True)
    candidate = (base / relative).resolve(strict=True)
    require(candidate.is_relative_to(base), "Product path escapes its selected root")
    return candidate


def plist(path: Path) -> Plist:
    """Read one property list dictionary.

    Raises:
        ConfigurationError: The property list is not a dictionary.
    """
    require(not path.is_symlink(), "Property list must not be a symbolic link")
    path = path.resolve(strict=True)
    require(path.is_file(), "Property list must be a regular file")
    with path.open("rb") as stream:
        data = plistlib.load(stream)
    if isinstance(data, dict):
        return cast("Plist", data)
    msg = f"{path.name} must contain a property list dictionary"
    raise ConfigurationError(msg)


def check_info(info: Plist, keychain: str, *, widget: bool) -> None:
    """Require enrollment, shared Keychain group and app-only background capture/audio and camera."""
    role = "Widget" if widget else "App"
    require(
        "UIBackgroundModes" not in info if widget else info.get("UIBackgroundModes") == APP_MODES,
        f"{role} background capture modes differ",
    )
    # Without the sentence, taking a photo in a chat ends the app.
    require(widget or bool(info.get("NSCameraUsageDescription")), "App does not say what it uses the camera for")
    require(info.get("HeinzelWidgetEnrollmentEnabled") is True, f"{role} must enable widget enrollment")
    require(info.get("HeinzelWidgetKeychainGroup") == keychain, f"{role} widget Keychain group differs")
    if widget:
        extension = info.get("NSExtension")
        require(
            isinstance(extension, dict)
            and cast("Plist", extension).get("NSExtensionPointIdentifier") == "com.apple.widgetkit-extension",
            "Widget extension must use the WidgetKit extension point",
        )


def output(command: list[str]) -> bytes:
    """Read output from a fixed macOS tool."""
    result = subprocess.run(command, capture_output=True, check=True, timeout=60)  # noqa: S603
    return result.stdout


def check_release_conditions(objects: dict[str, Any]) -> None:
    """No Release configuration compiles Debug-only code (`#if DEBUG`), at project or target level."""
    for item in objects.values():
        if item.get("isa") == "XCBuildConfiguration" and item.get("name") == "Release":
            conditions = str(item.get("buildSettings", {}).get("SWIFT_ACTIVE_COMPILATION_CONDITIONS", "")).split()
            require("DEBUG" not in conditions, "A Release configuration sets the DEBUG compilation condition")


def check_no_debug_hooks(app: Path) -> None:
    """No file of the archived app holds a Debug-only hook's marker."""
    for path in sorted(app.rglob("*")):
        if path.is_symlink() or not path.is_file():
            continue
        data = path.read_bytes()
        for marker in DEBUG_ONLY_MARKERS:
            require(marker not in data, f"The archive holds the Debug-only {marker.decode()} in {path.name}")


def check_source(apple: Path) -> None:
    """Verify the exact iOS settings for each app and widget build configuration."""
    project = contained_path(apple, PROJECT)
    objects = json.loads(output(["/usr/bin/plutil", "-convert", "json", "-o", "-", str(project)]))["objects"]
    check_release_conditions(objects)
    for name, (path, identifier) in TARGETS.items():
        (target,) = [obj for obj in objects.values() if obj.get("isa") == "PBXNativeTarget" and obj.get("name") == name]
        configs = objects[target["buildConfigurationList"]]["buildConfigurations"]
        require({objects[item]["name"] for item in configs} == {"Debug", "Release"}, f"{name} configurations differ")
        for item in configs:
            settings = objects[item]["buildSettings"]
            require(settings.get("INFOPLIST_FILE[sdk=iphone*]") == path, f"{name} iOS Info.plist mapping differs")
            require(settings.get("PRODUCT_BUNDLE_IDENTIFIER") == identifier, f"{name} bundle identifier differs")
            if name == "Heinzel":
                require(
                    settings.get("CODE_SIGN_ENTITLEMENTS[sdk=iphone*]") == "$(HEINZEL_IOS_ENTITLEMENTS)"
                    and settings.get("HEINZEL_IOS_ENTITLEMENTS") == str(APP_ENTITLEMENTS),
                    "App iOS entitlements mapping differs",
                )
            else:
                require(
                    settings.get("CODE_SIGN_ENTITLEMENTS[sdk=iphone*]", settings.get("CODE_SIGN_ENTITLEMENTS"))
                    == str(ENTITLEMENTS),
                    "Widget iOS entitlements mapping differs",
                )
        info = plist(contained_path(apple, path))
        require(info.get(SOURCE_REVISION) == "$(HEINZEL_SOURCE_REVISION)", f"{name} source revision mapping differs")
        check_info(
            info,
            f"$(AppIdentifierPrefix){SHARED_KEYCHAIN}",
            widget=name == "HeinzelWidgets",
        )
    own, shared = "$(AppIdentifierPrefix)$(PRODUCT_BUNDLE_IDENTIFIER)", f"$(AppIdentifierPrefix){SHARED_KEYCHAIN}"
    entitlements = plist(contained_path(apple, ENTITLEMENTS))
    require(entitlements.get(GROUPS) == [APP_GROUP], "Source widget App Group differs")
    require(entitlements.get(KEYCHAIN) == [own, shared], "Source widget Keychain groups differ")
    push = f"$(AppIdentifierPrefix){PUSH_KEYCHAIN}"
    app = plist(contained_path(apple, APP_ENTITLEMENTS))
    require(app.get(GROUPS) == [APP_GROUP], "Source app App Group differs")
    require(app.get(KEYCHAIN) == [own, shared, push], "Source app Keychain groups differ")
    require(app.get(APS) == "$(HEINZEL_APS_ENVIRONMENT)", "Source app push environment differs")
    check_notifications_source(apple, objects, push)
    if has_share(apple, objects):
        check_share_source(apple, objects, push)


def has_share(apple: Path, objects: dict[str, Any]) -> bool:
    """Whether the share extension is in the project or on disk; either one requires all of it."""
    return (apple / SHARE[1]).parent.exists() or any(
        obj.get("isa") == "PBXNativeTarget" and obj.get("name") == SHARE[0] for obj in objects.values()
    )


def share_released(apple: Path) -> bool:
    """Whether signed releases carry the share extension: its source is there and the switch doesn't say NO."""
    switch = apple / SHARE_SWITCH
    text = switch.read_text(encoding="utf-8") if switch.is_file() else ""
    off = re.search(r"^HEINZEL_SHARE_IN_RELEASE\s*=\s*NO\s*$", text, flags=re.MULTILINE)
    return (apple / SHARE[1]).parent.exists() and off is None


def check_share_source(apple: Path, objects: dict[str, Any], push: str) -> None:
    """The share extension: its plist, the App Group and push key, embedded once for iOS and Mac."""
    name, path, identifier = SHARE
    targets = [obj for obj in objects.values() if obj.get("isa") == "PBXNativeTarget" and obj.get("name") == name]
    require(len(targets) == 1, f"{name} target is missing")
    for item in objects[targets[0]["buildConfigurationList"]]["buildConfigurations"]:
        settings = objects[item]["buildSettings"]
        require(settings.get("PRODUCT_BUNDLE_IDENTIFIER") == identifier, f"{name} bundle identifier differs")
        require(
            settings.get("INFOPLIST_FILE[sdk=iphone*]", settings.get("INFOPLIST_FILE")) == path,
            f"{name} Info.plist mapping differs",
        )
        require(
            settings.get("CODE_SIGN_ENTITLEMENTS[sdk=iphone*]", settings.get("CODE_SIGN_ENTITLEMENTS"))
            == str(SHARE_ENTITLEMENTS),
            f"{name} entitlements differ",
        )
    product = targets[0]["productReference"]
    embedded = [obj for obj in objects.values() if obj.get("isa") == "PBXBuildFile" and obj.get("fileRef") == product]
    require(len(embedded) == 1 and "platformFilter" not in embedded[0], f"{name} must be embedded for iOS and Mac")
    info = plist(contained_path(apple, path))
    require(info.get(SOURCE_REVISION) == "$(HEINZEL_SOURCE_REVISION)", f"{name} source revision mapping differs")
    check_share_info(info, f"$(AppIdentifierPrefix){PUSH_KEYCHAIN}")
    entitlements = plist(contained_path(apple, SHARE_ENTITLEMENTS))
    require(entitlements == {GROUPS: [APP_GROUP], KEYCHAIN: [push]}, "Source share extension entitlements differ")


def check_share_info(info: Plist, keychain: str) -> None:
    """The extension point, its push Keychain group and no background modes."""
    extension = info.get("NSExtension")
    require(
        isinstance(extension, dict)
        and cast("Plist", extension).get("NSExtensionPointIdentifier") == "com.apple.share-services",
        "Share extension must use the share services extension point",
    )
    require(info.get("HeinzelPushKeychainGroup") == keychain, "Share extension Keychain metadata differs")
    require("UIBackgroundModes" not in info, "Share extension declares background modes")


def check_notifications_source(apple: Path, objects: dict[str, Any], push: str) -> None:
    """The notification service extension: its plist, its one Keychain group, and embedded in the app on iOS only."""
    name, path, identifier = NOTIFICATIONS
    (target,) = [obj for obj in objects.values() if obj.get("isa") == "PBXNativeTarget" and obj.get("name") == name]
    for item in objects[target["buildConfigurationList"]]["buildConfigurations"]:
        settings = objects[item]["buildSettings"]
        require(settings.get("PRODUCT_BUNDLE_IDENTIFIER") == identifier, f"{name} bundle identifier differs")
        require(settings.get("INFOPLIST_FILE") == path, f"{name} Info.plist mapping differs")
        require(
            settings.get("CODE_SIGN_ENTITLEMENTS") == str(NOTIFICATIONS_ENTITLEMENTS), f"{name} entitlements differ"
        )
    product = target["productReference"]
    embedded = [
        obj
        for obj in objects.values()
        if obj.get("isa") == "PBXBuildFile" and obj.get("fileRef") == product and obj.get("platformFilter") == "ios"
    ]
    require(len(embedded) == 1, f"{name} must be embedded in the iOS app only")
    info = plist(contained_path(apple, path))
    require(info.get(SOURCE_REVISION) == "$(HEINZEL_SOURCE_REVISION)", f"{name} source revision mapping differs")
    check_notifications_info(info, f"$(AppIdentifierPrefix){PUSH_KEYCHAIN}")
    entitlements = plist(contained_path(apple, NOTIFICATIONS_ENTITLEMENTS))
    require(entitlements == {KEYCHAIN: [push]}, "Source notification service entitlements differ")


def check_notifications_info(info: Plist, keychain: str) -> None:
    """The extension point, its push Keychain group and no background modes."""
    extension = info.get("NSExtension")
    require(
        isinstance(extension, dict)
        and cast("Plist", extension).get("NSExtensionPointIdentifier") == "com.apple.usernotifications.service",
        "Notification service must use the notification service extension point",
    )
    require(info.get("HeinzelPushKeychainGroup") == keychain, "Notification service Keychain metadata differs")
    require("UIBackgroundModes" not in info, "Notification service declares background modes")


def signed_entitlements(bundle: Path) -> Plist:
    """Read actual entitlements after strict signature verification.

    Raises:
        ConfigurationError: The entitlements are not a dictionary.
    """
    output(["/usr/bin/codesign", "--verify", "--strict", str(bundle)])
    data = plistlib.loads(output(["/usr/bin/codesign", "--display", "--entitlements", ":-", str(bundle)]))
    if isinstance(data, dict):
        return cast("Plist", data)
    msg = "Signed bundle entitlements must be a dictionary"
    raise ConfigurationError(msg)


def check_archive(archive: Path, build: str, revision: str) -> str:
    """Verify both signed products and the requested build and source metadata."""
    require(re.fullmatch(r"\d+(?:\.\d+){0,2}", build, flags=re.ASCII) is not None, "Expected an explicit build number")
    require(re.fullmatch(r"[a-f0-9]{40}", revision) is not None, "Expected an exact source commit")
    app = contained_path(archive, "Products/Applications/Heinzel.app")
    widget = contained_path(app, "PlugIns/HeinzelWidgets.appex")
    notifications = contained_path(app, "PlugIns/HeinzelNotificationService.appex")
    identities: set[tuple[str, str]] = set()
    for bundle, (_, identifier) in zip((app, widget), TARGETS.values(), strict=True):
        info = plist(contained_path(bundle, "Info.plist"))
        signed = signed_entitlements(bundle)
        require(info.get("CFBundleVersion") == build, f"{bundle.name} signed build number differs")
        require(info.get(SOURCE_REVISION) == revision, f"{bundle.name} signed source revision differs")
        app_id = signed.get("application-identifier")
        team = signed.get("com.apple.developer.team-identifier")
        prefix = app_id.partition(".")[0] if isinstance(app_id, str) else ""
        require(
            isinstance(team, str)
            and re.fullmatch(r"[A-Z0-9]{10}", team) is not None
            and re.fullmatch(r"[A-Z0-9]{10}", prefix) is not None
            and app_id == f"{prefix}.{identifier}"
            and info.get("CFBundleIdentifier") == identifier,
            "Archive bundle has an unexpected signed identity",
        )
        require(signed.get("get-task-allow", False) is False, "Archive bundle permits debugger attachment")
        shared = f"{prefix}.{SHARED_KEYCHAIN}"
        groups = [app_id, shared] if bundle == widget else [app_id, shared, f"{prefix}.{PUSH_KEYCHAIN}"]
        require(signed.get(KEYCHAIN) == groups, "Signed private and shared Keychain groups differ")
        require(signed.get(GROUPS) == [APP_GROUP], "Signed widget App Group differs")
        require(
            APS not in signed if bundle == widget else signed.get(APS) == "production",
            "Signed push environment differs",
        )
        check_info(info, shared, widget=bundle == widget)
        identities.add((cast("str", team), prefix))
    identities.add(check_notifications_archive(notifications, build, revision))
    share = app / "PlugIns/HeinzelShare.appex"
    if share_released(APPLE) or share.exists() or share.is_symlink():
        identities.add(check_share_archive(contained_path(app, "PlugIns/HeinzelShare.appex"), build, revision))
    require(len(identities) == 1, "App and widget must share a signing team and identifier prefix")
    check_no_debug_hooks(app)
    return identities.pop()[0]


def signed_extension(bundle: Path, identifier: str, build: str, revision: str) -> tuple[Plist, Plist, str, str]:
    """An extension's info, signed entitlements, team and prefix, once its identity and metadata hold."""
    info = plist(contained_path(bundle, "Info.plist"))
    signed = signed_entitlements(bundle)
    require(info.get("CFBundleVersion") == build, f"{bundle.name} signed build number differs")
    require(info.get(SOURCE_REVISION) == revision, f"{bundle.name} signed source revision differs")
    app_id = signed.get("application-identifier")
    team = signed.get("com.apple.developer.team-identifier")
    prefix = app_id.partition(".")[0] if isinstance(app_id, str) else ""
    require(
        isinstance(team, str)
        and re.fullmatch(r"[A-Z0-9]{10}", team) is not None
        and re.fullmatch(r"[A-Z0-9]{10}", prefix) is not None
        and app_id == f"{prefix}.{identifier}"
        and info.get("CFBundleIdentifier") == identifier,
        "Archive bundle has an unexpected signed identity",
    )
    require(signed.get("get-task-allow", False) is False, "Archive bundle permits debugger attachment")
    return info, signed, cast("str", team), prefix


def check_notifications_archive(bundle: Path, build: str, revision: str) -> tuple[str, str]:
    """The signed notification service: its identity, its one push Keychain group, nothing else shared."""
    info, signed, team, prefix = signed_extension(bundle, NOTIFICATIONS[2], build, revision)
    push = f"{prefix}.{PUSH_KEYCHAIN}"
    require(signed.get(KEYCHAIN) == [push], "Signed notification service Keychain group differs")
    require(GROUPS not in signed and APS not in signed, "Signed notification service shares more than its key")
    check_notifications_info(info, push)
    return team, prefix


def check_share_archive(bundle: Path, build: str, revision: str) -> tuple[str, str]:
    """The signed share extension: its identity, the App Group for its outbox, the push key and no push."""
    info, signed, team, prefix = signed_extension(bundle, SHARE[2], build, revision)
    push = f"{prefix}.{PUSH_KEYCHAIN}"
    require(signed.get(KEYCHAIN) == [push], "Signed share extension Keychain group differs")
    require(signed.get(GROUPS) == [APP_GROUP], "Signed share extension App Group differs")
    require(APS not in signed, "Signed share extension receives pushes")
    check_share_info(info, push)
    return team, prefix


def upload(archive: Path, options: Path, destination: Path, build: str, revision: str) -> None:
    """Run the existing Xcode export only after verifying its source and archive."""
    # Absolute operands cannot be interpreted as Xcode switches, even for names beginning with '-'.
    archive = archive.resolve(strict=True)
    require(archive.is_dir(), "Archive must be a directory")
    require(not options.is_symlink(), "Export options must not be a symbolic link")
    options = options.resolve(strict=True)
    destination = destination.resolve()
    export = plist(options)
    require(export.get("destination") == "upload", "TestFlight export options must request upload")
    require(export.get("method") in ("app-store-connect", "app-store"), "TestFlight export requires App Store method")
    require(export.get("manageAppVersionAndBuildNumber") is False, "TestFlight export must preserve the archive build")
    check_source(APPLE)
    signing_team = check_archive(archive, build, revision)
    require(export.get("teamID", signing_team) == signing_team, "TestFlight export team differs from archive")
    subprocess.run(  # noqa: S603
        [
            "/usr/bin/xcodebuild",
            "-exportArchive",
            "-archivePath",
            str(archive),
            "-exportOptionsPlist",
            str(options),
            "-exportPath",
            str(destination),
        ],
        check=True,
        timeout=1200,
    )


def main() -> None:
    """Run the requested unsigned-source, signed-archive, or upload check."""
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(dest="mode", required=True)
    modes.add_parser("source")
    verify = modes.add_parser("archive")
    publish = modes.add_parser("upload")
    hooks = modes.add_parser("debug-hooks", help="refuse an .app holding a Debug-only hook")
    hooks.add_argument("archive", type=Path, help="the .app bundle")
    for operation in (verify, publish):
        operation.add_argument("archive", type=Path)
        operation.add_argument("--build", required=True)
        operation.add_argument("--revision", required=True)
    publish.add_argument("export_options", type=Path)
    publish.add_argument("export_path", type=Path)
    args = parser.parse_args()
    try:
        if args.mode == "source":
            check_source(APPLE)
        elif args.mode == "debug-hooks":
            check_no_debug_hooks(args.archive)
        elif args.mode == "archive":
            check_archive(args.archive, args.build, args.revision)
        else:
            upload(args.archive, args.export_options, args.export_path, args.build, args.revision)
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as error:
        parser.exit(1, f"Widget configuration check failed: {error}\n")
    print(f"Widget configuration {args.mode} passed")  # noqa: T201 - CLI result


if __name__ == "__main__":
    main()

"""The TestFlight path must refuse missing widget configuration before export."""

import importlib.util
import plistlib
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

_spec = importlib.util.spec_from_file_location(
    "widget_configuration", Path(__file__).resolve().parents[3] / "apple/scripts/widget_configuration.py"
)
assert _spec
assert _spec.loader
guard = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(guard)

pytestmark = pytest.mark.unit
REVISION = "a" * 40
PUSH = "ABCDEFGHIJ.team.heinzel.push"
SOURCE_FILES = [
    guard.PROJECT,
    guard.ENTITLEMENTS,
    guard.APP_ENTITLEMENTS,
    guard.NOTIFICATIONS_ENTITLEMENTS,
    Path(guard.NOTIFICATIONS[1]),
    guard.SHARE_ENTITLEMENTS,
    Path(guard.SHARE[1]),
    *(Path(path) for path, _ in guard.TARGETS.values()),
]
SIGNED_ENTITLEMENTS = guard.signed_entitlements


@pytest.mark.parametrize(
    "target", ["App/Info.plist", "App/iOS-Info.plist", "Widgets/Info.plist", "Widgets/iOS-Info.plist"]
)
def test_paired_products_map_source_revision(target):
    assert guard.plist(guard.APPLE / target)[guard.SOURCE_REVISION] == "$(HEINZEL_SOURCE_REVISION)"


@pytest.mark.parametrize("target", ["App/Info.plist", "App/iOS-Info.plist"])
def test_the_app_says_what_it_uses_the_camera_for(target):
    assert "when you press Take a photo in a chat" in guard.plist(guard.APPLE / target)["NSCameraUsageDescription"]


@pytest.mark.parametrize("name", ["Heinzel", "MacCloudSignIn", "MacWidgetApp", "MacWidgetRefresh"])
def test_every_mac_app_may_use_the_camera_and_the_microphone(name):
    held = guard.plist(guard.APPLE / f"App/{name}.entitlements")
    assert held["com.apple.security.device.camera"] is True
    assert held["com.apple.security.device.audio-input"] is True


def test_the_page_learns_of_the_camera_and_the_app_decides_who_may_ask():
    view = (guard.APPLE / "App/WorkspaceView.swift").read_text(encoding="utf-8")
    bridge = view[view.index('Object.defineProperty(window, "heinzelDesktop"') :]
    assert "\\(Endpoint.cameraMember(Bundle.main.infoDictionary)) share, addFiles: true" in bridge
    navigation = (guard.APPLE / "App/Navigation.swift").read_text(encoding="utf-8")
    answer = navigation[navigation.index("decideMediaCapturePermissionsFor") :].split("\n    }\n", 1)[0]
    assert "isSelected() && endpoint.permitsCapture(type, by: frame.request.url" in answer
    assert "inMainFrame: frame.isMainFrame) ? .prompt : .deny" in answer
    browser = (guard.APPLE / "App/IntegratedBrowser.swift").read_text(encoding="utf-8")
    foreign = browser[browser.index("decideMediaCapturePermissionsFor") :].split("\n}", 1)[0]
    assert foreign.endswith("{ .deny }"), "a page of somebody else gets no camera"


@pytest.mark.skipif(sys.platform != "darwin", reason="Apple project parsing uses plutil")
@pytest.mark.parametrize("changed", [None, *SOURCE_FILES])
def test_source_rejects_each_file_from_the_footer_omission(tmp_path, changed):
    for file in SOURCE_FILES:
        destination = tmp_path / file
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(guard.APPLE / file, destination)
    if changed is None:
        guard.check_source(tmp_path)
    elif changed == guard.PROJECT:
        project = tmp_path / changed
        lines = project.read_text().splitlines(keepends=True)
        project.write_text("".join(line for line in lines if "INFOPLIST_FILE[sdk=iphone*]" not in line))
        with pytest.raises(ValueError, match=r"iOS Info.plist mapping differs"):
            guard.check_source(tmp_path)
    else:
        (tmp_path / changed).unlink()
        with pytest.raises(FileNotFoundError):
            guard.check_source(tmp_path)


def write_plist(path, values):
    path.write_bytes(plistlib.dumps(values))


@pytest.mark.skipif(sys.platform != "darwin", reason="Apple project parsing uses plutil")
@pytest.mark.parametrize(
    ("target", "modes"),
    [
        ("App/iOS-Info.plist", None),
        ("App/iOS-Info.plist", ["audio"]),
        ("App/iOS-Info.plist", ["screen-capture"]),
        ("App/iOS-Info.plist", ["screen-capture", "audio"]),
        ("App/iOS-Info.plist", ["screen-capture", "audio", "remote-notification", "fetch"]),
        ("Widgets/iOS-Info.plist", ["screen-capture"]),
        ("Widgets/iOS-Info.plist", ["remote-notification"]),
        ("Widgets/iOS-Info.plist", ["audio"]),
        ("Widgets/iOS-Info.plist", []),
    ],
)
def test_source_refuses_wrong_background_modes(tmp_path, target, modes):
    for file in SOURCE_FILES:
        destination = tmp_path / file
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(guard.APPLE / file, destination)
    path = tmp_path / target
    info = guard.plist(path)
    if modes is None:
        info.pop("UIBackgroundModes")
    else:
        info["UIBackgroundModes"] = modes
    write_plist(path, info)
    with pytest.raises(ValueError, match="background capture modes"):
        guard.check_source(tmp_path)


@pytest.fixture
def signed_archive(tmp_path, monkeypatch):
    app = tmp_path / "Products/Applications/Heinzel.app"
    widget = app / "PlugIns/HeinzelWidgets.appex"
    signed = {}
    for bundle, (_, identifier) in zip((app, widget), guard.TARGETS.values(), strict=True):
        bundle.mkdir(parents=True, exist_ok=True)
        private = f"ABCDEFGHIJ.{identifier}"
        shared = f"ABCDEFGHIJ.{guard.SHARED_KEYCHAIN}"
        info = {
            "CFBundleIdentifier": identifier,
            "CFBundleVersion": "28",
            guard.SOURCE_REVISION: REVISION,
            "HeinzelWidgetEnrollmentEnabled": True,
            "HeinzelWidgetKeychainGroup": shared,
        }
        if bundle == widget:
            info["NSExtension"] = {"NSExtensionPointIdentifier": "com.apple.widgetkit-extension"}
        else:
            info["UIBackgroundModes"] = list(guard.APP_MODES)
            info["NSCameraUsageDescription"] = "Take a photo."
        write_plist(bundle / "Info.plist", info)
        signed[bundle] = {
            "application-identifier": private,
            "com.apple.developer.team-identifier": "ABCDEFGHIJ",
            guard.GROUPS: [guard.APP_GROUP],
            guard.KEYCHAIN: [private, shared] if bundle == widget else [private, shared, PUSH],
        }
        if bundle == app:
            signed[bundle][guard.APS] = "production"
    service = app / "PlugIns/HeinzelNotificationService.appex"
    service.mkdir(parents=True)
    write_plist(
        service / "Info.plist",
        {
            "CFBundleIdentifier": guard.NOTIFICATIONS[2],
            "CFBundleVersion": "28",
            guard.SOURCE_REVISION: REVISION,
            "NSExtension": {"NSExtensionPointIdentifier": "com.apple.usernotifications.service"},
            "HeinzelPushKeychainGroup": PUSH,
        },
    )
    signed[service] = {
        "application-identifier": f"ABCDEFGHIJ.{guard.NOTIFICATIONS[2]}",
        "com.apple.developer.team-identifier": "ABCDEFGHIJ",
        guard.KEYCHAIN: [PUSH],
    }
    monkeypatch.setattr(guard, "signed_entitlements", signed.__getitem__)
    return tmp_path, app, widget, signed


@pytest.mark.parametrize(
    ("origin", "key", "value", "message"),
    [
        ("app", "CFBundleVersion", "26", "signed build number"),
        ("widget", "CFBundleVersion", "26", "signed build number"),
        ("app", guard.SOURCE_REVISION, "", "signed source revision"),
        ("widget", guard.SOURCE_REVISION, None, "signed source revision"),
        ("widget", "HeinzelWidgetEnrollmentEnabled", "YES", "enable widget enrollment"),
        ("widget", "HeinzelWidgetKeychainGroup", "team.foreign", "widget Keychain group"),
        ("app", "HeinzelWidgetEnrollmentEnabled", None, "enable widget enrollment"),
        ("app", "UIBackgroundModes", None, "background capture modes"),
        ("app", "NSCameraUsageDescription", None, "uses the camera for"),
        ("app", "UIBackgroundModes", [], "background capture modes"),
        ("app", "UIBackgroundModes", "screen-capture", "background capture modes"),
        ("app", "UIBackgroundModes", ["screen-capture"], "background capture modes"),
        ("app", "UIBackgroundModes", ["audio"], "background capture modes"),
        ("app", "UIBackgroundModes", ["screen-capture", "audio"], "background capture modes"),
        ("app", "UIBackgroundModes", [*guard.APP_MODES, "fetch"], "background capture modes"),
        ("widget", "UIBackgroundModes", ["screen-capture"], "background capture modes"),
        ("widget", "UIBackgroundModes", ["audio"], "background capture modes"),
        ("widget", "UIBackgroundModes", [], "background capture modes"),
        ("signed", guard.KEYCHAIN, [], "Signed private and shared Keychain"),
        ("signed-app", guard.KEYCHAIN, ["ABCDEFGHIJ.team.heinzel.apple", "ABCDEFGHIJ.team.heinzel.widget"], "Keychain"),
        ("signed-app", guard.APS, "development", "Signed push environment"),
        ("signed-app", guard.APS, None, "Signed push environment"),
        ("signed-service", guard.KEYCHAIN, [PUSH, "ABCDEFGHIJ.team.heinzel.widget"], "service Keychain"),
        ("signed-service", guard.GROUPS, [guard.APP_GROUP], "shares more than its key"),
        ("service", "NSExtension", {"NSExtensionPointIdentifier": "com.apple.widgetkit-extension"}, "extension point"),
        ("service", "CFBundleVersion", "26", "signed build number"),
        ("service", "HeinzelPushKeychainGroup", None, "Keychain metadata"),
        ("signed", guard.GROUPS, [], "Signed widget App Group"),
        ("signed", "com.apple.developer.team-identifier", "ZYXWVUTSRQ", "share a signing team"),
    ],
)
def test_archive_refuses_wrong_metadata_or_entitlements(signed_archive, origin, key, value, message):
    tmp_path, app, widget, signed = signed_archive
    guard.check_archive(tmp_path, "28", REVISION)
    service = app / "PlugIns/HeinzelNotificationService.appex"
    if origin.startswith("signed"):
        bundle = {"signed": widget, "signed-app": app, "signed-service": service}[origin]
        if value is None:
            signed[bundle].pop(key, None)
        else:
            signed[bundle][key] = value
    else:
        info_path = {"app": app, "widget": widget, "service": service}[origin] / "Info.plist"
        info = guard.plist(info_path)
        if value is None:
            info.pop(key)
        else:
            info[key] = value
        write_plist(info_path, info)
    with pytest.raises(ValueError, match=message):
        guard.check_archive(tmp_path, "28", REVISION)


@pytest.mark.parametrize("numbering", [None, True, False])
def test_upload_only_runs_after_archive_and_fixed_build_checks(tmp_path, signed_archive, monkeypatch, numbering):
    calls = []
    options = tmp_path / "export.plist"
    settings = {"destination": "upload", "method": "app-store-connect"}
    if numbering is not None:
        settings["manageAppVersionAndBuildNumber"] = numbering
    write_plist(options, settings)
    monkeypatch.setattr(guard, "check_source", calls.append)
    monkeypatch.setattr(subprocess, "run", lambda command, **kwargs: calls.append((command, kwargs)))
    destination = tmp_path / "upload"
    if numbering is not False:
        with pytest.raises(ValueError, match="preserve the archive build"):
            guard.upload(tmp_path, options, destination, "28", REVISION)
        assert calls == []
        return

    with pytest.raises(ValueError, match="signed build number"):
        guard.upload(tmp_path, options, destination, "26", REVISION)
    assert calls == [guard.APPLE]
    write_plist(options, {**settings, "teamID": "ZYXWVUTSRQ"})
    with pytest.raises(ValueError, match="export team differs"):
        guard.upload(tmp_path, options, destination, "28", REVISION)
    assert calls == [guard.APPLE, guard.APPLE]
    write_plist(options, {**settings, "teamID": "ABCDEFGHIJ"})
    guard.upload(tmp_path, options, destination, "28", REVISION)
    assert calls[:3] == [guard.APPLE] * 3
    assert calls[3] == (
        [
            "/usr/bin/xcodebuild",
            "-exportArchive",
            "-archivePath",
            str(tmp_path),
            "-exportOptionsPlist",
            str(options),
            "-exportPath",
            str(destination),
        ],
        {"check": True, "timeout": 1200},
    )


def test_invalid_signature_stops_upload_before_entitlement_read(tmp_path, signed_archive, monkeypatch):
    _, app, _, _ = signed_archive
    options = tmp_path / "export.plist"
    write_plist(
        options,
        {
            "destination": "upload",
            "method": "app-store-connect",
            "manageAppVersionAndBuildNumber": False,
        },
    )
    calls = []

    def signature_failure(command, **_kwargs):
        calls.append(command)
        raise subprocess.CalledProcessError(1, command)

    monkeypatch.setattr(guard, "check_source", lambda _path: None)
    monkeypatch.setattr(guard, "signed_entitlements", SIGNED_ENTITLEMENTS)
    monkeypatch.setattr(subprocess, "run", signature_failure)
    with pytest.raises(subprocess.CalledProcessError):
        guard.upload(tmp_path, options, tmp_path / "upload", "28", REVISION)
    assert calls == [["/usr/bin/codesign", "--verify", "--strict", str(app)]]


def test_missing_capture_mode_prevents_export(signed_archive, monkeypatch):
    root, app, _, _ = signed_archive
    path = app / "Info.plist"
    info = guard.plist(path)
    info.pop("UIBackgroundModes")
    write_plist(path, info)
    options = root / "export.plist"
    write_plist(
        options, {"destination": "upload", "method": "app-store-connect", "manageAppVersionAndBuildNumber": False}
    )
    calls = []
    monkeypatch.setattr(guard, "check_source", lambda _path: None)
    monkeypatch.setattr(subprocess, "run", lambda *args, **kwargs: calls.append((args, kwargs)))
    with pytest.raises(ValueError, match="background capture modes"):
        guard.upload(root, options, root / "export", "28", REVISION)
    assert calls == []


@pytest.mark.parametrize("build", ["\uff12\uff18", "\u0662\u0668", "28.\uff11", "28\n", "-exportArchive"])
def test_archive_requires_ascii_build_number(tmp_path, build):
    with pytest.raises(ValueError, match="explicit build number"):
        guard.check_archive(tmp_path, build, REVISION)


def test_archive_rejects_info_symlink_escape(signed_archive, tmp_path):
    root, app, _, _ = signed_archive
    info = app / "Info.plist"
    outside = tmp_path / "outside.plist"
    info.rename(outside)
    info.symlink_to(outside)
    with pytest.raises(ValueError, match="escapes its selected root"):
        guard.check_archive(root, "28", REVISION)


def test_archive_rejects_widget_directory_escape(signed_archive, tmp_path):
    root, _, widget, _ = signed_archive
    outside = tmp_path / "outside-widget"
    widget.rename(outside)
    widget.symlink_to(outside, target_is_directory=True)
    # The widget must remain inside the app, not merely somewhere in the archive.
    with pytest.raises(ValueError, match="escapes its selected root"):
        guard.check_archive(root, "28", REVISION)


def test_plist_rejects_non_regular_file(tmp_path):
    with pytest.raises(ValueError, match="regular file"):
        guard.plist(tmp_path)


def test_upload_canonicalizes_option_like_operands(signed_archive, monkeypatch):
    root, _, _, _ = signed_archive
    options = root / "-exportOptions.plist"
    write_plist(
        options, {"destination": "upload", "method": "app-store-connect", "manageAppVersionAndBuildNumber": False}
    )
    calls = []
    monkeypatch.chdir(root)
    monkeypatch.setattr(guard, "check_source", lambda _path: None)
    monkeypatch.setattr(subprocess, "run", lambda command, **kwargs: calls.append(command))
    guard.upload(Path(), Path(options.name), Path("-allowProvisioningUpdates"), "28", REVISION)
    assert calls == [
        [
            "/usr/bin/xcodebuild",
            "-exportArchive",
            "-archivePath",
            str(root),
            "-exportOptionsPlist",
            str(options),
            "-exportPath",
            str(root / "-allowProvisioningUpdates"),
        ]
    ]


def test_upload_rejects_symlink_options_before_any_tool(signed_archive, monkeypatch):
    root, _, _, _ = signed_archive
    target = root / "actual.plist"
    write_plist(target, {})
    options = root / "export.plist"
    options.symlink_to(target)
    calls = []
    monkeypatch.setattr(subprocess, "run", lambda *args, **kwargs: calls.append(args))
    with pytest.raises(ValueError, match="symbolic link"):
        guard.upload(root, options, root / "output", "28", REVISION)
    assert calls == []


@pytest.mark.parametrize("member", [guard.PROJECT, Path("App/iOS-Info.plist")])
@pytest.mark.skipif(sys.platform != "darwin", reason="Apple project parsing uses plutil")
def test_source_rejects_members_outside_selected_root(tmp_path, member):
    root = tmp_path / "apple"
    for file in SOURCE_FILES:
        destination = root / file
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(guard.APPLE / file, destination)
    selected = root / member
    outside = tmp_path / "outside"
    selected.rename(outside)
    selected.symlink_to(outside)
    with pytest.raises(ValueError, match="escapes its selected root"):
        guard.check_source(root)


def add_share(app, signed):
    share = app / "PlugIns/HeinzelShare.appex"
    share.mkdir(parents=True)
    write_plist(
        share / "Info.plist",
        {
            "CFBundleIdentifier": guard.SHARE[2],
            "CFBundleVersion": "28",
            guard.SOURCE_REVISION: REVISION,
            "NSExtension": {"NSExtensionPointIdentifier": "com.apple.share-services"},
            "HeinzelPushKeychainGroup": PUSH,
        },
    )
    signed[share] = {
        "application-identifier": f"ABCDEFGHIJ.{guard.SHARE[2]}",
        "com.apple.developer.team-identifier": "ABCDEFGHIJ",
        guard.GROUPS: [guard.APP_GROUP],
        guard.KEYCHAIN: [PUSH],
    }
    return share


@pytest.mark.parametrize(
    ("key", "value", "message"),
    [
        (guard.KEYCHAIN, [], "share extension Keychain"),
        (guard.GROUPS, [], "share extension App Group"),
        (guard.APS, "production", "receives pushes"),
        ("com.apple.developer.team-identifier", "ZYXWVUTSRQ", "share a signing team"),
    ],
)
def test_archive_checks_the_share_extension(signed_archive, key, value, message):
    root, app, _, signed = signed_archive
    share = add_share(app, signed)
    assert guard.check_archive(root, "28", REVISION) == "ABCDEFGHIJ"
    signed[share][key] = value
    with pytest.raises(ValueError, match=message):
        guard.check_archive(root, "28", REVISION)


def test_archive_requires_the_share_extension_once_its_source_exists(signed_archive, tmp_path, monkeypatch):
    root, _, _, _ = signed_archive
    (tmp_path / "source/Share").mkdir(parents=True)
    monkeypatch.setattr(guard, "APPLE", tmp_path / "source")
    with pytest.raises(FileNotFoundError):
        guard.check_archive(root, "28", REVISION)


def share_source(root):
    (root / "Share").mkdir()
    write_plist(
        root / guard.SHARE[1],
        {
            guard.SOURCE_REVISION: "$(HEINZEL_SOURCE_REVISION)",
            "NSExtension": {"NSExtensionPointIdentifier": "com.apple.share-services"},
            "HeinzelPushKeychainGroup": "push",
        },
    )
    write_plist(root / guard.SHARE_ENTITLEMENTS, {guard.GROUPS: [guard.APP_GROUP], guard.KEYCHAIN: ["push"]})
    settings = {
        "PRODUCT_BUNDLE_IDENTIFIER": guard.SHARE[2],
        "INFOPLIST_FILE": guard.SHARE[1],
        "CODE_SIGN_ENTITLEMENTS": str(guard.SHARE_ENTITLEMENTS),
    }
    return {
        "T": {"isa": "PBXNativeTarget", "name": "HeinzelShare", "buildConfigurationList": "L", "productReference": "P"},
        "L": {"buildConfigurations": ["C"]},
        "C": {"buildSettings": settings},
        "E": {"isa": "PBXBuildFile", "fileRef": "P"},
    }


def test_share_source_contract(tmp_path, monkeypatch):
    objects = share_source(tmp_path)
    monkeypatch.setattr(guard, "PUSH_KEYCHAIN", "push")
    monkeypatch.setattr(guard, "check_share_info", lambda _info, _keychain: None)
    assert guard.has_share(tmp_path, {})
    guard.check_share_source(tmp_path, objects, "push")
    objects["E"]["platformFilter"] = "ios"
    with pytest.raises(ValueError, match="iOS and Mac"):
        guard.check_share_source(tmp_path, objects, "push")
    del objects["T"]
    with pytest.raises(ValueError, match="target is missing"):
        guard.check_share_source(tmp_path, objects, "push")


@pytest.mark.skipif(sys.platform != "darwin", reason="Apple project parsing uses plutil")
def test_the_project_compiles_no_debug_only_code_into_release():
    """The cookie hand-off demo and other `#if DEBUG` hooks stay out of every Release configuration (bead qb6uo)."""
    project = guard.APPLE / guard.PROJECT
    objects = guard.json.loads(guard.output(["/usr/bin/plutil", "-convert", "json", "-o", "-", str(project)]))[
        "objects"
    ]
    guard.check_release_conditions(objects)
    release = next(
        item for item in objects.values() if item.get("isa") == "XCBuildConfiguration" and item["name"] == "Release"
    )
    release["buildSettings"]["SWIFT_ACTIVE_COMPILATION_CONDITIONS"] = "$(inherited) DEBUG"
    with pytest.raises(ValueError, match="DEBUG compilation condition"):
        guard.check_release_conditions(objects)


@pytest.mark.parametrize("marker", guard.DEBUG_ONLY_MARKERS)
def test_an_archive_holding_a_debug_only_hook_is_refused(signed_archive, marker):
    archive, app, _, _ = signed_archive
    guard.check_archive(archive, "28", REVISION)
    (app / "Heinzel").write_bytes(b"\x00binary\x00" + marker + b"\x00")
    with pytest.raises(ValueError, match="Debug-only"):
        guard.check_archive(archive, "28", REVISION)

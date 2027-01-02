"""Draw every widget in every state and size, without a simulator: the look behind `apple_widget_gallery_test`.

`uv run python tests/apple_widget_gallery.py OUT [MAIN.swift] [--mac]` compiles the widgets with the gallery and writes
one PNG each. By default as Mac Catalyst, which runs the iPhone's own code, Lock Screen kinds included, on this Mac;
with `--mac` the Mac widget. The Live Activities are left out: Catalyst has them only from 27.3. "From my Heinzels" is
compiled, so that no two views share a name, and drawn by `apple/tests/HeinzelCardDrawing.swift`.
"""

import platform
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
GALLERY = ROOT / "tests/fixtures/apple-widget-gallery"
SHARED = [
    "DeviceActionKey",
    "DeviceAction",
    "PushKeyStore",
    "AttentionState",
    "AttentionClient",
    "DeviceActionSigner",
    "AttentionIntents",
    "LiveActivities",
    "LiveDisplayKey",
    "PushPayload",
    "SoundscapeIntents",
    "SoundscapePlayback",
    "SoundscapeRepeat",
    "AlbumLibrary",
    "NativeRoute",
    "ActivityWidgetData",
    "ActivityCatalog",
    "WidgetCredentialStore",
    "WidgetSnapshotClient",
    "WidgetFencedEnrollment",
    "WidgetRenewal",
    "WidgetEnrollmentTransport",
    *(f"HeinzelCard{name}" for name in ("", "Reading", "Colours", "Icons", "Store", "Client", "Press", "Picker")),
]
CARD_WIDGET = [f"HeinzelCard{name}" for name in ("Plan", "View", "ViewParts", "ViewChart", "ViewPage", "Widget")]


def faces(folder: Path) -> Path:
    """The made-up Heinzels as PNG, and hz's own mark."""
    folder.mkdir(parents=True, exist_ok=True)
    script = folder / "artwork.js"
    subprocess.run(
        [
            "bash",
            str(ROOT / "apple/scripts/update-widget-artwork"),
            str(ROOT / "web/src/components/heinzel.ts"),
            str(script),
        ],
        check=True,
        timeout=60,
    )
    subprocess.run(["node", str(GALLERY / "faces.mjs"), str(script), str(folder)], check=True, timeout=60)
    crew = ROOT / "apple/Shared/Brand.xcassets/HeinzelCrew.imageset/HeinzelCrew.svg"
    shutil.copyfile(crew, folder / "crew.svg")
    drawn = sorted(str(path) for path in folder.glob("*.svg"))
    subprocess.run(
        ["sips", "-s", "format", "png", "-Z", "200", *drawn, "--out", str(folder)],
        check=True,
        stdout=subprocess.DEVNULL,
        timeout=60,
    )
    return folder


def source(main: Path) -> str:
    """The widgets without their @main, with what only WidgetKit can set replaced, then the gallery."""
    widgets = (ROOT / "apple/Widgets/HeinzelWidgets.swift").read_text(encoding="utf-8")
    # Record the actual SwiftUI accessibility arguments on each rendered Write card, including private branches.
    start, end = widgets.index("private struct WritePromptWidgetView:"), widgets.index("private struct WidgetLauncher:")
    write = (
        widgets[start:end]
        .replace(".accessibilityLabel(", ".probeLabel(")
        .replace(".accessibilityValue(", ".probeValue(")
    )
    widgets = widgets[:start] + write + widgets[end:]
    for old, new in (
        ("@main\nstruct HeinzelWidgets: WidgetBundle", "struct HeinzelWidgets: WidgetBundle"),
        ("        MeetingLiveActivity()\n        WorkLiveActivity()\n", ""),
        ("\\.widgetFamily", "\\.probeFamily"),
        (".widgetURL(", ".probeTap("),
        ("\\.showsWidgetContainerBackground", "\\.probeContainer"),
        ('Image("HeinzelCrew")', "crewImage()"),
    ):
        widgets = widgets.replace(old, new)
    return "\n".join(
        [widgets, (GALLERY / "common.swift").read_text(encoding="utf-8"), main.read_text(encoding="utf-8")]
    )


def activities(folder: Path) -> Path:
    """`LiveActivities.swift` without its ActivityKit types on Catalyst, whose SDK before 27.3 refuses them."""
    text = (ROOT / "apple/Shared/LiveActivities.swift").read_text(encoding="utf-8")
    copy = folder / "LiveActivities.swift"
    copy.write_text(text.replace("#if os(iOS)\n", "#if os(iOS) && !targetEnvironment(macCatalyst)\n"), encoding="utf-8")
    return copy


def build(folder: Path, main: Path = GALLERY / "main.swift", *, mac: bool = False, seconds: float = 400) -> Path:
    """Compile the gallery; returns the program."""
    file, program = folder / "WidgetGallery.swift", folder / "widget-gallery"
    file.write_text(source(main), encoding="utf-8")
    sdk = subprocess.run(
        ["xcrun", "--sdk", "macosx", "--show-sdk-path"], check=True, capture_output=True, text=True, timeout=60
    ).stdout.strip()
    ios = f"{sdk}/System/iOSSupport"
    catalyst = [
        "-Fsystem",
        f"{ios}/System/Library/Frameworks",
        "-I",
        f"{ios}/usr/lib/swift",
        "-L",
        f"{ios}/usr/lib/swift",
    ]
    target = f"{platform.machine()}-apple-" + ("macosx15.0" if mac else "ios18.0-macabi")
    command = [
        "xcrun",
        "--sdk",
        "macosx",
        "swiftc",
        "-wmo",
        "-Onone",
        "-parse-as-library",
        "-suppress-warnings",
        "-swift-version",
        "6",
    ]
    shared = [str(ROOT / "apple/Shared" / f"{name}.swift") for name in SHARED if name != "LiveActivities"]
    shared.append(str(activities(folder)))
    shared += [str(ROOT / "apple/Widgets" / f"{name}.swift") for name in CARD_WIDGET]
    command += ["-target", target, *([] if mac else catalyst), *shared, str(file), "-o", str(program)]
    subprocess.run(command, check=True, timeout=seconds)
    return program


if __name__ == "__main__":
    words = [word for word in sys.argv[1:] if word != "--mac"]
    out = Path(words[0]).resolve()
    out.mkdir(parents=True, exist_ok=True)
    work = out / ".work"
    look = faces(work)
    made = build(work, *(Path(word) for word in words[1:2]), mac="--mac" in sys.argv)
    subprocess.run([str(made), str(look), str(out)], check=True, timeout=200)

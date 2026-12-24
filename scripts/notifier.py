# /// script
# requires-python = ">=3.15"
# dependencies = []
# ///
"""Build Heinzel Notifier, hz's macOS notifier app, into the package: `make notifier` (ADR 0043).

Compiles src/heinzel/modules/system/notify/macos/main.swift for arm64 and x86_64 (macOS 13+), joins them with lipo,
draws the icon from heinzel*.svg with icon.swift and iconutil, writes Info.plist with the sources' digest as
CFBundleVersion and signs the bundle ad hoc (`codesign --sign -`). The result, HeinzelNotifier.app beside the
sources, is not in git; the wheel ships it. The app runs on macOS 13 or later; building it needs macOS 14 or later
(AppKit reads SVG from 14 on) with the Xcode Command Line Tools (`xcode-select --install`); elsewhere it says so and
exits 1.

`icons` (`make icons`) draws Heinzelmännchen from web/src/components/heinzel.ts, the shapes the web app's avatars
are drawn from too, an original drawing and never an emoji font's artwork: heinzel.svg (the default one, cropped to
the bust) and heinzel-swarm.svg (a busy swarm of them, the product's logo). From those it makes everything else:
web/public/favicon.svg, favicon.ico, the images the web app's manifest names and the built-in theme's logo (ADR
0044); every app icon shows one Heinzelmännchen on white, the swarm is the logo. The desktop app's icon is the one
exception: three of them (heinzel-trio.svg); `desktop-icon` redraws only that one. They are committed, because
the Linux build has nothing to draw them with; tests check the SVGs. The PNG files' bytes depend on the macOS that
drew them, so redraw them only when the drawing changes.
"""

import hashlib
import json
import platform
import plistlib
import re
import shutil
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SOURCES = ROOT / "src" / "heinzel" / "modules" / "system" / "notify" / "macos"
APP = SOURCES / "HeinzelNotifier.app"
PACKAGED = "heinzel/modules/system/notify/macos/HeinzelNotifier.app"
"""Where the wheel ships it; the sdist has it under src/."""
TARGETS = ("arm64-apple-macos13", "x86_64-apple-macos13")
ICON_SIZES = (16, 32, 128, 256, 512)
TOOLS = ("swiftc", "lipo", "iconutil", "codesign")
PUBLIC = ROOT / "web" / "public"
WEB_ICONS = {
    "icons/icon-192.png": (192, "tile"),
    "icons/icon-512.png": (512, "tile"),
    "icons/maskable-512.png": (512, "maskable"),
    "icons/apple-touch-icon.png": (180, "maskable"),  # iOS and macOS round it themselves
}
"""The web app's icons by path under web/public: their size and icon.swift's style; on a white tile."""
FAVICON_SIZES = (16, 32)
DRAWING = ROOT / "web" / "src" / "components" / "heinzel.ts"
"""Where Heinzelmännchen is drawn, as shapes the web app also draws its avatars from."""
ARTWORK = SOURCES / "heinzel.svg"
"""One Heinzelmännchen, the default one (grown, cropped to the bust): what every app icon shows."""
DANCE = ROOT / "web" / "public" / "loading-dance.svg"
"""The four dancing in a ring while hz starts."""
DESKTOP_ICON = ROOT / "desktop" / "assets" / "heinzel.icns"
"""The trio as a Mac icon file: what the Electron app for the Mac showed. No build packages it any more."""
DESKTOP_ARTWORK = ROOT / "desktop" / "assets" / "heinzel-trio.svg"
"""Three Heinzelmännchen, what the desktop app's icon shows (owner decision): its own icon among the apps."""
SWARM = SOURCES / "heinzel-swarm.svg"
"""A busy swarm of them, the product's logo: the logo, not an app icon."""
THEME_LOGO = ROOT / "src" / "heinzel" / "kernel" / "assets" / "theme" / "logo"
"""The built-in theme's logo (ADR 0044): the swarm as its mark, and wordmarks made from it."""
APPLE_CREW = ROOT / "apple" / "Shared" / "Brand.xcassets" / "HeinzelCrew.imageset" / "HeinzelCrew.svg"
COPIES = {PUBLIC / "favicon.svg": ARTWORK, THEME_LOGO / "mark.svg": SWARM, APPLE_CREW: SWARM}
"""Byte-for-byte copies of the artwork, for what can't reach it where it is."""
WORDMARKS = {"wordmark-light.svg": ("light", "#263b32"), "wordmark-dark.svg": ("dark", "#e9ede5")}
"""The built-in theme's wordmarks: the background each is for, and the name's colour on it."""
SOURCE_NAMES = ("Info.plist", "heinzel-swarm.svg", "heinzel.svg", "icon.swift", "main.swift")
"""The app's sources, in the order its version digests them."""


def _version() -> str:
    """The digest of the sources, as `heinzel.modules.system.notify._macos.source_version` computes it.

    Standard library only: the build hook runs this in an isolated build environment without hz's dependencies.
    """
    digest = hashlib.sha256()
    for name in SOURCE_NAMES:
        digest.update(name.encode() + b"\0" + (SOURCES / name).read_bytes() + b"\0")
    return digest.hexdigest()[:16]


BUILD_TIMEOUT = 600
"""Seconds one compiler or signing step may take."""


def _run(*command: str) -> None:
    subprocess.run(command, check=True, timeout=BUILD_TIMEOUT)  # noqa: S603 - fixed tools, arguments only


def current() -> bool:
    """Whether the built app is there and was built from these sources."""
    plist = APP / "Contents" / "Info.plist"
    return plist.is_file() and f"<string>{_version()}</string>" in plist.read_text(encoding="utf-8")


def wordmark(background: str, fill: str) -> str:
    """The built-in theme's wordmark: the artwork's shapes, 200 high, and the name beside them.

    Raises:
        ValueError: heinzel.svg isn't one <svg> element with shapes in it.
    """
    without_comments = re.sub(r"<!--.*?-->", "", SWARM.read_text(encoding="utf-8"), flags=re.DOTALL)
    match = re.fullmatch(r"\s*<svg\b[^>]*>(.*)</svg>\s*", without_comments, re.DOTALL)
    if match is None or not match.group(1).strip():
        msg = f"{SWARM.name} isn't one <svg> element with shapes in it"
        raise ValueError(msg)
    shapes = "".join(f"    {line.strip()}\n" for line in match.group(1).splitlines() if line.strip())
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1120 200" role="img" aria-label="Heinzelmännchen">\n'
        f"  <!-- The built-in theme's wordmark on a {background} background,"
        " made from heinzel-swarm.svg by `make icons`. -->\n"
        '  <g transform="scale(0.390625)">\n'
        f"{shapes}"
        "  </g>\n"
        '  <text x="228" y="138" font-family="ui-sans-serif, system-ui, -apple-system, sans-serif" font-size="104"\n'
        f'        font-weight="600" fill="{fill}">Heinzelmännchen</text>\n'
        "</svg>\n"
    )


def _ico(images: list[tuple[int, bytes]]) -> bytes:
    """An .ico file holding PNG images, as every browser reads them."""
    header = struct.pack("<HHH", 0, 1, len(images))
    offset, entries, data = 6 + 16 * len(images), b"", b""
    for size, png in images:
        entries += struct.pack("<BBBBHHII", size, size, 0, 0, 1, 32, len(png), offset + len(data))
        data += png
    return header + entries + data


MACOS_FOR_SVG = (14, 0)
"""The first macOS whose AppKit reads SVG, which icon.swift needs to draw heinzel.svg."""


def _svg_ready() -> bool:
    """Whether this Mac's AppKit reads SVG."""
    release = tuple(int(part) for part in platform.mac_ver()[0].split(".")[:2] if part.isdigit())
    return release >= MACOS_FOR_SVG


def artwork_for(pixels: int) -> Path:  # noqa: ARG001 - the size no longer matters: an app icon is one Heinzelmännchen
    """The drawing an icon of this many pixels shows: one friendly Heinzelmännchen at every size.

    The swarm is the product's logo (README, hero, the theme's mark), never an app icon.
    """
    return ARTWORK


DRAW = (
    "const m = await import(process.argv[1]); const fs = await import('node:fs');"
    " fs.writeFileSync(process.argv[2], m.heinzelSvg({}, 'bust', true));"
    " fs.writeFileSync(process.argv[3], m.heinzelSwarmSvg());"
    " fs.writeFileSync(process.argv[4], m.heinzelDanceSvg());"
    " fs.writeFileSync(process.argv[5], m.heinzelTrioSvg());"
)
"""Writes heinzel.svg, heinzel-swarm.svg, loading-dance.svg and heinzel-trio.svg from the drawing (node runs TypeScript
as it is)."""


def draw() -> None:
    """Write heinzel.svg, heinzel-swarm.svg and the others from web/src/components/heinzel.ts.

    Raises:
        SystemExit: Without node.
    """
    node = shutil.which("node")
    if node is None:
        msg = "node not found: make setup installs what the web app needs"
        raise SystemExit(msg)
    _run(
        node,
        "--input-type=module",
        "-e",
        DRAW,
        DRAWING.as_uri(),
        str(ARTWORK),
        str(SWARM),
        str(DANCE),
        str(DESKTOP_ARTWORK),
    )


def _icns(icon: Path, work: Path, target: Path, artwork: Path | None = None) -> None:
    """Write the app icon, an .icns of the Heinzelmännchen tile (or of ``artwork``), to ``target``."""
    iconset = work / f"{target.stem}.iconset"
    iconset.mkdir(exist_ok=True)
    for size in ICON_SIZES:
        for name, pixels in ((f"icon_{size}x{size}.png", size), (f"icon_{size}x{size}@2x.png", size * 2)):
            _run(str(icon), str(artwork or artwork_for(pixels)), str(iconset / name), str(pixels), "tile")
    target.parent.mkdir(parents=True, exist_ok=True)
    _run("iconutil", "-c", "icns", "-o", str(target), str(iconset))


def _drawable() -> None:
    """Refuse off macOS 14 or later, or without the Command Line Tools.

    Raises:
        SystemExit: When the icons can't be drawn here.
    """
    if sys.platform != "darwin" or shutil.which("swiftc") is None or not _svg_ready():
        msg = "The icons are drawn on macOS 14 or later with the Xcode Command Line Tools (xcode-select --install)."
        raise SystemExit(msg)


def icons() -> None:
    """Draw Heinzelmännchen from heinzel.ts, then every icon and logo from the two SVGs that gives.

    Raises:
        SystemExit: Off macOS 14 or later, or without the Command Line Tools or node.
    """
    _drawable()
    draw()
    with tempfile.TemporaryDirectory(prefix="hz-icons-") as directory:
        work = Path(directory)
        icon = work / "icon"
        _run("swiftc", "-O", "-o", str(icon), str(SOURCES / "icon.swift"))
        for name, (size, style) in WEB_ICONS.items():
            target = PUBLIC / name
            target.parent.mkdir(parents=True, exist_ok=True)
            _run(str(icon), str(artwork_for(size)), str(target), str(size), style)
        favicons = []
        for size in FAVICON_SIZES:
            out = work / f"favicon-{size}.png"
            _run(str(icon), str(artwork_for(size)), str(out), str(size))
            favicons.append((size, out.read_bytes()))
        (PUBLIC / "favicon.ico").write_bytes(_ico(favicons))
        _icns(icon, work, DESKTOP_ICON, DESKTOP_ARTWORK)
    for copy, source in COPIES.items():
        copy.write_bytes(source.read_bytes())
    for name, (background, fill) in WORDMARKS.items():
        (THEME_LOGO / name).write_text(wordmark(background, fill), encoding="utf-8")
    stamp_icons()
    print(
        f"Drew {len(WEB_ICONS)} icons and favicon.ico into {PUBLIC.relative_to(ROOT)}, "
        f"and the theme's logo, from {DRAWING.name}"
    )


def desktop_icon() -> None:
    """Draw the trio again and only the desktop app's heinzel.icns from it, leaving every other image as it is.

    Raises:
        SystemExit: Off macOS 14 or later, or without the Command Line Tools or node.
    """
    _drawable()
    draw()
    with tempfile.TemporaryDirectory(prefix="hz-icons-") as directory:
        work = Path(directory)
        icon = work / "icon"
        _run("swiftc", "-O", "-o", str(icon), str(SOURCES / "icon.swift"))
        _icns(icon, work, DESKTOP_ICON, DESKTOP_ARTWORK)
    print(f"Drew {DESKTOP_ICON.relative_to(ROOT)} from {DESKTOP_ARTWORK.name}")


def icon_revision() -> str:
    """A shared content fingerprint for every favicon and installed-app icon reference."""
    digest = hashlib.sha256()
    for name in ("favicon.svg", "favicon.ico", *WEB_ICONS):
        digest.update(name.encode() + b"\0" + (PUBLIC / name).read_bytes() + b"\0")
    return digest.hexdigest()[:12]


def stamp_icons() -> None:
    """Give browsers and installed apps new URLs when the committed artwork bytes change."""
    revision = icon_revision()
    page = ROOT / "web" / "index.html"
    paths = ("favicon.svg", "favicon.ico", "icons/apple-touch-icon.png", "manifest.webmanifest")
    pattern = r"/(?:" + "|".join(re.escape(path) for path in paths) + r")(?:\?v=[a-f0-9]+)?"
    page.write_text(
        re.sub(pattern, lambda match: match[0].split("?")[0] + f"?v={revision}", page.read_text("utf-8")),
        encoding="utf-8",
    )
    path = PUBLIC / "manifest.webmanifest"
    manifest = json.loads(path.read_text("utf-8"))
    for icon in manifest["icons"]:
        icon["src"] = icon["src"].split("?")[0] + f"?v={revision}"
    path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def build() -> None:
    """Build the app beside its sources, replacing an older one.

    Raises:
        SystemExit: Off macOS 14 or later, or without the Command Line Tools.
    """
    if sys.platform != "darwin":
        msg = "Heinzel Notifier builds on macOS only; a wheel built elsewhere uses osascript."
        raise SystemExit(msg)
    if not _svg_ready():
        msg = "Heinzel Notifier builds on macOS 14 or later, whose AppKit draws its icon from heinzel.svg."
        raise SystemExit(msg)
    missing = [tool for tool in TOOLS if shutil.which(tool) is None]
    if missing:
        msg = f"{', '.join(missing)} not found: install the Xcode Command Line Tools (xcode-select --install)"
        raise SystemExit(msg)
    version = _version()
    with tempfile.TemporaryDirectory(prefix="hz-notifier-build-") as directory:
        work = Path(directory)
        app = work / "HeinzelNotifier.app"
        (app / "Contents" / "MacOS").mkdir(parents=True)
        (app / "Contents" / "Resources").mkdir()
        slices = []
        for target in TARGETS:
            out = work / f"notifier-{target}"
            _run("swiftc", "-O", "-target", target, "-o", str(out), str(SOURCES / "main.swift"))
            slices.append(str(out))
        _run("lipo", "-create", "-output", str(app / "Contents" / "MacOS" / "notifier"), *slices)
        icon = work / "icon"
        _run("swiftc", "-O", "-o", str(icon), str(SOURCES / "icon.swift"))
        _icns(icon, work, app / "Contents" / "Resources" / "heinzel.icns")
        shutil.copyfile(SOURCES / "heinzel.svg", app / "Contents" / "Resources" / "face.svg")
        plist = (SOURCES / "Info.plist").read_text(encoding="utf-8").replace("@VERSION@", version)
        (app / "Contents" / "Info.plist").write_text(plist, encoding="utf-8")
        _run("codesign", "--force", "--sign", "-", "--identifier", "dev.heinzel.notifier", str(app))
        _run("codesign", "--verify", "--strict", str(app))
        shutil.rmtree(APP, ignore_errors=True)
        shutil.copytree(app, APP, symlinks=True)
    print(f"Built {APP.relative_to(ROOT)} ({version})")
    if PROOF_SOURCE.is_file():
        render_proof()


PROOF_SOURCE = ROOT / "tests" / "fixtures" / "notifier" / "render_proof.swift"
PROOF = ROOT / "build" / "notifier-render-proof"
"""Where `make notifier` leaves the face-rendering proof for tests/e2e/notifier_face_test.py (source checkouts)."""


def proof_source() -> str:
    """The production helpers of main.swift (before the application delegate) followed by the proof harness.

    Raises:
        SystemExit: If main.swift no longer defines its helpers before the application delegate.
    """
    prefix, separator, _delegate = (SOURCES / "main.swift").read_text().partition("final class Notifier:")
    if not separator:
        msg = "main.swift must define its helper functions before the application delegate"
        raise SystemExit(msg)
    return prefix + PROOF_SOURCE.read_text()


def render_proof() -> None:
    """Compile the face-rendering proof into a minimal app with the bundled face, stamped with its source digest.

    Bead 4mgv: compiling inside the timed test overran its budget on a loaded runner; this build has no such clock.
    """
    source = proof_source()
    with tempfile.TemporaryDirectory(prefix="hz-render-proof-") as directory:
        work = Path(directory)
        swift = work / "render.swift"
        swift.write_text(source)
        contents = work / "RenderingProof.app" / "Contents"
        (contents / "MacOS").mkdir(parents=True)
        (contents / "Resources").mkdir()
        shutil.copyfile(SOURCES / "heinzel.svg", contents / "Resources" / "face.svg")
        with (contents / "Info.plist").open("wb") as handle:
            plistlib.dump({"CFBundleExecutable": "render", "CFBundlePackageType": "APPL"}, handle)
        target = f"{platform.machine()}-apple-macos13"  # the production slice's settings reuse its SDK module cache
        _run("swiftc", "-O", "-target", target, str(swift), "-o", str(contents / "MacOS" / "render"))
        shutil.rmtree(PROOF, ignore_errors=True)
        PROOF.mkdir(parents=True)
        shutil.copytree(work / "RenderingProof.app", PROOF / "RenderingProof.app", symlinks=True)
        (PROOF / "source.sha256").write_text(hashlib.sha256(source.encode()).hexdigest() + "\n")
    print(f"Built {PROOF / 'RenderingProof.app'}")


if __name__ == "__main__":
    if sys.argv[1:] == ["--check"]:
        sys.exit(0 if current() else 1)
    if sys.argv[1:] == ["icons"]:
        icons()
        sys.exit(0)
    if sys.argv[1:] == ["desktop-icon"]:
        desktop_icon()
        sys.exit(0)
    build()

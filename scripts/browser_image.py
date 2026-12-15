# /// script
# requires-python = ">=3.15"
# dependencies = []
# ///
"""The Linux web e2e lanes' browser image (bead 5bxj5): its build arguments, and whether it fits this checkout.

`args` prints `core=VERSION` and `integrity=SHA512` of web/pnpm-lock.yaml's playwright-core, for the image build.
`check` compares the image's marker with web/package.json and prints `fresh=true` or `fresh=false`; the e2e job
falls back to today's install on `false`, so a stale image is never used silently.
"""

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MARKER = Path("/opt/heinzel/playwright-core")


def pinned(package_json: str) -> str:
    """The exact playwright-core version web/package.json pins.

    Raises:
        ValueError: No exact pin.
    """
    match = re.search(r'^\s*"playwright-core": "(\d+\.\d+\.\d+)",?$', package_json, re.MULTILINE)
    if not match:
        msg = "web/package.json pins no exact playwright-core version"
        raise ValueError(msg)
    return match.group(1)


def integrity(lockfile: str, version: str) -> str:
    """The lockfile's sha512 integrity of that playwright-core tarball.

    Raises:
        ValueError: The lockfile has no such package entry.
    """
    match = re.search(
        rf"^  playwright-core@{re.escape(version)}:\n    resolution: \{{integrity: (sha512-[A-Za-z0-9+/=]+)\}}$",
        lockfile,
        re.MULTILINE,
    )
    if not match:
        msg = f"web/pnpm-lock.yaml has no integrity for playwright-core@{version}"
        raise ValueError(msg)
    return match.group(1)


def fresh(marker: Path, package_json: str) -> bool:
    """Whether the image's browsers are those of the playwright-core this checkout pins."""
    try:
        have = marker.read_text(encoding="utf-8").strip()
    except OSError:
        return False
    return have == pinned(package_json)


def main(argv: list[str], root: Path = ROOT, marker: Path = MARKER) -> int:
    """Print the build arguments (`args`) or the freshness of the running image (`check`)."""
    package_json = (root / "web/package.json").read_text(encoding="utf-8")
    if argv == ["args"]:
        version = pinned(package_json)
        lock = (root / "web/pnpm-lock.yaml").read_text(encoding="utf-8")
        print(f"core={version}\nintegrity={integrity(lock, version)}")
        return 0
    if argv == ["check"]:
        ok = fresh(marker, package_json)
        if not ok:
            have = marker.read_text(encoding="utf-8").strip() if marker.is_file() else "none"
            print(
                f"::warning title=Stale browser image::the image has playwright-core {have}, web/package.json pins "
                f"{pinned(package_json)}: installing the browsers as without the image",
                file=sys.stderr,
            )
        print(f"fresh={'true' if ok else 'false'}")
        return 0
    print("usage: browser_image.py args|check", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))

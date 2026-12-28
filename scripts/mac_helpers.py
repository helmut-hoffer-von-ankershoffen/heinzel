# /// script
# requires-python = ">=3.15"
# dependencies = []
# ///
"""Build hz's small programs for the Mac into the package: `make mac-helpers`.

Each is one Swift file that uses a framework Python can't reach. This compiles it for arm64 and x86_64, joins the two
with lipo and signs the program ad hoc. The program and `<name>.version`, the digest of its source, lie beside the
source and are not in git; the wheel ships them. No model is in them. Building needs the Xcode Command Line Tools with
the SDK of the newest macOS named in `HELPERS`; elsewhere this says so and exits 1.
"""

import hashlib
import shutil
import subprocess
import sys
import tempfile
import zipfile
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TOOLS = ("swiftc", "lipo", "codesign")
BUILD_TIMEOUT = 600
"""Seconds one compiler or signing step may take."""


@dataclass(frozen=True, slots=True)
class Helper:
    """One program: its name, the folder of its main.swift as the wheel names it, and the first macOS it runs on."""

    name: str
    packaged: str
    macos: int

    @property
    def folder(self) -> Path:
        """Where its source is, and where the built program goes."""
        return ROOT / "src" / self.packaged

    @property
    def program(self) -> Path:
        """The built program."""
        return self.folder / self.name

    @property
    def stamp(self) -> Path:
        """Which source it was built from."""
        return self.folder / f"{self.name}.version"

    def version(self) -> str:
        """The digest of the source."""
        return hashlib.sha256((self.folder / "main.swift").read_bytes()).hexdigest()[:16]

    def current(self) -> bool:
        """Whether the built program is there and was built from this source."""
        return (
            self.program.is_file()
            and self.stamp.is_file()
            and self.stamp.read_text(encoding="utf-8").strip() == self.version()
        )


HELPERS = (
    Helper("heinzel-hearing", "heinzel/modules/heinzel/hearing", 26),
    Helper("heinzel-mind", "heinzel/services/ai/mind", 26),
)
"""Every one of them: speech to words (ADR 0230), small questions about a text (ADR 0235)."""


def _run(*command: str) -> None:
    subprocess.run(command, check=True, timeout=BUILD_TIMEOUT)  # noqa: S603 - fixed tools, arguments only


def build(helper: Helper) -> None:
    """Build one program and write its version beside it.

    Raises:
        SystemExit: Off macOS, or without the Command Line Tools.
    """
    if sys.platform != "darwin" or any(shutil.which(tool) is None for tool in TOOLS):
        msg = f"{helper.name} builds on macOS with the Xcode Command Line Tools and the macOS {helper.macos} SDK."
        raise SystemExit(msg)
    with tempfile.TemporaryDirectory(prefix=f"hz-{helper.name}-") as directory:
        work = Path(directory)
        slices = []
        for chip in ("arm64", "x86_64"):
            out = work / chip
            target = f"{chip}-apple-macos{helper.macos}"
            _run("swiftc", "-O", "-target", target, "-o", str(out), str(helper.folder / "main.swift"))
            slices.append(str(out))
        whole = work / helper.name
        _run("lipo", "-create", "-output", str(whole), *slices)
        _run("codesign", "--force", "--sign", "-", "--identifier", f"dev.heinzel.{helper.name}", str(whole))
        helper.stamp.unlink(missing_ok=True)
        shutil.move(whole, helper.program)
        helper.stamp.write_text(f"{helper.version()}\n", encoding="utf-8")
    print(f"Built {helper.program.relative_to(ROOT)} ({helper.version()})")


def shipped(wheel: Path) -> None:
    """Hold a wheel to every program, built from the source of this checkout.

    Raises:
        SystemExit: If one is missing, or was built from another source.
    """
    with zipfile.ZipFile(wheel) as archive:
        names = set(archive.namelist())
        for helper in HELPERS:
            program, stamp = (f"{helper.packaged}/{path.name}" for path in (helper.program, helper.stamp))
            if not {program, stamp} <= names:
                msg = f"{wheel.name} lacks {program}"
                raise SystemExit(msg)
            if archive.read(stamp).decode().strip() != helper.version():
                msg = f"{wheel.name} has a {helper.name} of another source"
                raise SystemExit(msg)


def main(words: list[str]) -> None:
    """Build them all; `packed` prints what of them goes into the wheel, below src/; `shipped WHEEL` looks into one."""
    if words[:1] == ["shipped"]:
        [wheel] = words[1:]
        shipped(Path(wheel))
        return
    for helper in HELPERS:
        if words == ["packed"]:
            print(f"{helper.packaged}/{helper.program.name}\n{helper.packaged}/{helper.stamp.name}")
        else:
            build(helper)


if __name__ == "__main__":
    main(sys.argv[1:])

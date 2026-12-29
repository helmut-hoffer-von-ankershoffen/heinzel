"""Whether an app on this Mac is the published one of this project, by Apple's rule for who signed it.

A file of its own, which no published hz has loaded (ADR 0180).
"""

import plistlib
import subprocess
from pathlib import Path
from typing import Final, cast
from xml.parsers.expat import ExpatError

from heinzel.services.core._desktop_app import NATIVE_ID, desktop_app_here

TEAM: Final = "FTG4WSW86A"
"""The project's team at Apple, as every published app names it. Nothing a user sets changes it."""
SIGNED_BY_US: Final = (
    "anchor apple generic and certificate 1[field.1.2.840.113635.100.6.2.6] exists"
    f' and certificate leaf[field.1.2.840.113635.100.6.1.13] exists and certificate leaf[subject.OU] = "{TEAM}"'
)
"""Apple's rule for a Developer ID application, with our team."""
ASKS_PERSON: Final = "HeinzelAsksPerson"
"""In the Info.plist of an app that can ask for the person: an older one would open its window instead (ADR 0199)."""
_CODESIGN = "/usr/bin/codesign"
_SECONDS: Final = 10


def asking_program() -> Path | None:
    """The program of the installed Mac app that asks for the person under its own name; None when there is none.

    The signature is looked at first, for it seals the Info.plist too.
    """
    app = desktop_app_here()
    if app is None or app.variant != "native":
        return None
    bundle = Path(app.path)
    rule = f'identifier "{NATIVE_ID}" and {SIGNED_BY_US}'
    try:
        seen = subprocess.run(  # noqa: S603 - a fixed system program and the app's own place
            [_CODESIGN, "--verify", "--strict", f"-R={rule}", str(bundle)],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=_SECONDS,
            check=False,
        )
        if seen.returncode != 0:
            return None
        facts = cast("object", plistlib.loads((bundle / "Contents" / "Info.plist").read_bytes()))
    except (OSError, ValueError, ExpatError, subprocess.SubprocessError):
        return None
    known = cast("dict[str, object]", facts) if isinstance(facts, dict) else {}
    name = known.get("CFBundleExecutable")
    if not isinstance(name, str) or known.get(ASKS_PERSON) is not True:
        return None
    return bundle / "Contents" / "MacOS" / Path(name).name


__all__ = ["ASKS_PERSON", "SIGNED_BY_US", "TEAM", "asking_program"]

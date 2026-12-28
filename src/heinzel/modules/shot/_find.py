"""The browser on this computer that can take a picture without a window: Chrome or one built like it."""

import shutil
import sys
from collections.abc import Callable
from pathlib import Path

from heinzel import HeinzelError

APPS = ("Google Chrome", "Chromium", "Microsoft Edge", "Brave Browser")
"""On a Mac, in this order, in either Applications folder. Safari and Firefox can't do this for hz."""
PROGRAMS = (
    "google-chrome",
    "google-chrome-stable",
    "chromium",
    "chromium-browser",
    "microsoft-edge",
    "brave-browser",
)
"""Elsewhere, in this order, on the search path."""
NONE_HERE = (
    "No browser here can take the picture. `hz shot PAGE` uses Google Chrome, Chromium, Microsoft Edge or Brave when "
    "one is installed; Safari and Firefox can't do it."
)


def find_browser(
    platform: str = sys.platform,
    folders: tuple[Path, ...] | None = None,
    which: Callable[[str], str | None] = shutil.which,
) -> Path:
    """The first of the known browsers that is installed.

    Raises:
        HeinzelError: If there is none.
    """
    if platform == "darwin":
        for name in APPS:
            for folder in folders or (Path("/Applications"), Path.home() / "Applications"):
                program = folder / f"{name}.app" / "Contents" / "MacOS" / name
                if program.is_file():
                    return program
    else:
        for name in PROGRAMS:
            if found := which(name):
                return Path(found)
    raise HeinzelError(NONE_HERE)

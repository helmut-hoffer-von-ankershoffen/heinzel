"""A plugin's own icons: `<package>/icons/<name>.svg` in its wheel, checked before it is drawn (ADR 0056).

A plugin names one with `plugin_icon=` beside the closed list `Icon`. The file is read as bytes, never imported or
inlined: the web head serves it at `ICON_ROUTE` under a policy that loads and runs nothing, and the app draws it as an
image. A file that is missing or fails the check is not used, so the closed icon shows instead.
"""

import hashlib
import re
import sys
import xml.etree.ElementTree as ET
from collections.abc import Iterable
from pathlib import Path

from heinzel.services.look._themes import svg_problem_with_limit
from heinzel.services.look._views import read_bundle_file
from heinzel.spec._lets import NAME_PATTERN

ICON_ROUTE = "/plugin-icons"
MAX_ICON_NAME = 64
MAX_ICON_BYTES = 64 * 1024
"""The largest icon file a plugin may ship, 64 KB."""
ICON_CSP = "default-src 'none'; style-src 'unsafe-inline'; sandbox"
"""The policy of a served icon: opened on its own, it loads nothing, runs nothing and is no part of this origin."""
MAX_ICONS = 64
"""Icon files of one plugin that doctor checks."""


def icons_package(records: Iterable[object], record: object) -> Path | None:
    """The `icons` directory of the package of `record`'s top-level module; a submodule shares its plugin's icons.

    `records` are the kernel's module records. The package is found among the imported ones by its `module` object,
    so no plugin code runs and an editable installation works like a wheel.
    """
    root = str(getattr(record, "qualname", "")).partition(".")[0]
    origin = getattr(record, "origin", None)
    top = next(
        (r for r in records if getattr(r, "qualname", None) == root and getattr(r, "origin", None) == origin), None
    )
    declared = getattr(top, "module", None)
    if declared is None:
        return None
    for package in list(sys.modules.values()):
        found = getattr(package, "__dict__", {})  # never `getattr` on the module: that may run a lazy loader
        if found.get("module") is declared and (paths := found.get("__path__")):
            return Path(next(iter(paths))).resolve() / "icons"
    return None


def read_plugin_icon(directory: Path, name: str) -> bytes:
    """The checked content of `<name>.svg` in the icons directory.

    Raises:
        ValueError: If the name is no icon name, or the file is missing, a link, too large or not a safe SVG image.
    """
    if len(name) > MAX_ICON_NAME or not NAME_PATTERN.fullmatch(name):
        msg = "isn't an icon name: lowercase and dashed, e.g. media"
        raise ValueError(msg)
    try:
        # From the package, so a linked `icons` directory is refused like a linked file.
        content = read_bundle_file(directory.parent, f"{directory.name}/{name}.svg")
    except OSError as exc:
        msg = f"can't be read: {directory.name}/{name}.svg is missing, a link or no file"
        raise ValueError(msg) from exc
    if problem := svg_problem_with_limit(content, MAX_ICON_BYTES) or _html_problem(content):
        raise ValueError(problem)
    return content


def _html_problem(content: bytes) -> str | None:
    """Why an SVG that passed the shared policy still is no icon: an HTML element, which a browser would act on."""
    root = ET.fromstring(content)  # noqa: S314 - the shared policy refused a DOCTYPE and entities before
    if any(element.tag.startswith("{http://www.w3.org/1999/xhtml}") for element in root.iter()):
        return "holds an HTML element; an icon is SVG alone"
    return None


def icon_digest(content: bytes) -> str:
    """What names this content in its URL, so a browser may keep it for good."""
    return hashlib.sha256(content).hexdigest()


def plugin_icon_url(records: Iterable[object], record: object, name: str | None) -> str | None:
    """Where the web head serves the module's own icon `name`, or None when it has no usable one."""
    if name is None:
        return None
    directory = icons_package(records, record)
    if directory is None:
        return None
    try:
        content = read_plugin_icon(directory, name)
    except ValueError:
        return None
    return f"{ICON_ROUTE}/{getattr(record, 'qualname', '')}/{name}/{icon_digest(content)}.svg"


def plugin_icon_problems(records: Iterable[object], record: object, names: Iterable[str]) -> list[tuple[str, str]]:
    """What is wrong with the module's icons: each declared name and each SVG file its package ships, for doctor."""
    records = tuple(records)
    directory = icons_package(records, record)
    wanted = set(names)
    top = "." not in str(getattr(record, "qualname", ""))
    if directory is not None and top and directory.is_dir():
        wanted |= {path.stem for path in sorted(directory.glob("*.svg"))[:MAX_ICONS]}
    found: list[tuple[str, str]] = []
    for name in sorted(wanted):
        if directory is None:
            found.append((name, "the module's package can't be found"))
            continue
        try:
            read_plugin_icon(directory, name)
        except ValueError as exc:
            found.append((name, " ".join(re.sub(r"[^ -~]", "?", str(exc)).split())[:200]))
    return found


__all__ = [
    "ICON_CSP",
    "ICON_ROUTE",
    "MAX_ICONS",
    "MAX_ICON_BYTES",
    "icon_digest",
    "icons_package",
    "plugin_icon_problems",
    "plugin_icon_url",
    "read_plugin_icon",
]

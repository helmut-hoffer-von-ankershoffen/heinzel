"""Which files the draft of a skill may have: their names, how many there are, and how large they are.

A file of its own, which no published hz has loaded (ADR 0180).
"""

import re

MAX_DRAFT_FILES = 16
MAX_DRAFT_PATH = 160
MAX_DRAFT_FILE_BYTES = 24 * 1024


def validate_skill_draft_files(files: dict[str, str]) -> None:
    """Look at names and sizes; no path is opened.

    Raises:
        ValueError: If one of them is not as it has to be.
    """
    if not 1 <= len(files) <= MAX_DRAFT_FILES or not files.get("SKILL.md"):
        msg = "Supply a nonempty SKILL.md and at most 16 files"
        raise ValueError(msg)
    seen: set[str] = set()
    for path, content in files.items():
        script = re.fullmatch(r"scripts/(?:[A-Za-z0-9_-]+/){0,2}[A-Za-z0-9_-]+\.py", path)
        supporting = re.fullmatch(
            r"(?:references|templates|assets)/(?:[A-Za-z0-9_-]+/){0,2}[A-Za-z0-9_-]+(?:\.[A-Za-z0-9_-]+)?", path
        )
        if path != "SKILL.md" and not (script or supporting):
            msg = "Use safe paths for supporting text or Python scripts"
            raise ValueError(msg)
        if path.casefold() in seen or len(path) > MAX_DRAFT_PATH or "\x00" in content:
            msg = "Draft files contain duplicate or invalid paths or content"
            raise ValueError(msg)
        seen.add(path.casefold())
        try:
            size = len(content.encode("utf-8"))
        except UnicodeError:
            msg = "Draft files must be valid UTF-8 text"
            raise ValueError(msg) from None
        if size > MAX_DRAFT_FILE_BYTES:
            msg = "Each draft file must be at most 24 KiB"
            raise ValueError(msg)


__all__ = ["validate_skill_draft_files"]

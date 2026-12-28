"""Which files a private skill draft may hold; nothing here opens, writes or runs one.

A file of its own, which no published hz has loaded (ADR 0180).
"""

import re
from typing import Final

_MAX_FILES: Final = 16
_MAX_PATH: Final = 160
_MAX_FILE_BYTES: Final = 24 * 1024


def check_draft_files(files: dict[str, str]) -> None:
    """Accept the files of a private skill draft: a SKILL.md, supporting text and scripts, by safe paths and small.

    Raises:
        ValueError: If one is missing, too large, no text, or named by a path that is not safe.
    """
    if not 1 <= len(files) <= _MAX_FILES or not files.get("SKILL.md"):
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
        if path.casefold() in seen or len(path) > _MAX_PATH or "\x00" in content:
            msg = "Draft files contain duplicate or invalid paths or content"
            raise ValueError(msg)
        seen.add(path.casefold())
        try:
            size = len(content.encode("utf-8"))
        except UnicodeError:
            msg = "Draft files must be valid UTF-8 text"
            raise ValueError(msg) from None
        if size > _MAX_FILE_BYTES:
            msg = "Each draft file must be at most 24 KiB"
            raise ValueError(msg)


__all__ = ["check_draft_files"]

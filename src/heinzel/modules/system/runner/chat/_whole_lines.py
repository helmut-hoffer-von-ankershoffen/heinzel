"""The lines of a file that hz only ever appends to, also after it was ended in the middle of one.

A file of its own, which no published hz has loaded (ADR 0180).
"""

from pathlib import Path


def whole_lines(path: Path) -> list[str]:
    """The lines, without those cut off inside a letter; a text may hold other line breaks as they are.

    Raises:
        UnicodeDecodeError: If the file holds other bytes that are no text: it is damaged, and hz says so.
    """
    lines: list[str] = []
    for line in path.read_bytes().split(b"\n"):
        try:
            lines.append(line.decode("utf-8"))
        except UnicodeDecodeError as exc:
            if exc.reason != "unexpected end of data":
                raise
    return lines


__all__ = ["whole_lines"]

"""Blanks that look like the one of the keyboard and are not.

A file of its own, which no published hz has loaded (ADR 0180).
"""

import unicodedata


def blanks_written_out(text: str) -> str:
    """`text` with every blank that is not the one of the keyboard written out, for it looks the same."""
    return "".join(
        f"⟨U+{ord(each):04X}⟩" if each != " " and unicodedata.category(each) == "Zs" else each for each in text
    )

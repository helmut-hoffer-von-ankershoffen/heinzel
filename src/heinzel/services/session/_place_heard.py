"""That a place outside hz answered, for a turn that must know it.

A file of its own, which no published hz has loaded (ADR 0180): `_data_heard` of an older hz, still
in memory after an update, lacks it.
"""


def note_place(rights: object, place: str) -> None:
    """Tell `rights` that a place answered with what may be the person's own; rights that know no places keep all in."""
    if (note := getattr(rights, "note_place", None)) is not None:
        note(place)
    elif (read := getattr(rights, "note_read", None)) is not None:
        read("place")

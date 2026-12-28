"""Telling a turn's rights which mails, entries, issues and documents it was handed (ADR 0194).

A file of its own, which no published hz has loaded (ADR 0180).
"""

import contextlib
from collections.abc import Sequence

from heinzel.spec._looked_at import things_in
from heinzel.spec._private_data import DataKind


def note_things(rights: object, kinds: Sequence[DataKind], result: object, heard: str | None) -> None:
    """Tell `rights` what `result` names; only a run's rights keep it. `heard`: what is left of one that was cut.

    A plugin's answer may have any form: what can't be told of it is left out, and the read itself goes on.
    """
    if kinds and (note := getattr(rights, "note_things", None)) is not None:
        with contextlib.suppress(AttributeError, TypeError, ValueError):
            note(kinds[0], things_in(result, heard))


__all__ = ["note_things"]

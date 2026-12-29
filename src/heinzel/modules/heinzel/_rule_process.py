"""For a rule: what runs on this Mac, and hz's own variables (ADR 0264).

hz has the word for it, and can't look at it yet.

A file of its own, which no published hz has loaded (ADR 0180).
"""

from heinzel.modules.heinzel._rule_sources import NotYet


class VariableSource(NotYet):
    """Said to be not there yet."""


class ProgramSource(NotYet):
    """Said to be not there yet."""


__all__ = ["ProgramSource", "VariableSource"]

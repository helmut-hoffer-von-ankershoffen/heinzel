"""Presence: that a person used hz on a day, on this machine (ADR 0081).

Heads note it when they run an operation for someone; the module that keeps the state streams (`system.state` in
the core) turns it into one line per local day, which its daemon job pushes to the person's own state repository.
The kernel holds only the base class, so heads can ask for it by type without knowing that module.

This is the published path: `Presence` lives in `heinzel.spec._session_contracts` and keeps this module as its
`__module__`.
"""

from heinzel.spec._session_contracts import Presence

__all__ = ["Presence"]

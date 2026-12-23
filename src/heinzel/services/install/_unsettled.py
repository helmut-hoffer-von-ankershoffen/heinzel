"""An installation that did not hold still while it was read."""

from heinzel.spec._errors import HeinzelError

UNPROVEN = "update-unproven.json"
"""The note in the state folder of an update that runs but could not be compared yet."""


class UnsettledError(HeinzelError):
    """Something wrote into the installation while it was compared: nothing is known to be wrong with it.

    A failed check of versions or sources is another matter, and never this one.
    """

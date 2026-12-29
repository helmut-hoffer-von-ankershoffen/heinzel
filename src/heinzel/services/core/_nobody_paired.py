"""Whether no device at all is paired, for what a Heinzel says of the person's devices.

A file of its own, which no published hz has loaded (ADR 0180): it takes from `_paired_devices` only the names that an
hz that is just being updated holds of it.
"""

import json
from pathlib import Path

from heinzel.services.core._paired_devices import FILENAME, FOLDER, DevicesUnavailableError, paired_in


def nobody_paired(state_dir: Path) -> bool:
    """Whether the store under `state_dir` surely names no device that is paired now; False when it can't be read."""
    still = paired_in(state_dir)
    try:
        still("", None)  # the store's own rule says first whether it can be read and is whole
        return not any(still(each["id"], None) for each in json.loads((state_dir / FOLDER / FILENAME).read_bytes()))
    except FileNotFoundError:
        return True
    except (DevicesUnavailableError, OSError, ValueError):
        return False


__all__ = ["nobody_paired"]

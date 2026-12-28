"""Whether hz is installed from where its releases come, or is pinned: a pinned hz never moves by itself."""

from pathlib import Path

from heinzel.services.install import _chosen_wheel
from heinzel.services.install._receipt_pins import CorePin


def follows_releases(state: Path | None, pin: CorePin | None, channel: str) -> bool:
    """Whether hz follows `channel` from a release tag, the package index or a release wheel that hz itself chose."""
    return pin is not None and (
        _chosen_wheel.follows(state, pin, channel)
        or (pin.kind == "release" and pin.git is not None)
        or (pin.kind in {"index", "default"} and pin.git is None and not (pin.ref or "").startswith("=="))
    )


__all__ = ["follows_releases"]

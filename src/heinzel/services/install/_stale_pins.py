"""Exact pins an earlier change left in the uv receipt, which a change of those plugins replaces (bead n3qo4).

An earlier change can leave `name==old` among the receipt's constraints. Adding or updating that plugin then can't
resolve, and an update read uv's refusal as "it does not allow the new hz". `replacing_pins` leaves those pins out of
one install (`Installation.releasing`), so uv records the receipt without them once it succeeds; a failure restores
the whole old policy.
"""

import contextlib
import json
import tomllib
from collections.abc import Collection, Generator
from typing import TYPE_CHECKING, cast

from packaging.utils import canonicalize_name

from heinzel.spec._errors import HeinzelError

if TYPE_CHECKING:
    from heinzel.services.install._installation import Installation


@contextlib.contextmanager
def replacing_pins(installation: "Installation", names: Collection[str], kept: Collection[str] = ()) -> Generator[None]:
    """Install without the receipt's exact pins (`name==old`) of `names`: what a person or an update moves.

    Every other constraint stays, a range such as `name<2` too, and so do the pins of `kept`.

    Yields:
        While the installation's constraint policy leaves those pins out.

    Raises:
        HeinzelError: If the receipt's constraints can't be read.
    """
    wanted = {canonicalize_name(name) for name in names} - {canonicalize_name(name) for name in kept}
    pins: list[str] = []
    if wanted and installation.is_tool:
        try:
            entries: object = tomllib.loads(installation.receipt().decode())["tool"].get("constraints", [])
        except (ValueError, KeyError, AttributeError) as exc:
            msg = "The uv receipt's constraints can't be read; nothing was changed."
            raise HeinzelError(msg) from exc
        listed = cast("list[object]", entries) if isinstance(entries, list) else []
        pins = [
            json.dumps(entry, sort_keys=True, separators=(",", ":")) for entry in listed if exact_pin(entry, wanted)
        ]
    if not pins:
        yield
        return
    with installation.releasing({"constraints": pins}):
        yield


def exact_pin(entry: object, names: Collection[str]) -> bool:
    """Whether a receipt constraint entry is exactly `name==version` for one of `names`, and nothing else."""
    if not isinstance(entry, dict):
        return False
    fields = cast("dict[str, object]", entry)
    name, specifier = fields.get("name"), fields.get("specifier")
    if set(fields) != {"name", "specifier"} or not isinstance(name, str) or not isinstance(specifier, str):
        return False
    exact = specifier.startswith("==") and not specifier.startswith("===")
    return exact and "," not in specifier and "*" not in specifier and canonicalize_name(name) in names

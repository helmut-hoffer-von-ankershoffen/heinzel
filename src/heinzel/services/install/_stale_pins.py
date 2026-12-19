"""Exact pins an earlier change left in the uv receipt, which a change of those plugins replaces (bead n3qo4).

An earlier change can leave `name==old` among the receipt's constraints. Adding or updating that plugin then can't
resolve, and an update read uv's refusal as "it does not allow the new hz". `replacing_pins` leaves those pins out of
one install (`Installation.releasing`), so uv records the receipt without them once it succeeds; a failure restores
the whole old policy.
"""

import contextlib
import json
import tomllib
from collections.abc import Collection, Generator, Mapping
from typing import TYPE_CHECKING, cast

from packaging.utils import canonicalize_name
from packaging.version import InvalidVersion, Version

from heinzel.spec._errors import HeinzelError

if TYPE_CHECKING:
    from heinzel.services.install._installation import Installation


@contextlib.contextmanager
def replacing_pins(installation: "Installation", names: Collection[str], kept: Collection[str] = ()) -> Generator[None]:
    """Install without the receipt's exact pins of `names` at their installed version: what a person or an update moves.

    Only `name==installed` goes: the pin an earlier change left of what is there now. Every other constraint stays: a
    range such as `name<2`, a hold at another version (`name==older`, which a person set), and the pins of `kept`.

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
        hinted: dict[str, str] = dict.fromkeys(wanted, "")
        pinned = [cast("dict[str, object]", e) for e in listed if exact_pin(e, hinted, any_version=True)]
        named = {canonicalize_name(str(entry["name"])) for entry in pinned}
        installed = installation.installed_versions(sorted(named)) if named else {}
        pins = [
            json.dumps(entry, sort_keys=True, separators=(",", ":")) for entry in listed if exact_pin(entry, installed)
        ]
    if not pins:
        yield
        return
    with installation.releasing({"constraints": pins}):
        yield


def exact_pin(entry: object, installed: Mapping[str, str], *, any_version: bool = False) -> bool:
    """Whether a receipt constraint entry is exactly `name==version` of a plugin at its `installed` version, no more."""
    if not isinstance(entry, dict):
        return False
    fields = cast("dict[str, object]", entry)
    name, specifier = fields.get("name"), fields.get("specifier")
    if set(fields) != {"name", "specifier"} or not isinstance(name, str) or not isinstance(specifier, str):
        return False
    exact = specifier.startswith("==") and not specifier.startswith("===")
    if not exact or "," in specifier or "*" in specifier or canonicalize_name(name) not in installed:
        return False
    if any_version:  # only which plugins have such a pin: their installed versions are read next
        return True
    try:
        return Version(specifier[2:].strip()) == Version(installed[canonicalize_name(name)])
    except InvalidVersion:
        return False

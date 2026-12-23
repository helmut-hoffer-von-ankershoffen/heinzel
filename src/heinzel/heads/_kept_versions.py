"""What a reinstall keeps: hz's own updates move the core or a plugin past the versions a standard app names.

A profile is frozen with its release, so the current one is behind any installation that updated itself since. The
reinstall never lowers a version: a newer package stays exactly as it is, but only in a tool that still matches the
state hz verified and recorded. Any other newer package refuses, with its reason and what to do.
"""

import hashlib
import json
import os
import re
import tempfile
from collections.abc import Callable, Generator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field
from importlib.metadata import distributions
from pathlib import Path

from packaging.utils import canonicalize_name

from heinzel import HeinzelError
from heinzel.kernel import CorePin, Installation

CORE = "heinzel"


@dataclass(frozen=True, slots=True)
class Kept:
    """The packages one reinstall leaves in place, as uv is asked for them; empty when none is newer."""

    requirements: Mapping[str, str] = field(default_factory=dict[str, str])
    versions: Mapping[str, str] = field(default_factory=dict[str, str])
    records: Mapping[str, str] = field(default_factory=dict[str, str])
    receipt: bytes = b""

    @contextmanager
    def command(
        self, command: list[str], wheels: Mapping[str, Path], digests: Mapping[str, str]
    ) -> Generator[list[str]]:
        """The installer's `uv tool install` command, changed to leave the kept packages installed.

        Yields:
            The command: a full reinstall when nothing is kept, else a reinstall of the profile's `wheels` only.
        """
        if not self.requirements:
            yield [*command[:3], "--reinstall", *command[3:]]
            return
        position = command.index("--override") + 1
        selected = [*command[:3], self.requirements.get(CORE, command[3])]
        for name in wheels:
            selected += ["--reinstall-package", name]
        for option, value in zip(command[position + 1 :: 2], command[position + 2 :: 2], strict=True):
            selected += [option, self.requirements.get(value, value)]
        if not wheels:
            yield selected
            return
        # The installer's own file names every wheel of the profile, also those that stay behind here.
        fd, name = tempfile.mkstemp(prefix=".verified-overrides-", dir=Path(command[position]).parent)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as stream:
                stream.writelines(f"{key} @ {path.as_uri()}#sha256={digests[key]}\n" for key, path in wheels.items())
            yield [*selected, "--override", name]
        finally:
            Path(name).unlink()

    def missing_commit(self, failure: str) -> str | None:
        """Which kept package's installed commit uv could not fetch, from uv's own words; None for another failure."""
        for name, requirement in sorted(self.requirements.items()):
            commit = re.search(r"@([a-f0-9]{40,64})(?=#|$)", requirement)
            if commit is not None and f"failed to fetch commit `{commit[1]}`" in " ".join(failure.split()):
                return f"{name} is installed from commit {commit[1][:12]}, which uv could not fetch"
        return None

    def verify(self, prefix: Path) -> None:
        """Require every kept package to be the one that was there before.

        Raises:
            HeinzelError: If uv replaced one.
        """
        # A package without a record from before would equal one that is gone.
        unknown = {str(canonicalize_name(name)) for name in self.versions} - set(self.records)
        if self.requirements and (unknown or _records(prefix, self.versions) != dict(self.records)):
            msg = f"uv changed a package that was to stay as it is ({', '.join(sorted(self.versions))})."
            raise HeinzelError(msg)

    def restore(self, installation: Installation, generation: str) -> str:
        """Let the receipt follow the kept packages' versions as before, without the pins of this run."""
        if not self.requirements:
            return generation
        return installation.restore_receipt_requirements(
            expected=generation, original=self.receipt, names=sorted(self.requirements)
        )


def _records(prefix: Path, versions: Mapping[str, str]) -> dict[str, str]:
    """One digest per named package over its version, its source record and the hashes of its files."""
    found: dict[str, str] = {}
    for distribution in distributions(path=[str(path) for path in prefix.glob("lib/python*/site-packages")]):
        name = canonicalize_name(distribution.metadata["Name"])
        if name in versions:
            parts = (distribution.version, *(distribution.read_text(file) for file in ("direct_url.json", "RECORD")))
            found[name] = hashlib.sha256(repr((found.get(name), parts)).encode()).hexdigest()
    return found


def _commit(prefix: Path, pin: CorePin) -> str | None:
    """The commit `pin`'s package was installed from, as its own source record says; None if that names none."""
    wanted = canonicalize_name(pin.name.partition("[")[0])
    for distribution in distributions(path=[str(path) for path in prefix.glob("lib/python*/site-packages")]):
        if canonicalize_name(distribution.metadata["Name"]) != wanted:
            continue
        try:
            commit = json.loads(distribution.read_text("direct_url.json") or "{}")["vcs_info"]["commit_id"]
        except (ValueError, KeyError, TypeError):
            return None
        return commit if isinstance(commit, str) and re.fullmatch(r"[a-f0-9]{40,64}", commit) else None
    return None


def _pinned(installation: Installation, pin: CorePin, version: str) -> str | None:
    """The requirement that is satisfied by exactly the installed package; None for a source that can move."""
    if pin.kind == "index":
        # A wheel an earlier standard app installed is bound by its digest; anything else came from the index.
        wheels = installation.preserved_tool_wheel_constraints([pin.requirement])
        return wheels[0] if wheels else f"{pin.name}=={version}"
    if pin.git is not None:
        # Tags and branches can move, and uv asks for them again: only the installed commit names what is there.
        commit = _commit(installation.prefix, pin)
        return pin.at(commit) if commit is not None else None
    fixed = pin.kind == "url" or (pin.kind == "local" and (pin.ref or "").endswith(".whl"))
    return pin.requirement if fixed else None


def keep(
    installation: Installation, newer: Mapping[str, str], profile: Mapping[str, str], route: Callable[[], str]
) -> Kept:
    """Hold each `newer` installed package (name to version) that `profile` would lower.

    `route` says how to get to the profile's versions instead; it is asked only for a refusal.

    Raises:
        HeinzelError: If one can't be kept: the tool is unverified, or the package's source is not a fixed one.
    """
    if not newer:
        return Kept()
    named = ", ".join(f"{name} {version} to {profile[name]}" for name, version in sorted(newer.items()))
    refusal = f"The selected app profile would downgrade {named}."
    if not installation.startup_state_matches():
        msg = (
            f"{refusal} hz keeps newer versions only in an installation it can verify, and this one no longer matches "
            f"its verified record. To install the profile's versions instead: {route()}"
        )
        raise HeinzelError(msg)
    core = installation.core_pin()
    pins = {
        canonicalize_name(pin.name.partition("[")[0]): pin
        for pin in [*([core] if core else []), *installation.plugin_pins()]
    }
    requirements: dict[str, str] = {}
    for name, version in newer.items():
        pin = pins.get(canonicalize_name(name))
        requirement = _pinned(installation, pin, version) if pin is not None else None
        if requirement is None:
            source = f"it follows {pin.requirement}" if pin is not None else "the uv receipt does not name it"
            msg = (
                f"{refusal} hz can't keep {name} as it is: {source}. Update it with `hz system update` instead of "
                f"reinstalling, or, to install the profile's versions: {route()}"
            )
            raise HeinzelError(msg)
        requirements[name] = requirement
    return Kept(requirements, dict(newer), _records(installation.prefix, newer), installation.receipt())

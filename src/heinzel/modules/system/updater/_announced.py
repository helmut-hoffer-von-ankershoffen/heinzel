"""What an automatic update needs around `uv tool install` (ADR 0116): a copy to go back to.

The copy is of the whole uv tool environment, taken before anything is installed, on the same file system. Putting it
back moves each entry of the copy into the tool folder. If uv recreated that directory, the old startup record no
longer matches its identity. For a previously verified installation, the content fingerprint captured before the
update proves the put-back restored its files, and continuity can be recorded for the new directory (ADR 0108).
"""

__lazy_modules__ = [
    "heinzel.modules.system.updater._room",
]

import contextlib
import importlib.metadata
import json
import os
import re
import shutil
import stat
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import cast

from packaging.requirements import InvalidRequirement, Requirement
from packaging.version import Version

from heinzel.kernel import HeinzelError, Installation, private_directory, private_read, private_write
from heinzel.kernel._install_source import PLUGIN_CHANGE, source_record
from heinzel.modules.system.updater._room import NoCopyError, OtherDiskError, copy_failed, room_for
from heinzel.services.install import _replaced_files
from heinzel.services.install._bytecode import CACHE, clear_bytecode_only, copy_installed, is_bytecode

MOVED_ASIDE = ".everything-the-update-left-is-here"
"""Written once every entry the update left is aside: from then on, only the copy moves."""
KEPT = frozenset({".heinzel-startup-state", ".heinzel-startup-pending"})
"""Continuity evidence in the tool folder (ADR 0108): never copied, moved or put back."""


def installed_commit(prefix: Path) -> str | None:
    """The commit hz is installed from in the tool folder, as its `direct_url.json` says; None for an index or a wheel.

    Read from the metadata on disk; nothing installed runs.
    """
    paths = [str(path) for path in prefix.glob("lib/python*/site-packages")]
    for distribution in importlib.metadata.distributions(path=paths, name="heinzel"):
        try:
            text = distribution.read_text("direct_url.json")
            data: object = json.loads(text) if text else None
        except (OSError, ValueError):
            return None
        vcs: object = cast("dict[str, object]", data).get("vcs_info") if isinstance(data, dict) else None
        commit: object = cast("dict[str, object]", vcs).get("commit_id") if isinstance(vcs, dict) else None
        return commit if isinstance(commit, str) else None
    return None


def environment_versions(prefix: Path) -> dict[str, str]:
    """Every distribution installed in the tool folder with its version, by canonical name, from metadata on disk.

    What automatic updates hold where it is: everything but the announced versions (ADR 0116).
    """
    paths = [str(path) for path in prefix.glob("lib/python*/site-packages")]
    found: dict[str, str] = {}
    for distribution in importlib.metadata.distributions(path=paths):
        name = distribution.metadata["Name"]
        if name:
            found[re.sub(r"[-_.]+", "-", name).lower()] = distribution.version
    return dict(sorted(found.items()))


CORE_REQUIREMENT = re.compile(r"\s*heinzel(?![\w.-]*\w)", re.IGNORECASE)
"""A requirement line about hz itself, not about a plugin such as `heinzel-slack`, also one that can't be parsed."""


def installed_distribution(prefix: Path, name: str) -> importlib.metadata.Distribution | None:
    """The plugin `name` as installed in the tool folder, from metadata on disk."""
    paths = [str(path) for path in prefix.glob("lib/python*/site-packages")]
    for distribution in importlib.metadata.distributions(path=paths):
        if re.sub(r"[-_.]+", "-", distribution.metadata["Name"] or "").lower() == name:
            return distribution
    return None


def installed_identity(prefix: Path, name: str) -> tuple[str, str, str] | None:
    """What a plugin is, as installed: its version, its files' hashes (`RECORD`) and its source (`direct_url.json`).

    Equal before and after an update means not one of its files changed.
    """
    distribution = installed_distribution(prefix, name)
    if distribution is None:
        return None
    return (
        distribution.version,
        distribution.read_text("RECORD") or "",
        distribution.read_text("direct_url.json") or "",
    )


def plugin_commit(prefix: Path, name: str) -> str | None:
    """The commit a plugin from git is installed from, as its `direct_url.json` says; None if it doesn't say."""
    distribution = installed_distribution(prefix, name)
    text = source_record(distribution) if distribution is not None else None
    try:
        data: object = json.loads(text) if text else None
    except ValueError:
        return None
    vcs: object = cast("dict[str, object]", data).get("vcs_info") if isinstance(data, dict) else None
    commit: object = cast("dict[str, object]", vcs).get("commit_id") if isinstance(vcs, dict) else None
    return commit if isinstance(commit, str) else None


def plugin_requires(prefix: Path, name: str) -> list[str]:
    """What the installed plugin `name` requires (`Requires-Dist`), read from its metadata; nothing installed runs."""
    distribution = installed_distribution(prefix, name)
    return list(distribution.requires or []) if distribution is not None else []


def allows_core(prefix: Path, name: str, version: str) -> bool:
    """Whether the installed plugin `name` declares it works with hz `version` (its `Requires-Dist: heinzel...`)."""
    distribution = installed_distribution(prefix, name)
    for line in (distribution.requires or []) if distribution is not None else []:
        try:
            requirement = Requirement(line)
        except InvalidRequirement:
            if CORE_REQUIREMENT.match(line):
                return False  # it says something about hz that nobody can read
            continue
        if requirement.name.lower() == "heinzel" and requirement.marker is None:
            return requirement.specifier.contains(version, prereleases=True)
    return True


@dataclass(frozen=True)
class Announcement:
    """What automatic updates announced and may install (ADR 0116): exact versions, and how old what resolves may be."""

    core: str | None
    """The announced hz version; None to keep the running one."""
    plugins: Mapping[str, str]
    """Announced plugins, by canonical name, mapped to their version: from PyPI, or tagged on GitHub (ADR 0137)."""
    commit: str | None = None
    """The commit hz's release tag named when it was announced."""
    digest: str | None = None
    """On Dev and Beta: the sha256 of the announced hz release's wheel, which hz checks itself (ADR 0114)."""
    plugin_commits: Mapping[str, str] = field(default_factory=dict[str, str])
    """For announced plugins pinned to a GitHub commit: the commit their release tag named when it was announced."""
    exclude_newer: datetime | None = None
    """Nothing uploaded after this resolves, unless pinned: the plugins' minimum age, for every package."""
    exclude_newer_core: datetime | None = None
    """The same for hz itself: hz's minimum age."""
    exclude_newer_plugins: Mapping[str, datetime] = field(default_factory=dict[str, datetime])
    """The same for these announced plugins, each held at its exact version: on Dev, a first-party release may be
    minutes old (ADR 0137, amended 18 Dec). What they need still resolves within `exclude_newer`."""


@dataclass(frozen=True)
class ToolSnapshot:
    """The tool folder `prefix` as it was, copied to `copy`; `aside` takes what an update left while it is put back."""

    prefix: Path
    copy: Path
    aside: Path

    @property
    def _proof(self) -> Path:
        return self.copy.parent / ".rollback" / "continuity"

    @property
    def _expected(self) -> Path:
        return self._proof.with_name("expected")

    @property
    def _partial(self) -> Path:
        return self.copy.with_suffix(".partial")

    @property
    def _retired(self) -> Path:
        return self.copy.with_suffix(".retired")

    @classmethod
    def take(
        cls,
        prefix: Path,
        folder: Path,
        *,
        content: str | None = None,
        plugin_change: bool = False,
        expected: str | None = None,
    ) -> "ToolSnapshot":
        """Copy the tool folder into `folder`, which must be on its file system so putting it back is a rename.

        `content` is supplied only after the existing continuity record has been verified. `plugin_change` marks the
        copy of a keep, skip or undo (`PLUGIN_CHANGE`), written before anything is copied. `expected` is the hz the
        change installs: another one found beside the copy is somebody else's (`_left_copy`).

        Raises:
            NoCopyError: If the disk has too little space, the copy fails or a change of plugins has its folder on
                another disk; nothing may be installed then, and nothing of a copy is left.
            OtherDiskError: If `folder` is on another file system.
            HeinzelError: If the tool holds what can't be copied, or an earlier copy can't be put back.
            OSError: If the folder for the copy can't be made.
        """
        folder = folder.parent.resolve() / folder.name
        snapshot = cls(prefix, folder / "before-update", folder / "after-update")
        snapshot.recover()  # a copy left by a process that died during its update is the truth: put it back first
        snapshot._clean_discarded()
        private_directory(folder)  # owner-only, tightening a legacy 0755 folder
        sync_directory(folder.parent)
        if folder.stat().st_dev != prefix.stat().st_dev:
            if not plugin_change:
                raise OtherDiskError
            msg = (
                "The state folder is on another disk than hz, so a change couldn't be put back; nothing installed. "
                "Put hz's state folder (HZ_STATE_DIR) on the same disk, or remove the plugin that can't be read: "
                "hz system plugin remove NAME."
            )
            raise NoCopyError(msg)
        needed = room_for(prefix, KEPT)
        if plugin_change:
            private_write(folder / PLUGIN_CHANGE, "unrecorded\n" if content is None else "recorded\n")
            sync_directory(folder)
        else:
            (folder / PLUGIN_CHANGE).unlink(missing_ok=True)
        try:
            snapshot._fill(content, expected)
        except OSError as exc:
            snapshot._forget_partial()
            copy_failed(exc, needed)
        except BaseException:
            snapshot._forget_partial()
            raise
        return snapshot

    def _fill(self, content: str | None, expected: str | None) -> None:
        """Copy the tool folder, note what is known about the change, and only then let it count as a copy."""
        partial = self._partial
        partial.mkdir(mode=0o700)
        for source in sorted(self.prefix.iterdir()):
            if source.name in KEPT:
                continue
            target = partial / source.name
            if source.is_dir() and not source.is_symlink():
                copy_installed(source, target)
            else:
                shutil.copy2(source, target, follow_symlinks=False)
        sync_tree(partial)
        for note, text in ((self._proof, content and f"{content}\n{self.prefix}"), (self._expected, expected)):
            if text is not None:
                private_write(note, text)
                sync_directory(note.parent)
        partial.rename(self.copy)  # only a complete copy is ever put back
        sync_directory(self.copy.parent)

    def _forget_partial(self) -> None:
        """Delete half a copy and what was noted for it: nothing was changed, and the space is needed."""
        for left in (self._partial, self._proof.parent):
            shutil.rmtree(left, ignore_errors=True)

    def restore(self, *, discard: bool = True) -> None:
        """Put the copy back into the tool folder, entry by entry, each an atomic rename; the folder itself stays.

        First everything the update left goes aside, then a marker says so, then the copy moves in.

        Raises:
            HeinzelError: If the copy must be verified before its gate can be removed.
            OSError: If an entry can't be moved; `recover` finishes the put-back from what is left.
        """
        self.recover(discard=discard)

    def recover(self, *, discard: bool = True) -> None:
        """Put the copy back if one is left; the copy is the truth, and nothing happens without one.

        A copy is left after a put-back that stopped half way, or by a process that died between taking the copy and
        the end of its update, untrialed new version and all.

        Only the process that holds the update (the apply lock, or none running) may call it.

        Raises:
            HeinzelError: If the copy must be verified before its gate can be removed.
            OSError: If an entry can't be moved.
        """
        if not self.copy.is_dir():
            return
        if discard and os.path.lexists(self._proof):
            msg = "An unfinished automatic update needs verified recovery."
            raise HeinzelError(msg)
        _replaced_files.load_before_change(self.prefix)  # another hz comes back beneath this process
        self.aside.mkdir(mode=0o700, exist_ok=True)
        sync_directory(self.aside.parent)
        moved_in = self.aside / MOVED_ASIDE
        if not moved_in.exists():
            if os.path.lexists(self.prefix / MOVED_ASIDE):
                msg = "The installed tool contains the reserved automatic update phase name."
                raise HeinzelError(msg)
            self.prefix.mkdir(exist_ok=True)  # uv deletes the whole folder when it can't finish a new environment
            for entry in sorted(self.prefix.iterdir()):
                if entry.name not in KEPT:
                    entry.rename(self.aside / entry.name)
            sync_directory(self.aside)
            sync_directory(self.prefix)
            moved_in.touch(exist_ok=False)
        _sync_file(moved_in)
        sync_directory(self.aside)
        for entry in sorted(self.copy.iterdir()):
            clear_bytecode_only(self.prefix / entry.name)  # made again by a process that was compiling just then
            entry.rename(self.prefix / entry.name)
        sync_directory(self.prefix)
        sync_directory(self.prefix.parent)
        sync_directory(self.copy)
        if discard:
            self.discard()

    @classmethod
    def recover_interrupted(cls, installation: Installation, folder: Path) -> bool:
        """Restore a dead updater's copy and verify continuity before removing its durable gate.

        Raises:
            HeinzelError: If restored files cannot be independently verified against pre-update evidence.
            OSError: If recovery cannot finish safely; the copy's gate remains in place.
        """
        folder = folder.parent.resolve() / folder.name
        copy = folder / "before-update"
        if not folder.is_dir():
            return False
        installation = installation.for_interrupted_update()
        snapshot = cls(installation.prefix, copy, folder / "after-update")
        change = _read_change(folder)
        unrecorded = change == "unrecorded"
        if not os.path.lexists(copy):
            snapshot._clean_leftovers(installation, unrecorded=unrecorded)
            return False
        if (
            snapshot.prefix.resolve(strict=True) != snapshot.prefix
            or copy.is_symlink()
            or not copy.is_dir()
            or snapshot.aside.is_symlink()
        ):
            msg = "The automatic update snapshot is unsafe; explicit recovery is required."
            raise HeinzelError(msg)
        content = snapshot.recovery_content()
        if change is not None and snapshot._settle_without_record(folder, restore=content is None and unrecorded):
            return True
        if content is None and not installation.is_tool:
            return False  # an old snapshot cannot identify a tool with an absent uv receipt
        snapshot.restore(discard=False)
        # Each continuity check reads the whole tool twice: right after the put-back its files are too new to reuse an
        # earlier read. So the generation and the content come from the same reads, and a match found here is not
        # asked for again; only a record written here is verified once more.
        matched = False
        if content is not None:
            generation, restored = installation.startup_and_content_fingerprints()
            if restored != content:
                msg = "The restored installation does not match its pre-update copy; explicit recovery is required."
                raise HeinzelError(msg)
            matched = installation.repaired_startup_state_matches()
            if not matched:
                installation.record_startup_state(expected=generation)
        if not matched and not installation.repaired_startup_state_matches():
            msg = "The restored installation has no matching continuity record; explicit recovery is required."
            raise HeinzelError(msg)
        snapshot.discard()
        return True

    def _clean_leftovers(self, installation: Installation, *, unrecorded: bool) -> None:
        """Remove what is left without a complete copy: nothing was changed from a partial one."""
        if self._retired.is_dir() or (self._partial.is_dir() and (unrecorded or installation.startup_state_matches())):
            self._clean_discarded()

    def _settle_without_record(self, folder: Path, *, restore: bool) -> bool:
        """Finish a change of plugins whose recovery asks for no startup record; False if this isn't one.

        Either someone installed a newer hz since, which stays while the old copy goes, or there was no matching
        record before (`restore`), so none can be asked for after putting the copy back.

        Raises:
            HeinzelError: If the copy can't be put back.
            OSError: If an entry can't be moved.
        """
        if self._superseded():
            private_write(folder / PLUGIN_CHANGE, "unrecorded\n")
        elif restore:
            self.restore(discard=False)
        else:
            return False
        self.discard()
        return True

    def _superseded(self) -> bool:
        """Whether the tool folder holds a newer hz than the copy: a change of plugins never moves hz."""
        if self.aside.exists():
            return False  # a put-back is under way
        try:
            now = Version(environment_versions(self.prefix)["heinzel"])
            return now > Version(environment_versions(self.copy)["heinzel"])
        except (OSError, ValueError, KeyError, HeinzelError):
            return False

    def recovery_content(self) -> str | None:
        """Read the owned pre-update fingerprint for this exact prefix.

        Raises:
            HeinzelError: If the existing recovery evidence is invalid.
        """
        try:
            proof = private_read(self._proof)
        except FileNotFoundError:
            return None
        content, _, recorded_prefix = proof.partition("\n")
        if not re.fullmatch(r"[0-9a-f]{64}", content) or recorded_prefix != str(self.prefix):
            msg = "Automatic update recovery evidence is invalid; explicit recovery is required."
            raise HeinzelError(msg)
        return content

    def expected(self) -> str | None:
        """The hz the change was installing; None when the copy doesn't say, as those of older versions."""
        try:
            return private_read(self._expected).strip() or None
        except (OSError, HeinzelError):
            return None

    def discard(self) -> None:
        """Delete the copy and what an update left."""
        # Disarm rollback atomically. A process killed while deleting an obsolete copy must not leave a partial
        # before-update that the next process mistakes for a complete rollback.
        self.copy.rename(self._retired)
        sync_directory(self.copy.parent)
        self._clean_discarded()

    def _clean_discarded(self) -> None:
        for folder in (self.aside, self._proof.parent, self._partial):
            with contextlib.suppress(FileNotFoundError):
                shutil.rmtree(folder)
        if self._retired.is_dir():
            sync_directory(self.copy.parent)
            shutil.rmtree(self._retired)
            sync_directory(self.copy.parent)


def _read_change(folder: Path) -> str | None:
    try:
        return (folder / PLUGIN_CHANGE).read_text(encoding="utf-8").strip()
    except (OSError, UnicodeError):
        return None


def sync_directory(path: Path) -> None:
    descriptor = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def _sync_file(path: Path) -> None:
    descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        if not stat.S_ISREG(os.fstat(descriptor).st_mode):
            msg = "The automatic update snapshot contains an unsafe file."
            raise HeinzelError(msg)
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def _raise_walk_error(error: OSError) -> None:
    """Compiled code may go at any moment, a whole `__pycache__` too; everything else has to be there."""
    if not isinstance(error, FileNotFoundError) or Path(str(error.filename)).name != CACHE:
        raise error


def sync_tree(root: Path) -> None:
    """Make the staged bytes and directory entries durable before publishing the copy.

    Raises:
        HeinzelError: The staged copy contains an unsupported file type.
        OSError: The staged copy cannot be inspected or synchronized.
    """
    for directory, _, files in os.walk(root, topdown=False, onerror=_raise_walk_error):
        for name in files:
            path = Path(directory, name)
            if is_bytecode(directory, name):  # Python makes it again; it may be gone or replaced by now
                continue
            if not stat.S_ISLNK(path.lstat().st_mode):
                _sync_file(path)
        try:
            sync_directory(Path(directory))
        except FileNotFoundError as gone:
            _raise_walk_error(gone)


def trial_start(version: str) -> bool:
    """Whether the installed hz starts, for an older hz that still asks here while it finishes its own update.

    A plain yes or no: it doesn't know `TrialStart`, and would take any answer that isn't empty for a yes.
    """
    from heinzel.modules.system.updater import _trial  # noqa: PLC0415 - today's hz asks there itself

    return _trial.trial_start(version).outcome == "started"


def cutoffs(items: list[str], plugins: list[str]) -> dict[str, datetime]:
    """The upload cutoffs of `name@time` items (RFC 3339), for the announced `plugins` (`name==version`) only.

    Each time is rounded up to the next full second: uv compares upload times by the second, and a cutoff rounded
    down would exclude the genuine file. An item that isn't a time or names no announced plugin is dropped: that
    plugin then has the minimum age's cutoff, and a release younger than it fails to resolve (closed).
    """
    announced = {item.split("==", 1)[0] for item in plugins}
    found: dict[str, datetime] = {}
    for item in items:
        name, _, text = item.partition("@")
        if name not in announced:
            continue
        try:
            moment = datetime.fromisoformat(text)
        except ValueError:
            continue
        if moment.tzinfo is None:
            continue
        found[name] = moment.replace(microsecond=0) + (timedelta(seconds=1) if moment.microsecond else timedelta())
    return found

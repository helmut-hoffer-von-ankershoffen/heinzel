"""What an automatic update needs around `uv tool install` (ADR 0116): a copy to go back to, and a trial start.

The copy is of the whole uv tool environment, taken before anything is installed, on the same file system. Putting it
back moves each entry of the copy into the tool folder. If uv recreated that directory, the old startup record no
longer matches its identity. For a previously verified installation, the content fingerprint captured before the
update proves the put-back restored its files, and continuity can be recorded for the new directory (ADR 0108).

The trial start runs the newly installed `hz ui serve` on throwaway folders before anything restarts into it.
"""

import contextlib
import importlib.metadata
import json
import os
import re
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import threading
import urllib.parse
import urllib.request
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import cast

from packaging.requirements import InvalidRequirement, Requirement
from packaging.version import Version

from heinzel._adapter_system import SYSTEM_RUNNER
from heinzel.kernel import HeinzelError, Installation, private_directory, private_read, private_write, user_config_dir
from heinzel.kernel._install_source import PLUGIN_CHANGE, source_record
from heinzel.ports import ProcessRunner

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
    """On the edge channel: the sha256 of the announced hz release's wheel, which hz checks itself (ADR 0114)."""
    plugin_commits: Mapping[str, str] = field(default_factory=dict[str, str])
    """For announced plugins pinned to a GitHub commit: the commit their release tag named when it was announced."""
    exclude_newer: datetime | None = None
    """Nothing uploaded after this resolves, unless pinned: the plugins' minimum age, for every package."""
    exclude_newer_core: datetime | None = None
    """The same for hz itself: hz's minimum age."""
    exclude_newer_plugins: Mapping[str, datetime] = field(default_factory=dict[str, datetime])
    """The same for these announced plugins, each held at its exact version: on edge, a first-party release may be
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
    def _partial(self) -> Path:
        return self.copy.with_suffix(".partial")

    @property
    def _retired(self) -> Path:
        return self.copy.with_suffix(".retired")

    @classmethod
    def take(
        cls, prefix: Path, folder: Path, *, content: str | None = None, plugin_change: bool = False
    ) -> "ToolSnapshot":
        """Copy the tool folder into `folder`, which must be on its file system so putting it back is a rename.

        `content` is supplied only after the existing continuity record has been verified. `plugin_change` marks the
        copy of a keep, skip or undo (`PLUGIN_CHANGE`), written before anything is copied.

        Raises:
            HeinzelError: If `folder` is on another file system; nothing may be installed then.
            OSError: If it can't be copied, for example for lack of space; nothing may be installed then.
        """
        folder = folder.parent.resolve() / folder.name
        snapshot = cls(prefix, folder / "before-update", folder / "after-update")
        snapshot.recover()  # a copy left by a process that died during its update is the truth: put it back first
        snapshot._clean_discarded()
        partial = snapshot._partial
        private_directory(folder)  # owner-only, tightening a legacy 0755 folder
        sync_directory(folder.parent)
        if folder.stat().st_dev != prefix.stat().st_dev:
            msg = (
                "The state folder is on another disk than hz, so a change couldn't be put back; nothing installed. "
                "Put hz's state folder (HZ_STATE_DIR) on the same disk, or remove the plugin that can't be read: "
                "hz system plugin remove NAME."
            )
            raise HeinzelError(msg)
        if plugin_change:
            private_write(folder / PLUGIN_CHANGE, "unrecorded\n" if content is None else "recorded\n")
            sync_directory(folder)
        else:
            (folder / PLUGIN_CHANGE).unlink(missing_ok=True)
        partial.mkdir(mode=0o700)
        for source in sorted(prefix.iterdir()):
            if source.name in KEPT:
                continue
            target = partial / source.name
            if source.is_dir() and not source.is_symlink():
                shutil.copytree(source, target, symlinks=True)
            else:
                shutil.copy2(source, target, follow_symlinks=False)
        sync_tree(partial)
        if content is not None:
            proof = snapshot._proof
            private_write(proof, f"{content}\n{prefix}")
            sync_directory(proof.parent)
        partial.rename(snapshot.copy)  # only a complete copy is ever put back
        sync_directory(folder)
        return snapshot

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
        self.aside.mkdir(mode=0o700, exist_ok=True)
        sync_directory(self.aside.parent)
        moved_in = self.aside / MOVED_ASIDE
        if not moved_in.exists():
            if os.path.lexists(self.prefix / MOVED_ASIDE):
                msg = "The installed tool contains the reserved automatic update phase name."
                raise HeinzelError(msg)
            for entry in sorted(self.prefix.iterdir()):
                if entry.name not in KEPT:
                    entry.rename(self.aside / entry.name)
            sync_directory(self.aside)
            sync_directory(self.prefix)
            moved_in.touch(exist_ok=False)
        _sync_file(moved_in)
        sync_directory(self.aside)
        for entry in sorted(self.copy.iterdir()):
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
            if not stat.S_ISLNK(path.lstat().st_mode):
                _sync_file(path)
        sync_directory(Path(directory))


TRIAL_SECONDS = 90.0
"""How long the new version may take to answer before its start counts as failed."""


TRIAL_DIRECTORIES = {
    "HZ_STATE_DIR": "state",
    "HZ_DATA_DIR": "data",
    "HZ_CACHE_DIR": "cache",
    "HZ_LOG_DIR": "log",
    "HZ_SYSTEM_DAEMON__UNIT_DIR": "units",
}
"""Where a trial start keeps what it writes: empty folders of its own, never the live ones."""


def trial_environment(scratch: Path, environ: Mapping[str, str], config: Path) -> dict[str, str]:
    """The environment of a trial start: a throwaway copy of the configuration, empty folders for everything else.

    The trial reads the same settings and plugins as the restart would, but anything it writes (state, data, cache,
    logs, the configuration) lands in `scratch`, which is deleted after it; it neither checks nor installs updates.
    """
    env = {key: value for key, value in environ.items() if key != "HEINZEL_UI_RESUME"}
    copy = scratch / "config"
    if config.is_dir():
        shutil.copytree(config, copy, symlinks=True, ignore_dangling_symlinks=True, dirs_exist_ok=True)
    else:
        copy.mkdir(parents=True)
    env["HZ_CONFIG_HOME"] = str(copy)
    for variable, name in TRIAL_DIRECTORIES.items():
        (scratch / name).mkdir(parents=True, exist_ok=True)
        env[variable] = str(scratch / name)
    env["HZ_AUTO_UPDATE"] = "false"
    env["HZ_UPDATE_CHECK"] = "false"
    return env


INTERRUPTIBLE = (
    "import os, signal, sys; signal.signal(signal.SIGINT, signal.SIG_DFL); os.execvp(sys.argv[1], sys.argv[1:])"
)
"""Starts a trial's command with SIGINT at its default, in the same process (it replaces itself with the command).

A process started by a background shell job or under `nohup` ignores SIGINT, and every child inherits that. The trial
is stopped with SIGINT, so a server that started with SIGINT ignored would stop the trial only after the wait and the
kill. A function run between fork and exec would do the same, but is not safe in a process with threads.
"""


def interruptible(command: Sequence[str]) -> list[str]:
    """`command`, started so that SIGINT stops it whatever this process inherited for that signal."""
    return [sys.executable, "-I", "-S", "-c", INTERRUPTIBLE, *command]


def trial_start(
    version: str,
    timeout: float = TRIAL_SECONDS,
    command: Sequence[str] | None = None,
    runner: ProcessRunner = SYSTEM_RUNNER,
) -> bool:
    """Whether the installed hz starts a web app server that answers with `version`, before this one restarts into it.

    It runs `hz ui serve` as the restart would, on a free port with its own token, against a throwaway copy of the
    configuration and empty folders (`trial_environment`), asks `/api/lifecycle` once, then stops it and deletes what
    it wrote. Nothing of this server or its live folders is touched, so a failure changes nothing here.
    """
    command = list(command or [sys.executable, "-m", "heinzel", "ui", "serve", "--port", "0", "--no-browser"])
    # The verdict is known once the server stopped. A child that still writes into the throwaway folders while they
    # are deleted (ENOTEMPTY, seen live on 0.9.78) must not turn a finished trial into an error: that left the
    # update's daemon mutation pending under the still running web server, which fenced the daemon for hours.
    with tempfile.TemporaryDirectory(prefix="hz-trial-", ignore_cleanup_errors=True) as scratch:
        try:
            env = trial_environment(Path(scratch), os.environ, user_config_dir())
            child = runner.spawn(interruptible(command), env=env, capture=True)
        except OSError:
            return False
        lines: list[str] = []
        reader = threading.Thread(target=lambda: lines.append(child.stdout.readline() if child.stdout else ""))
        reader.daemon = True
        reader.start()
        try:
            reader.join(timeout)
            return _answers(lines[0] if lines else "", version)
        finally:
            child.send_signal(signal.SIGINT)
            try:
                child.wait(15)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait(15)
            if child.stdout is not None:
                child.stdout.close()


def _answers(line: str, version: str) -> bool:
    """Whether the server whose session link is `line` answers `/api/lifecycle` with `version`."""
    url = urllib.parse.urlsplit(line.strip())
    token = urllib.parse.parse_qs(url.fragment).get("token", [""])[0]
    if url.scheme != "http" or url.hostname != "127.0.0.1" or not token:
        return False
    request = urllib.request.Request(
        f"http://127.0.0.1:{url.port}/api/lifecycle", headers={"Authorization": f"Bearer {token}"}
    )
    try:
        with urllib.request.urlopen(request, timeout=10) as response:  # noqa: S310 - checked above
            answer: object = json.loads(response.read(64 * 1024))
    except (OSError, ValueError):
        return False
    return isinstance(answer, dict) and cast("dict[str, object]", answer).get("version") == version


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
